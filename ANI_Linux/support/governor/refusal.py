"""Every refusal says why, and what to do instead (Phil 2026-12-28 20:31, task 5d2d290b).

Found live: "Sorry, I forgot your name?" got "... I am not able to change my name to Bob. I am ANI." Nothing said why,
or how a rename is done. Phil: no patch for that one sentence. Whenever ANI declines or is blocked, the GOVERNOR states
the real reason and the way forward; never a bare "I am not able". Enforced here, in the governor, not in the prompt:

  bare(text)     the first sentence in the text that declines something ("I can't ...", "I am not able to ...") and
                 gives no reason, in that sentence or the next one. "" when every refusal has its reason.
  topic(s)       which of ANI's own governed things that sentence is about: "internet", "files", "computer",
                 or "" for anything else. For those the governor knows the real reason and says it itself.
  REASK          for anything else the model declined on its own, the governor asks the model once, apart from the
                 chat, for the reason; Governor.why_note (governor.py) checks the reply and falls back to FALLBACK.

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
    r"taste|smell|eat|drink|touch|breathe|sleep|dream)\b)",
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
_QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d')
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


def gives_reason(reply):
    """True when the model's answer to REASK is a reason: it opens with "That is because", is short, and names no
    base model."""
    reply = (reply or "").strip()
    return (reply.lower().startswith("that is because") and 4 <= len(reply.split()) <= 70
            and len(sentences(reply)) <= 3 and not re.search(r"\b(?:gemma|google)\b", reply, re.I))
