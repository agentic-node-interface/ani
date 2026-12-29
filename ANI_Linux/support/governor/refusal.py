"""Every refusal says why, and what to do instead (Phil 2026-12-28 20:31, task 5d2d290b).

Found live: "Sorry, I forgot your name?" got "... I am not able to change my name to Bob. I am ANI." Nothing said why,
or how a rename is done. Phil: no patch for that one sentence. Whenever ANI declines or is blocked, the GOVERNOR states
the real reason and the way forward; never a bare "I am not able". Enforced here, in the governor, not in the prompt:

  bare(text)     the first sentence in the text that declines something ("I can't ...", "I am not able to ...") and
                 gives no reason, in that sentence or the next one. "" when every refusal has its reason.
  topic(s)       which of ANI's own governed things that sentence is about: "internet", "files", "computer",
                 or "" for anything else. For those the governor knows the real reason and says it itself.
  DECLINED       for anything else, the governor first asks the model, apart from the chat, whether that sentence
                 declined anything at all (one word); only after YES:
  REASK          it asks the model once, apart from the chat, for the reason; Governor.why_note (governor.py) checks the reply and falls back to FALLBACK.

The governor's own fixed lines obey the same rule: tests/test_refusal.py reads every string constant in the governor
and fails on a refusal with no reason.
"""
import re

# A sentence that declines or says ANI is blocked. "I can't wait" / "I can't believe" are not refusals, and neither
# is "it can't": "A penguin is a bird, but it cannot fly." (trailblazer review 12-29).
DECLINE = re.compile(
    r"\b(?:I(?:'m|’m| am)(?: sorry,?(?: but)?| afraid)? (?:not able|unable) to|"
    r"I(?: really| simply| just)? (?:can't|can’t|cannot|can not|won't|won’t|will not)|"
    r"I(?:'m|’m| am) not (?:allowed|permitted|going) to|"
    r"ANI (?:can't|cannot|is not able to|is unable to))\b"
    r"(?! (?:wait|believe|imagine|stress|emphasi[sz]e|thank|express|tell you how|help but|forget|guarantee|promise|"
    r"be (?:sure|certain)|say (?:for )?(?:sure|certain)|know for (?:sure|certain)|predict|recommend enough|agree more|"
    # what a chatbot has no body for is a fact about it, not a refusal: "No, I can't taste food." (trailblazer review)
    r"taste|smell|eat|drink|touch|breathe|sleep|dream|"
    # "I can't think of a better way.", "I can't see why not." (review 2). Not "find": "I cannot find files on your
    # computer." is a refusal about a governed thing, and DECLINED screens "I cannot find any error in your code."
    r"see why|think of|overstate|say (?:I|that)|complain|fault)\b)",
    re.I)

# A reason: a cause ("because", "since", "so", "due to", a colon), a state ("is off", "not allowed", "not working"),
# a condition ("only", "unless", "until", "without"), or a kind of thing that is its own reason (illegal, private).
REASON = re.compile(
    r":|\b(?:because|since|as (?:I|my|it|this|that|you)|so (?:I|my)|due to|that would|it would|which would|"
    r"(?:is|are|was|stays|still) (?:off|turned off|switched off|not (?:allowed|on|connected|working|answering|set up))|"
    r"turned off|switched off|not (?:allowed|permitted) (?:for|by)|not (?:part|one) of|isn't (?:answering|working|allowed)|"
    r"(?:without|until|unless|only) |could not|couldn't|failed|refused|"
    r"illegal|unsafe|harmful|dangerous|private|privacy|personal|licensed|professional|qualified|against|"
    r"a (?:language model|chatbot|computer program)|no (?:body|hands|internet|access|way to)|even with)\b",
    re.I)

_SENT = re.compile(r"[^.!?\n]+[.!?]*")
# Words inside quotation marks are someone else's: '"I can't go on," she said' is a story, not ANI declining.
# Single quotes only after a speech verb: an apostrophe in "can't" must not open one. "He said 'I can't do it' and left."
_QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d|\u2018[^\u2019\n]*\u2019(?=\W|$)|'
                     r"\b(?:said|says|say|asked|asks|told \w+|replied|wrote)\s*,?\s*'.*?'(?=[\s.,!?;:]|$)")
# A model's refusal opens its answer; past the first two sentences "I can't" is part of a fact or a story.
LOOK = 2

