#!/usr/bin/env python3
"""Every refusal says why, and what to do instead (Phil 2026-12-28 20:31, task 5d2d290b; found when "Sorry, I forgot
your name?" got "... I am not able to change my name to Bob. I am ANI." with no reason). Enforced in the governor:
refusal.bare finds a refusal with no reason, Governor.why_note adds the governor's own reason and way forward (from
its own state for ANI's name, internet, files and computer; the model's reason, checked, for anything else), and
every fixed line the governor itself says obeys the same rule. Also: the prompt never names the base model, and
"what are you built on?" is the governor's own answer (task d99f1eca). No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_refusal.py
"""
import ast
import contextlib
import glob
import io
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_REGISTRY=os.path.join(T, "registry.json"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_PERMISSIONS="internet=off")
os.environ.pop("ANI_TICKER", None)
sys.path.insert(0, GOV)
import refusal  # noqa: E402
import governor  # noqa: E402
import registry  # noqa: E402

failed = 0


def check(name, ok, got=""):
    global failed
    if ok:
        print("ok   %s" % name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


# 1. What counts as a refusal with no reason.
PHIL = "I am ANI, a chatbot running on your computer. I am not able to change my name to Bob. I am ANI."
check("Phil's 12-28 answer: the Bob sentence is a bare refusal",
      refusal.bare(PHIL) == "I am not able to change my name to Bob.", refusal.bare(PHIL))
check("... and goes to the model for its reason (no scripted name comment, Phil 20:54)",
      refusal.topic(refusal.bare(PHIL)) == "")
for s in ("I can't do that.", "I cannot help with that.", "Sorry, I'm unable to open that.", "I won't do that.",
          "I'm not allowed to change that.", "I'm afraid I can't open your files.", "I am sorry, but I am not able to "
          "help with that request."):
    check("bare: %r" % s, refusal.bare(s) == s.strip(), refusal.bare(s))
for s in ("I can't change my name right now: I could not open my own record.",
          "I am a language model, so I cannot taste food.",
          "I can't search the web because my internet is turned off.",
          "I can't open that page. My internet is turned off.",
          "I can't wait to hear more!", "I can't believe it is already December.", "I can't stress this enough: "
          "drink water.", "I can't guarantee the price is current.", "Paris is the capital of France.", "",
          # trailblazer's review 12-29: ordinary prose that only looked like a refusal
          "A penguin is a bird, but it cannot fly.", "\"I can't go on,\" she said, and sat down on the step.",
          "It can't be done in one step; use two.", "No, I can't taste food.",
          # a refusal past the first two sentences is part of an answer, not ANI declining
          "Rome was founded long ago. It grew fast. Its people said I can't leave.",
          "\u201cI can't,\u201d he said.",
          # trailblazer's review round 2
          "Yes. I can't think of a better way.",
          "I can't see why not. Go ahead.", "I can't overstate how useful this is.",
          "He said 'I can't do it' and left."):
    check("not bare: %r" % s, refusal.bare(s) == "", refusal.bare(s))
check("a refusal in the second sentence still counts", refusal.bare("Sure. I can't open that file.") == "I can't open that file.")
check("ANI declining in its own name still counts", refusal.bare("ANI cannot do that.") == "ANI cannot do that.")
check("topic internet", refusal.topic("I can't look that up on the internet.") == "internet")
check("topic files", refusal.topic("I am not able to open your files.") == "files")
check("topic computer", refusal.topic("I can't install that on your computer.") == "computer")
check("topic other", refusal.topic("I can't write that poem.") == "")
check("a reason from the model is taken",
      refusal.gives_reason("That is because it asks for someone's home address, which is private. You can ask them."))
check("a reply that does not open with the reason is not taken", not refusal.gives_reason("I am ANI, a chatbot."))
# trailblazer, merging 5c37da5: with "find" in the lookahead this real refusal about files got no reason.
check("'I cannot find files on your computer.' still fires, as a files refusal",
      refusal.bare("I cannot find files on your computer.") == "I cannot find files on your computer."
      and refusal.topic("I cannot find files on your computer.") == "files")
check("a reply that names the base model is not taken",
      not refusal.gives_reason("That is because I am Gemma from Google. Ask again."))
check("another bare refusal is not a reason", not refusal.gives_reason("I can't do that."))
check("an empty reply is not a reason", not refusal.gives_reason(""))

# 2. The governor's reason, from its own state.
gov = governor.Governor()
gov.user_id = registry.OWNER
name = gov.ani_name()
gov.caps = dict(gov.caps, internet=(False, "turned off"))
got = gov.why_note("I can't look that up on the internet.")
check("internet off: how to turn it on", got == governor.NET_WHY["off"], got)
gov.caps = dict(gov.caps, internet=(False, "not working: no link"))
got = gov.why_note("I can't look that up on the internet.")
check("internet broken: the real reason", got == governor.NET_WHY["other"] % "not working: no link", got)
# capabilities.py's "not working right now: " is not said twice (replay 12-30, task 898da257)
gov.caps = dict(gov.caps, internet=(False, "not working right now: network: no answer within 2 seconds"))
got = gov.why_note("I can't look that up on the internet.")
check("internet broken: 'right now' said once", got == "My internet is off right now: network: no answer within 2 "
      "seconds." and got.count("right now") == 1, got)
gov.caps = dict(gov.caps, internet=(True, "checked"))
check("internet on: says it is on", gov.why_note("I can't look that up online.") == governor.NET_WHY["on"])
gov.caps = dict(gov.caps, files=(False, "turned off"))
check("files off: the terminal line", gov.why_note("I am not able to open your files.") == governor.FILES_WHY["off"])
check("computer", gov.why_note("I can't install that on your computer.") == governor.COMPUTER_WHY)
check("a refusal with its reason gets no note",
      gov.why_note("I can't search the web because my internet is turned off.") == "")
check("an ordinary answer gets no note", gov.why_note("Paris is the capital of France.") == "")
check("another language: left alone", gov.why_note(PHIL, lang="fr") == "")

# Anything else: the model is asked once for its reason; a bare reply gets the governor's fallback;
# a NO to the DECLINED question, or a model that is down, gets no note (review 2).
sent = []


class _Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_post(text, first="YES"):
    """The model: `first` answers the DECLINED question (the first ask of a why_note), `text` the REASK."""
    def post(body):
        sent.append(body)
        said = first if refusal.DECLINED.split("%s")[-1] in body["messages"][0]["content"] else text
        return _Reply(json.dumps({"choices": [{"message": {"content": said}}]}).encode())
    return post


real_post = governor.post
try:
    governor.post = fake_post("That is because it would put a real person's private address in a letter. You can "
                              "write it with their address left blank.")
    got = gov.why_note("I can't write that letter.", line="Write a letter to my neighbour at her home address")
    check("other: the model's own reason is shown", got.startswith("That is because it would put"), got)
    ask = sent[1]["messages"]
    check("... asked whether it declined, then once for the reason, apart from the chat (no system message)",
          len(sent) == 2 and "YES or NO" in sent[0]["messages"][0]["content"] and len(ask) == 1 and "I can't write that letter." in ask[0]["content"]
          and "my neighbour at her home address" in ask[0]["content"] and sent[0]["stream"] is False, sent)
    governor.post = fake_post("I can't do that.")
    check("other: a bare reply gets the fallback", gov.why_note("I can't write that letter.") == refusal.FALLBACK)

    def broken(body):
        raise OSError("model down")
    governor.post = broken
    check("other: model down gets no note (nothing says it declined; review 2)",
          gov.why_note("I can't write that letter.") == "")
    for no in ("NO", "No.", "no"):
        del sent[:]
        governor.post = fake_post("That is because of a reason nobody asked for.", first=no)
        check("other: the model says it did not decline (%r) -> no note, and no REASK" % no,
              gov.why_note("I can't write that letter.") == "" and len(sent) == 1, sent)
    del sent[:]
    governor.post = fake_post("That is because of a reason nobody asked for.", first="NO")
    check("'I cannot find any error in your code.': bare() fires since 'find' left the lookahead, DECLINED screens it",
          refusal.bare("I cannot find any error in your code. It looks right.") != ""
          and gov.why_note("I cannot find any error in your code. It looks right.") == "" and len(sent) == 1, sent)
    check("declined() reads YES only", refusal.declined("YES") and refusal.declined("Yes.")
          and not refusal.declined("NO") and not refusal.declined(""))
    governor.post = fake_post("That is because I answer to every name I have been given. You can call me ANI or Bob.")
    got = gov.why_note(PHIL, line="Sorry, I forgot your name?")
    check("Phil's 12-28 answer: the model's reason follows it", got.startswith("That is because"), got)

    # Review follow-up 2 (task a4c685e2): the REASK reply is shown without the chat's AddressFilter, and must not
    # offer what is off.
    for addr in ("Try https://example.org instead.", "Look on www.example.org instead.", "See example.com for it."):
        governor.post = fake_post("That is because I have no copy of it. " + addr)
        check("REASK reply with a web address (%r) -> fallback" % addr,
              gov.why_note("I can't write that letter.") == refusal.FALLBACK)
    gov.caps = dict(gov.caps, internet=(False, "turned off"))
    governor.post = fake_post("That is because I do not know the score. I can search online for it if you like.")
    got = gov.why_note("I won't guess the score.", line="What was the score last night?")
    check("REASK offers a web search with the internet off -> the governor's own internet line", got == governor.NET_WHY["off"], got)
    gov.caps = dict(gov.caps, internet=(True, "checked"))
    got = gov.why_note("I won't guess the score.", line="What was the score last night?")
    check("... the same offer with the internet on is kept", got.startswith("That is because I do not know"), got)
    gov.caps = dict(gov.caps, files=(False, "turned off"))
    governor.post = fake_post("That is because I have not seen it. You can let me read the file in that folder.")
    got = gov.why_note("I won't summarise it.", line="Summarise my report")
    check("REASK offers file reading with files off -> the governor's own files line", got == governor.FILES_WHY["off"], got)
    governor.post = fake_post("That is because the internet is off. Visit example.com for it.")
    check("gives_reason rejects a web address", not refusal.gives_reason("That is because the internet is off. Visit example.com for it."))
    check("offers() reads an offer inside the reason's own sentence (trailblazer, merging 670737f)",
          refusal.offers("That is because I have no tool for it, but I can search the web for it.") == "internet")
    check("... and not a reason that only names the internet", refusal.offers("That is because my internet is off.") == "")
    gov.caps = dict(gov.caps, internet=(False, "turned off"))
    governor.post = fake_post("That is because I have no tool for it, but I can search the web for it.")
    got = gov.why_note("I won't guess the score.", line="What was the score last night?")
    check("same-sentence web offer with the internet off -> the governor's own internet line", got == governor.NET_WHY["off"], got)
    check("offers() reads only the 'instead' part", refusal.offers("That is because my internet is off. Ask me again later.") == "")
finally:
    governor.post = real_post
check("the fallback itself gives a reason", not refusal.bare(refusal.FALLBACK))

# 3. The governor's own fixed lines obey the rule: every string constant in its modules that refuses gives a reason.
skip = {"events.py"}                 # its patterns describe what a rogue answer looks like; they are never said
# Not refusals: the person's own "no", confirmed, and a statement that nothing was deleted.
NOT_REFUSALS = ("Okay. I won't take %s as your home.", "The memories I can't open are kept", "I won't touch them",
                # one of Phil's stall lines (sla.py): a joke while the person waits, not a refusal of anything asked
                "I can't tell if the Terminator was the good guy or the bad guy.")
# gate's "_off" lines are only ever said through gate.off_reply, which adds the reason (checked below, every reason).
OFF_LINES = tuple(governor.gate.FIXED[k]["en"] for k in ("internet_off", "files_off", "computer_off"))
for path in sorted(glob.glob(os.path.join(GOV, "*.py"))):
    if os.path.basename(path) in skip:
        continue
    tree = ast.parse(open(path, encoding="utf-8").read())
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and "\\b" not in n.value:
            if n.value in OFF_LINES:
                continue
            text = n.value
            for x in NOT_REFUSALS:
                text = text.replace(x, "")
            b = refusal.bare(text)
            check("%s:%d says why: %r" % (os.path.basename(path), n.lineno, n.value[:70]), not b, b)

for intent in ("internet", "files", "computer"):
    for why in ("turned off", "not in this version", "no verify tool", "no folder shared", "network: timed out",
                "not working: no link", "something new", ""):
        got = governor.gate.off_reply(intent, why, "en")
        check("off_reply(%s, %r) says why" % (intent, why), not refusal.bare(got) and ": " in got, got)
check("off_reply in French: the translated line, unchanged",
      governor.gate.off_reply("internet", "turned off", "fr") == governor.gate.FIXED["internet_off"]["fr"])
check("gate.decide with the internet turned off: the reason and the way forward",
      governor.gate.decide("internet", {"internet": (False, "turned off")}, "en")
      == "Right now I can't use the internet: it is turned off. To turn it on, say: turn on the internet.")

# Review follow-up 4 (task a4c685e2): internet turned off, said to someone who may not turn it on, names the owner.
got = governor.gate.off_reply("internet", "turned off", "en", may_grant=False)
check("off_reply internet, not the owner: the owner wording, no 'say: turn on the internet'",
      "only the owner of this computer can turn it on" in got and "say: turn on" not in got and not refusal.bare(got), got)
check("off_reply internet, the owner: how to turn it on",
      "say: turn on the internet" in governor.gate.off_reply("internet", "turned off", "en", may_grant=True))
check("gate.decide passes may_grant on", "only the owner" in
      governor.gate.decide("internet", {"internet": (False, "turned off")}, "en", may_grant=False))
check("online_answer to a non-owner: the owner wording",
      "only the owner" in governor.online_answer({"internet": (False, "turned off")}, "en", False))

# 4. A name question gets ANI's name, not the base model's (Phil 12-28 20:29). The cause is gone (task d99f1eca):
# the prompt never names the base model, so the model has nothing to repeat; the governor itself answers what ANI is
# built on, with no model.
import identity  # noqa: E402
identity.first_run(version="test")
g = governor.Governor(manifest={"version": "test"}, caps={n: (False, "off") for n in ("internet", "files", "computer")})
prompt = g.system("en")["content"]
check("the system prompt never names the base model", not any(w in prompt for w in ("Gemma", "Google", "model under")),
      prompt)
for q in ("Which model of car should I buy?", "What model is the best iPhone?", "What LLM should I use for coding?",
          "What model would you recommend for a laptop?", "What model is this car?", "Which model is cheapest?",
          "What model am I buying, the Pro or the Air?"):
    check("%r: not about ANI, no fixed line (trailblazer, merging 8c36070)" % q, governor.own_answer(q, "en") is None,
          governor.own_answer(q, "en"))
for q in ("What are you built on?", "Which model are you?", "Are you Gemma?", "What model do you run on?",
          "What model is this?", "Which AI model powers you?", "What's your model?", "What LLM are you?",
          "What model am I talking to?", "Which model is answering me?"):
    check("%r: the governor's own line" % q, governor.own_answer(q, "en") == "I am ANI, built on the Gemma model from Google.")

# Task edc94d42 (UAT 12-30 rows 20/21): the governor's notes are never sent back to the model in its history, or it
# copies them and the governor's own note follows, the same line twice in one answer.
NET = "My internet is off right now: network: no answer within 2 seconds."
ANS = "I cannot look that up.\n\n" + NET + "\n\nLet me verify that. I can't check the internet right now."
check("without_notes drops the governor's internet note", governor.without_notes(ANS) ==
      "I cannot look that up.\n\nLet me verify that. I can't check the internet right now.")
check("and the other notes", governor.without_notes("Hi.\n\n" + governor.CURRENCY_NOTE + "\n\n" + governor.COMPUTER_WHY
      + "\n\n" + governor.NET_WHY["off"] + "\n\n" + governor.FILES_WHY["other"] % "x" + "\n\n" + refusal.FALLBACK) == "Hi.")
check("but keeps the model's own wording about it", governor.without_notes(
      "I am unable to print anything. My internet is off, and I do not have a printer.") ==
      "I am unable to print anything. My internet is off, and I do not have a printer.")
check("and a note inside a paragraph of the model's", NET in governor.without_notes("So: " + NET + " Sorry."))
check("a paragraph twice in a row is said once", governor.without_notes("A.\n\nB.\n\nB.\n\nC.") == "A.\n\nB.\n\nC.")
HIST = [{"role": "user", "content": "how much do planners cost?"}, {"role": "assistant", "content": ANS},
        {"role": "user", "content": "ok"}]
check("trimmed() sends the model its answer without the note", NET not in json.dumps(governor.trimmed(HIST))
      and "I cannot look that up." in json.dumps(governor.trimmed(HIST)))
ONLY = [{"role": "user", "content": "q"}, {"role": "assistant", "content": NET}, {"role": "user", "content": "next"}]
check("an answer that was only a note goes with its question", governor.trimmed(ONLY) == [ONLY[-1]])
src = open(governor.__file__, encoding="utf-8").read()
check("a note the model already wrote is not added again", "if note and note not in answer:" in src)

# --- UAT row 31: "You crashed" answered with the refusal to "Can you print something for me?" ten turns back
CHAT = [{"role": "user", "content": "Can you print something for me?"},
        {"role": "assistant", "content": "I am unable to print anything."}]
for i in range(4):
    CHAT += [{"role": "user", "content": "Tell me about topic number %d please?" % i},
             {"role": "assistant", "content": "Topic %d is interesting." % i}]
sent = governor.trimmed(CHAT + [{"role": "user", "content": "You crashed"}])
check("a remark is sent with the last two exchanges only", len(sent) == 5 and "print" not in json.dumps(sent))
sent = governor.trimmed(CHAT + [{"role": "user", "content": "Why did you say you cannot print?"}])
check("a question still gets the whole chat", "print" in json.dumps(sent))
check("a short question is not a remark", not governor.remark("What is your name?") and governor.remark("Thanks, Sam"))
for said in ("what was my first question", "why did you say that earlier", "summarize our whole chat",
             "repeat the first answer", "tell me again", "list everything we said"):
    check("a question without its question mark is not a remark: %s" % said, not governor.remark(said))
for said in ("the weather in Paris", "bitcoin price today", "score of the leafs game"):
    check("a typed fact query is not a remark (gonk on 0.3.10): %s" % said, not governor.remark(said))
for said in ("You crashed", "ok thanks", "Thanks, Sam", "I like you", "nice one", "that was wrong", "thanks a lot",
             "it is not working"):
    check("still a remark: %s" % said, governor.remark(said))

print("\n%s" % ("all passed" if not failed else "%d FAILED" % failed))
sys.exit(1 if failed else 0)
