#!/usr/bin/env python3
"""The Mac and Windows chat program (ani_chat.py) and a command in the person's own wording (task 2550de7c; the same
step as the Linux governor's intent.py, task 15bfb51d): the model restates the line as one function call from a
fixed menu, and the chat program's own fixed handlers run it. The stand-in model gives back what ANI's real model
answered on 2026-12-27 (ANI_Linux/support/governor/tests/fixtures/intent_recorded.jsonl). No model, no Podman.
The checks that write memory use fake_age.sh and need sh (Linux, macOS); on Windows itself they are skipped.
    python3 .github/tests/test_chat_intent.py
"""
import builtins
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
GOV = os.path.join(ROOT, "ANI_Linux", "support", "governor")
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
FAKE_AGE = os.path.join(HERE, "fake_age.sh")
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_WANTED_FILE=os.path.join(MEM, "wanted.jsonl"),
                  ANI_LOG=os.path.join(T, "gov.log"), ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"),
                  ANI_USERS=os.path.join(T, "users.json"))
sys.path.insert(0, os.path.join(ROOT, "ANI_Mac", "support"))
import ani_chat as c  # noqa: E402

CAN_AGE = os.name != "nt" and shutil.which("sh") is not None
if CAN_AGE:
    os.chmod(FAKE_AGE, 0o755)
passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


with open(os.path.join(GOV, "tests", "fixtures", "intent_recorded.jsonl"), encoding="utf-8") as f:
    ROWS = [json.loads(l) for l in f if l.strip()]
RECORDED = {(r["line"], r["prev"]): r["raw"] for r in ROWS}

# 1. The same reading and the same checks as the Linux governor, line for line, on the real model's replies.
sys.path.insert(0, GOV)
try:
    import intent  # noqa: E402
except Exception as e:          # the governor's modules need what the governor's container has
    intent = None
    print("(governor intent.py not importable here: %s; the parity checks are skipped)" % e)
try:
    import governor  # noqa: E402
except Exception as e:
    governor = None
    print("(governor.py not importable here: %s; the wording parity checks are skipped)" % e)

# The names and the built-on answer are the governor's, word for word (task c2b8f70c).
if governor is not None:
    check("1: the names line and the one-turn notes are the governor's",
          (c.NAMES, c.NAME_ADDED, c.NAME_NOT_ADDED) == (governor.NAMES, governor.NAME_ADDED, governor.NAME_NOT_ADDED))
    check("1: the built-on answer and its questions are the governor's",
          (c.MODEL_ANSWER, c.MODEL_Q.pattern, c.MODEL_MAKER_Q.pattern) ==
          (governor.MODEL_ANSWER, governor.MODEL_Q.pattern, governor.MODEL_MAKER_Q.pattern))
check("1: the prompt never names the base model", "Gemma" not in c.SYS and "Google" not in c.SYS, c.SYS)
check("1: the prompt holds the list of names", c.NAMES % "ANI" in c.SYS and "Your name is" not in c.SYS)

if intent is not None:
    same_ask = [r["line"] for r in ROWS if c.worth_asking(r["line"], r["prev"]) != intent.worth_asking(r["line"], r["prev"])]
    check("1: worth_asking() is the governor's on all %d recorded lines" % len(ROWS), not same_ask, same_ask)
    same_call = []
    for r in ROWS:
        mine = (c.accept_call(*c.read_call(r["raw"]), r["line"], r["prev"]))
        theirs = intent.read(r["raw"])
        theirs = intent.accept(theirs[0], theirs[1], r["line"], r["prev"])
        if mine != theirs:
            same_call.append((r["line"], mine, theirs))
    check("1: read and accept give the governor's call on all recorded lines", not same_call, same_call)
    check("1: the menu the model sees is the governor's", c.INTENT_SYSTEM == intent.SYSTEM and c.INTENT_USER == intent.USER)
    # Lines the recording does not cover (governor 24c9495, task be2442f1: a name right after the naming hint).
    HINT = "To give me a name, type: I'll call you NAME."
    more = [('rename(target="user", name="Bob")', "How about Bob?", HINT),
            ('rename(target="user", name="Bob")', "Bob", HINT),
            ('rename(target="user", name="Bob")', "my name is Bob", HINT),
            ('rename(target="agent", name="Bob")', "How about Bob?", "What name would you like me to use?"),
            ('rename(target="user", name="Bob")', "How about Bob?", "Okay."),
            ("quit()", "how do I quit", HINT)]
    drift = []
    for raw, line, prev in more:
        theirs = intent.read(raw)
        theirs = intent.accept(theirs[0], theirs[1], line, prev)
        mine = (c.accept_call(*c.read_call(raw), line, prev))
        if mine != theirs or c.asked_name(prev) != intent.asked_name(prev) or \
                c.worth_asking(line, prev) != intent.worth_asking(line, prev):
            drift.append((line, prev, mine, theirs))
    check("1: and on lines the recording does not cover (the naming hint)", not drift, drift)
    check("1: 'How about Bob?' after the naming hint renames ANI",
          c.accept_call(*c.read_call(more[0][0]), more[0][1], HINT) == ("rename", {"target": "agent", "name": "Bob"}))