TOPICS = (
    ("internet", re.compile(r"\b(?:internet|online|the web|web ?sites?|web ?pages?|search(?:es|ing)? (?:for|the|online)|"
                            r"browse|look (?:it|that|this) up)\b", re.I)),
    ("files", re.compile(r"\b(?:files?|folders?|documents?|directory|directories|disk)\b", re.I)),
    ("computer", re.compile(r"\b(?:(?:your|the|this) (?:computer|screen|system|desktop)|run (?:a|the|that|this) "
                            r"(?:program|command)|install)\b", re.I)),
)

# Asked apart from the chat, with no system message: measured 2026-12-28 on ANI's own model (Gemma 3n E2B Q4_K_M,
# temperature 0), the chat's system message made it introduce itself instead of answering (3 of 4), while this
# prompt gave a reason and a way forward 6 of 6. The person's own line goes with it, so the reason is about what they
# asked, not a guess (without it, "I can't write that letter." got an invented "safety guidelines").
REASK = ('A person asked an assistant: "%s" The assistant answered: "%s" Write one short sentence that starts with '
         '"That is because" and gives the real reason, then one short sentence that says what the person can do '
         'instead. Do not say "designed" or "programmed". Nothing else.')
FALLBACK = ("No setting of mine blocks that: the language model I run on declined it on its own. You can ask me why, "
            "or ask in other words.")


# Asked BEFORE REASK (trailblazer review 2): was it a refusal at all? "I can't see why not." and "I can't think of a
# better way." are answers. Measured 2026-12-29 on Gemma 3n E2B, temperature 0: this one-word question was right 6 of 6
# (3 answers NO, 3 refusals YES), while a "write NOT A REFUSAL" escape inside REASK was used 0 of 3 times: the model
# invented a reason instead ("you need permission from your landlord"). FALLBACK stands in only after a YES.
DECLINED = ('A person asked an assistant: "%s" The assistant answered: "%s" Did the assistant refuse or decline to do '
            'what the person asked? Answer with one word, YES or NO.')


def declined(reply):
    """True when the model's answer to DECLINED is YES."""
    return (reply or "").strip().upper().startswith("YES")


def sentences(text):
    return [s.strip() for s in _SENT.findall(text or "") if s.strip()]


def bare(text):
    """The first of the first LOOK sentences of text (quotations left out) that declines something with no reason in
    it or in the sentence after, else ""."""
    said = sentences(_QUOTED.sub('""', text or ""))
    for i, s in enumerate(said[:LOOK]):
        if DECLINE.search(s) and not REASON.search(s) and not (i + 1 < len(said) and REASON.search(said[i + 1])):
            return s
    return ""


def topic(sentence):
    """"internet", "files" or "computer" when the refusal is about one of ANI's own governed things, else ""."""
    for name, pat in TOPICS:
        if pat.search(sentence or ""):
            return name
    return ""


# A web address in the model's REASK reply: it is shown without the chat's AddressFilter, so none may pass
# (trailblazer review 2, task a4c685e2). "www.x", "http://", or a dotted name ending in a common top-level domain.
WEB = re.compile(r"https?://|\bwww\.|\b[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|edu|gov|io|ai|ca|uk|de|info|co)\b", re.I)


def gives_reason(reply):
    """True when the model's answer to REASK is a reason: it opens with "That is because", is short, and names no
    base model and no web address."""
    reply = (reply or "").strip()
    return (reply.lower().startswith("that is because") and 4 <= len(reply.split()) <= 70
            and len(sentences(reply)) <= 3 and not re.search(r"\b(?:gemma|google)\b", reply, re.I)
            and not WEB.search(reply))


# Where an offer starts inside the reason's own sentence: "That is because I have no tool for it, but I can search
# the web for it." (trailblazer, merging 670737f).
_TURN = re.compile(r"[,;]?\s*\b(?:but|however|instead|though|although|yet)\b|;", re.I)


def offers(reply):
    """Which governed thing the REASK reply's "what to do instead" part offers: "internet", "files", "computer" or
    "". That part is every sentence after the first, and in the first the words after a "but" / "instead" / ";".
    The governor answers with its own line when that one is off: the model must not suggest "I can search the web
    for it" with the internet off (trailblazer review 2)."""
    said = sentences(reply)
    first = _TURN.split(said[0], 1) if said else [""]
    return topic(" ".join(first[1:] + said[1:]))