# 2. The chat loop: a stand-in model, typed lines from a list.
ASKED, MODEL, EXTRA = [], [], {}


def fake_restated(line, prev=""):
    ASKED.append(line)
    if line in EXTRA:
        return EXTRA[line]
    return RECORDED.get((line, prev if c.asked_name(prev) else ""), "none()")


def fake_ask(messages, **kw):
    MODEL.append(messages)
    said = "What name would you like me to use?" if "name you something else" in messages[-1]["content"] else "Okay."
    sys.stdout.write(said)                  # the real ask() shows the answer as it arrives
    return said


c.restated, c.ask = fake_restated, fake_ask


def run(lines, mem=None):
    """The chat loop with these lines typed, then the end of input. Returns (what it showed, the Memory)."""
    del ASKED[:], MODEL[:]
    feed = list(lines)

    def fake_input(prompt=""):
        if not feed:
            raise EOFError
        return feed.pop(0)

    mem = mem or c.Memory()
    out, real = io.StringIO(), builtins.input
    builtins.input = fake_input
    try:
        with contextlib.redirect_stdout(out):
            c.chat(mem)
    finally:
        builtins.input = real
    return out.getvalue(), mem


def fresh(with_key):
    shutil.rmtree(MEM, ignore_errors=True)
    os.makedirs(MEM)
    if os.path.exists(KEY):
        os.remove(KEY)
    if with_key:
        with open(KEY, "w") as f:
            f.write("AGE-SECRET-KEY-TEST\n")


def sent(line):
    """The system message the model was given with this line."""
    return [m[0]["content"] for m in MODEL if m[-1]["content"] == line][-1]


fresh(False)        # memory folder, no key: nothing is written, everything works for this chat
out, mem = run(["can I name you something else?", "How about Bob?", "what is your name"])
check("2: Phil's case: 'How about Bob?' after ANI's name question puts Bob on ANI's list", mem.names() == ["ANI", "Bob"],
      mem.facts)
check("2: no fixed reply: the line goes to the model, told for that turn",
      "From now on" not in out and sent("How about Bob?").endswith("\n" + c.NAME_ADDED % "Bob"), out)
check("2: the next answer has the list and no note", c.NAMES % "ANI, Bob" in sent("what is your name") and
      c.NAME_ADDED % "Bob" not in sent("what is your name"), sent("what is your name")[:300])
check("2: ANI's name is not a fact about the person", mem.name() == "" and "Bob" not in mem.for_model(), mem.facts)
check("2: the model was asked to restate the name lines", "How about Bob?" in ASKED, ASKED)

EXTRA["I want your name to be bob"] = 'rename(target="agent", name="bob")'
out, mem = run(["I want your name to be bob"], mem)
check("2: a name already on the list (any case) is not added twice, and the note still says so",
      mem.names() == ["ANI", "Bob"] and sent("I want your name to be bob").endswith(c.NAME_ADDED % "Bob"), mem.facts)

out, _ = run(["who are you"], mem)
check("2: 'who are you' gives the approved words", c.INTRO in out and not MODEL, out)

old = c.Memory()
old.facts = ["2026-12-27T10:00:00Z | ani-name | Sol", "2026-12-27T10:00:01Z | name | Phil"]
check("2: a memory from before the list (one ani-name fact) reads as [ANI, Sol]", old.names() == ["ANI", "Sol"],
      old.names())

EXTRA["I want your name to be Max"] = 'rename(target="agent", name="Max")'
off = c.Memory()
off.on = False      # no memory volume: the list cannot be kept
out, off = run(["I want your name to be Max"], off)
check("2: a list that cannot be kept: not added, and the model is told why",
      off.names() == ["ANI"] and sent("I want your name to be Max").endswith(c.NAME_NOT_ADDED % "Max"), off.facts)

for q in ("Which model of car should I buy?", "What model is the best iPhone?", "What LLM should I use for coding?"):
    check("2: %r is not about ANI: no built-on answer (trailblazer, merging 8c36070)" % q, not c.model_question(q))
for q in ("What are you built on?", "which model are you", "Are you Gemma?", "Did Google make you?",
          "What model do you run on?", "What model is this?"):
    out, _ = run([q])
    check("2: %r gets the governor's built-on answer, not the model" % q, c.MODEL_ANSWER in out and not MODEL, out)

EXTRA.update({"how do I get out of here": "quit()", "please stop": "stop()",
              "are you up to date?": "version()", "go online": 'internet("on")', "turn your internet off": 'internet("off")',
              "can you change your version": "upgrade()"})
out, _ = run(["how do I get out of here"])
check("2: quit() gives the fixed quit words, not the model", c.STOP_ME in out and not MODEL, (out, MODEL))
out, _ = run(["please stop"])
check("2: stop() gives the fixed quit words", c.STOP_ME in out and not MODEL, out)
out, _ = run(["are you up to date?"])
check("2: version() gives the fixed version answer", c.VERSION_REPLY in out and not MODEL, out)
out, _ = run(["go online"])
check("2: internet('on') says it cannot be switched on here", c.INTERNET_ON in out and not MODEL, out)
out, _ = run(["turn your internet off"])
check("2: internet('off') says it is already offline", c.INTERNET_OFF in out and not MODEL, out)
out, _ = run(["can you change your version"])
check("2: a function not on the menu gets the normal answer", "Okay." in out and len(MODEL) == 1, out)
listed = open(c.WANTED, encoding="utf-8").read() if os.path.exists(c.WANTED) else ""
check("2: and goes on the wanted list, name and time only", '"function": "upgrade"' in listed and "version" not in
      listed.replace('"function": "upgrade"', ""), listed)

out, _ = run(["what is the capital of France"])
check("2: an ordinary question is never restated", ASKED == [] and "Okay." in out, ASKED)
out, _ = run(["what is the latest version of Ubuntu"])
check("2: a call that does not fit the person's words is answered as usual", "Okay." in out and c.VERSION_REPLY not in out,
      out)
out, _ = run(["/exit", "never read"])
check("2: /exit still leaves at once", ASKED == [] and not MODEL, ASKED)

# 3. On disk (fake age): the names survive a restart.
if CAN_AGE:
    fresh(True)
    EXTRA["I want your name to be Sol"] = 'rename(target="agent", name="Sol")'   # the recording has this line with Bob
    out, mem = run(["I want your name to be Sol", "I go by Phil"])
    check("3: rename of ANI and of the person both taken", mem.names() == ["ANI", "Sol"] and
          (c.NAME_SAVED % "Phil") in out, out)
    again = c.Memory()
    check("3: after a restart ANI's list is ANI, Sol and the person is Phil", again.names() == ["ANI", "Sol"] and
          again.name() == "Phil", again.facts)
    again.add_name("Luna")
    check("3: a second name goes on the END of the list, and stays there", c.Memory().names() == ["ANI", "Sol", "Luna"],
          c.Memory().facts)
    shown = io.StringIO()
    with contextlib.redirect_stdout(shown):
        c.show_memory(again, "")
    check("3: /memory shows ANI's name apart from what it knows about the person",
          "My names: ANI, Sol, Luna." in shown.getvalue() and "Your name is Phil" in shown.getvalue(), shown.getvalue())
else:
    print("(no sh here: the memory-on-disk checks 3 run on Linux and macOS)")

# 4. Naming orders and titles (governor task be7edb73): the second recording, and "go by Bob" is not acted on.
with open(os.path.join(GOV, "tests", "fixtures", "intent_recorded_2.jsonl"), encoding="utf-8") as f:
    ROWS2 = [json.loads(l) for l in f if l.strip()]
if intent is not None:
    drift2 = []
    for r in ROWS2:
        theirs = intent.accept(*intent.read(r["raw"]), r["line"]) if intent.worth_asking(r["line"]) else None
        mine = (c.accept_call(*c.read_call(r["raw"]), r["line"])) if c.worth_asking(r["line"]) else None
        if mine != theirs:
            drift2.append((r["line"], mine, theirs))
    check("4: the governor's call on all %d lines of the second recording" % len(ROWS2), not drift2, drift2)
EXTRA["go by Bob"] = 'rename(target="user", name="Bob")'
EXTRA["address me as Dr. Bell"] = 'rename(target="user", name="Dr. Bell")'
fresh(False)
out, mem = run(["go by Bob", "yes"])
check("4: 'go by Bob' names nobody: not acted on, no yes/no question, answered as usual",
      mem.names() == ["ANI"] and "(yes or no)" not in out and len(MODEL) == 2 and
      c.NAME_ADDED % "Bob" not in sent("go by Bob"), out)
check("4: 'address me as Dr. Bell' names the person, title kept",
      c.accept_call(*c.read_call(EXTRA["address me as Dr. Bell"]), "address me as Dr. Bell")
      == ("rename", {"target": "user", "name": "Dr. Bell"}) and dict(c.find_facts("my name is Dr. Bell"))["name"] == "Dr. Bell"
      and dict(c.find_facts("call me Sam. Bell is my town"))["name"] == "Sam")

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
