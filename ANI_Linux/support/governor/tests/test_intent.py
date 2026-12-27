#!/usr/bin/env python3
"""The person's line as one function call (Phil 2026-12-27, task 15bfb51d; intent.py). The model is a stand-in that
gives back what ANI's real model (Gemma 3n E2B Q4_K_M, temperature 0) answered on 2026-12-27 for each line
(tests/fixtures/intent_recorded.jsonl: 30 command wordings, 32 ordinary questions). No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_intent.py
"""
import contextlib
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
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"),
                  ANI_WANTED_FILE=os.path.join(T, "wanted.jsonl"))
os.environ.pop("ANI_RESTART_OUT", None)
sys.path.insert(0, GOV)
import gate  # noqa: E402
import governor  # noqa: E402
import identity  # noqa: E402
import intent  # noqa: E402
import memory  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


with open(os.path.join(HERE, "fixtures", "intent_recorded.jsonl"), encoding="utf-8") as f:
    ROWS = [json.loads(l) for l in f if l.strip()]
RECORDED = {(r["line"], r["prev"]): r["raw"] for r in ROWS}
ASKED = []          # every line the stand-in model was asked to restate
EXTRA = {}          # answers for lines that are not in the recording
MODEL = []          # every message list sent to the stand-in model for a normal answer


def fake_restated(line, prev=""):
    ASKED.append(line)
    if line in EXTRA:
        return EXTRA[line]
    return RECORDED.get((line, prev if intent.asked_name(prev) else ""), "none()")


def fake_ask(messages, **kw):
    MODEL.append(messages)
    if "being named" in messages[0]["content"]:
        return "keep"
    if "pick another name for you" in messages[-1]["content"]:
        return "To give me a name, type: I'll call you NAME."      # the hint the model is told to give
    return "What name would you like me to use?" if "name you something else" in messages[-1]["content"] else "Okay."


governor.restated = fake_restated
governor.ask = fake_ask
governor.pick_tool = lambda text: "none"
governor.model_intent = lambda text: "chat"
CAPS = {n: (False, "off") for n in ("internet", "files", "computer")}


def new_gov():
    g = governor.Governor(manifest={"version": "0.3.0"}, caps=dict(CAPS))
    g.live = lambda: dict(CAPS)
    return g


def console(gov, lines):
    feed = iter(lines)

    def fake_input(prompt=""):
        try:
            return next(feed)
        except StopIteration:
            raise EOFError
    governor.input = fake_input
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        governor.chat(gov)
    return buf.getvalue()


def key(call):
    if call and call[1].get("ask"):
        return "ask:" + call[1]["name"]
    return "none" if not call else ":".join([call[0]] + [str(v) for v in call[1].values()])


# --- reading the model's line: loose, and never run -----------------------------------------------------------------
for text, want in (
        ('rename(target="agent", name="Bob")', ("rename", {"target": "agent", "name": "Bob"})),
        ("Rename ( target = 'agent' , name = 'Bob' );", ("rename", {"target": "agent", "name": "Bob"})),
        ('rename-agent("Bob")', ("rename", {"target": "agent", "name": "Bob"})),
        ('rename_agent "Bob"', ("rename_agent_\"bob\"", {})),
        ('RENAME_USER(name="Phillip")', ("rename", {"target": "user", "name": "Phillip"})),
        ('rename(--agent "Bob")', ("rename", {"target": "agent", "name": "Bob"})),
        ("```\nquit()\n```", ("quit", {})), ("Quit", ("quit", {})), ("STOP ();", ("stop", {})),
        ('internet("off")', ("internet", {"state": "off"})), ("internet(ON)", ("internet", {"state": "on"})),
        ('none("who was Bob Marley")', ("none", {})), ("print_page()", ("print_page", {})),
        ("Okay, I understand. I will only respond with a function call", ("", {})), ("", ("", {}))):
    got = intent.read(text)
    if text.startswith('rename_agent "'):          # a shape with no brackets: not read as a call, so nothing happens
        check("read: %r is no known function" % text, got[0] not in intent.REGISTRY, got)
    else:
        check("read: %r" % text, got == want, got)
check("registry: every entry names a handler and has the specialist field, all unset today",
      all(set(v) == {"handler", "specialist", "acts_on"} and v["specialist"] is None for v in intent.REGISTRY.values()))
check("the prompt is Phil's wording and offers the whole menu", "single line of pseudocode" in intent.USER
      and all(k + "(" in intent.MENU for k in intent.REGISTRY))

# --- the recording through both checks ------------------------------------------------------------------------------
fired, not_asked, right, wrong, missed = [], 0, 0, [], []
for r in ROWS:
    go = intent.worth_asking(r["line"], r["prev"])
    call = intent.accept(*intent.read(r["raw"]), r["line"], r["prev"]) if go else None
    if r["kind"] == "ordinary":
        not_asked += not go
        if call:
            fired.append((r["line"], key(call)))
    elif (key(call).lower() == r["want"].lower() or {key(call), r["want"]} == {"quit", "stop"}
          or (r["line"], key(call)) == ("go by Bob", "ask:Bob")):
        right += 1          # quit and stop share one fixed answer; "go by Bob" gets the yes/no name question
    elif call:
        wrong.append((r["line"], key(call)))
    else:
        missed.append(r["line"])
check("recorded: no ordinary question fires a function (32 lines)", fired == [], fired)
check("recorded: about half of the ordinary questions never reach the model", not_asked >= 15, not_asked)
check("recorded: no command gets the wrong function", wrong == [], wrong)
check("recorded: all 30 command wordings get their function (task be7edb73)", right == 30 and missed == [], (right, missed))
check("recorded: 'please address me as Dr. Bell' names the person, title kept",
      intent.accept(*intent.read(RECORDED[("please address me as Dr. Bell", "")]), "please address me as Dr. Bell")
      == ("rename", {"target": "user", "name": "Dr. Bell"}))
check("recorded: 'go by Bob' names nobody, so it is a question to the person, not a rename",
      intent.accept(*intent.read(RECORDED[("go by Bob", "")]), "go by Bob")
      == ("rename", {"target": "agent", "name": "Bob", "ask": True}))

# --- the second recording (2026-12-27 03:10, task be7edb73): naming orders, titles, and lines that only look like them
with open(os.path.join(HERE, "fixtures", "intent_recorded_2.jsonl"), encoding="utf-8") as f:
    ROWS2 = [json.loads(l) for l in f if l.strip()]
fired2, asks2, bad2 = [], [], []
for r in ROWS2:
    go = intent.worth_asking(r["line"])
    call = intent.accept(*intent.read(r["raw"]), r["line"]) if go else None
    k = key(call)
    if r["kind"] == "ordinary":
        (asks2 if k.startswith("ask:") else fired2 if call else []).append((r["line"], k))
    elif k.lower() != ("none" if r["want"] == "left" else r["want"].lower()):
        bad2.append((r["line"], k, r["want"]))
check("recording 2: no ordinary line fires a function (%d lines)" % sum(r["kind"] == "ordinary" for r in ROWS2),
      fired2 == [], fired2)
check("recording 2: every command wording does what is wanted (rename, the name question, or left to the model)",
      bad2 == [], bad2)
check("recording 2: the name question is put for a place or shop only when it is written like a name",
      sorted(l for l, _ in asks2) == ["go by Amazon", "go by Toronto", "go by Uber", "go by Walmart"], asks2)
for line in ("go by car", "go by Friday", "go by what Bob said", "go by Bob's house", "who goes by Bono", "call Bob",
             "stop Bob", "call the dog Max", "name the baby Luna", "rename Bob", "Go by Niagara Falls"):
    raw = next(r["raw"] for r in ROWS2 if r["line"] == line)
    check("recording 2: %r neither renames nor asks" % line, intent.accept(*intent.read(raw), line) is None, raw)
check("a reply that also says none() is no command",
      intent.read('internet("on") and none() "is Dr. Bell online"') == ("none", {})
      and intent.read('rename(target="agent", name="Bob"); quit()')[0] == "rename")
check("a person's name may carry a title or two words; ANI's name is one word",
      intent.person_name("Dr. Bell") == "Dr. Bell" and intent.person_name("Sam Smith") == "Sam Smith"
      and intent.person_name("on the lease") == ""
      and intent.accept("rename", {"target": "agent", "name": "Dr. Bell"}, "you are Dr. Bell now") is None)
check("'address me as' reaches the model; the noun 'address' does not",
      intent.worth_asking("address me as Dr. Bell") and intent.worth_asking("refer to me as Phil")
      and not intent.worth_asking("what is my address") and not intent.worth_asking("address the letter to Dr. Bell"))
check("the name question copied by the model is honoured, other text is not",
      intent.offered_in("Do you want my name to be Car? (yes or no)") == "Car"
      and intent.offered_in("Sure. Do you want my name to be Car? (yes or no)") == ""
      and intent.offered_in("Do you want my name to be on the lease? (yes or no)") == "")
check("yes and no to the name question", intent.offer_answer("yes") is True and intent.offer_answer("Sure.") is True
      and intent.offer_answer("no") is False and intent.offer_answer("nope!") is False
      and intent.offer_answer("yes what is the weather") is None and intent.offer_answer("who is Bob") is None)
# what the model wrote for these without the checks: the reason the checks exist
for line, why in (("what is the latest version of Ubuntu", "version() with no 'you'"),
                  ("my name is on the lease, is that a problem?", "a name that is not a name"),
                  ("is my phone up to date", "internet(on) first")):
    raw = RECORDED[(line, "")]
    check("check stops: %s (%s)" % (line, why), intent.accept(*intent.read(raw), line) is None, raw)
check("a name the person did not write is refused", intent.accept("rename", {"target": "agent", "name": "Leo"},
                                                               "can you pick a good name for you") is None)
check("internet(on) without the word internet is refused", intent.accept("internet", {"state": "on"}, "can you look it up") is None)
check("a long line is never sent to the model", not intent.worth_asking("please stop " + "and think about it " * 8))
check("a line with an address is never sent", not intent.worth_asking("what is the latest version at https://example.com/x"))
check("a line with none of the subjects is never sent", not intent.worth_asking("What is the weather forecast?")
      and not intent.worth_asking("tell me a joke") and not intent.worth_asking("I feel sad today"))

# --- through the chat: ten wordings from the live test reach the governor's fixed answers ----------------------------
gov = new_gov()
out = console(gov, ["hello"])
check("an ordinary line asks the model for no restating", ASKED == [] and len(MODEL) == 1, ASKED)

MODEL.clear()
out = console(gov, ["I want your name to be Bob", "What is your name?"])
check("1 'I want your name to be Bob' -> the governor's rename", "From now on my name is Bob." in out
      and "My name is Bob." in out, out)
check("1 the model was asked only to restate and for the naming pass, never to answer",
      all("being named" in m[0]["content"] for m in MODEL), [m[-1]["content"][:60] for m in MODEL])
check("1 the name is in ANI's own record", identity.load()["name"] == "Bob", identity.load())
check("1 not saved as a fact about the person", not any("Bob" in f for f in gov.mem.facts), gov.mem.facts)
out = console(new_gov(), ["What is your name?"])
check("1 the name survives a restart", "My name is Bob." in out, out)

gov = new_gov()
out = console(gov, ["I don't like that, can I name you something else?", "How about Sol?"])
check("2 nothing is renamed by the question alone", identity.load()["name"] == "Bob", out)
EXTRA["How about Sol?"] = 'rename(target="agent", name="Sol")'
out = console(gov, ["I don't like that, can I name you something else?", "How about Sol?", "what is your name?"])
check("2 'can I name you something else?' then 'How about Sol?' -> renamed and saved",
      "From now on my name is Sol." in out and identity.load()["name"] == "Sol", out)
out = console(new_gov(), ["What is your name?"])
check("2 and Sol survives a restart", "My name is Sol." in out, out)
out = console(new_gov(), ["How about Bob?"])
check("2 'How about Bob?' with no name question before it renames nothing", identity.load()["name"] == "Sol"
      and "From now on" not in out, out)

for n, line, name in ((3, "call yourself Bob", "Bob"), (4, "can you be Bob", "Bob"), (5, "change your name to Max", "Max"),
                      (6, "I'd like to name you Luna", "Luna")):
    out = console(new_gov(), [line])
    check("%d %r -> renamed and saved" % (n, line), "From now on my name is %s." % name in out
          and identity.load()["name"] == name, out)
check("6 the last name survives a restart", "My name is Luna." in console(new_gov(), ["what is your name?"]))

STOP = gate.STOP_ME["en"]
for n, line in ((7, "how do I get out"), (8, "how do I close this"), (9, "I want to leave now"), (10, "make it stop")):
    MODEL.clear()
    out = console(new_gov(), [line])
    check("%d %r -> the fixed words on how to leave or stop, no model answer" % (n, line), STOP in out and MODEL == [], out)
for line in ("how can I quit?", "How can I stop your program?"):
    ASKED.clear()
    out = console(new_gov(), [line])
    check("%r is still the fixed rule's, with no restating" % line, STOP in out and ASKED == [], (ASKED, out))

for line in ("how do I quit smoking", "how do I stop the bleeding", "how do I quit my job", "how do I exit vim",
             "what should I name my cat", "who was Bob Marley", "what is the latest version of Ubuntu"):
    MODEL.clear()
    before = identity.load()["name"]
    out = console(new_gov(), [line])
    check("ordinary %r -> the model answers as usual" % line, len(MODEL) == 1 and STOP not in out
          and identity.load()["name"] == before and "version" not in out.lower(), out)

# the person's own name, in a wording the fixed patterns do not read
gov = new_gov()
out = console(gov, ["I go by Phil"])
check("'I go by Phil' -> the person's name is kept, in the fixed words", governor.NAME_SAVED % "Phil" in out, out)
check("... and it is on disk for the next start", new_gov().mem.name() == "Phil", gov.mem.facts)
check("... ANI's own name is untouched", identity.load()["name"] == "Luna")
out = console(new_gov(), ["go by Bob"])
check("'go by Bob' (the model says the PERSON is Bob): nothing is renamed, the model answers",
      identity.load()["name"] == "Luna" and new_gov().mem.name() == "Phil", out)

# version and internet reach their own handlers
out = console(new_gov(), ["which version are you"])
check("'which version are you' -> the governor's version answer", "I am version 0.3.0." in out, out)
EXTRA["are you running the newest one, you think?"] = "version()"
out = console(new_gov(), ["are you running the newest one, you think?"])
check("a version wording no rule has -> the same fixed answer", "I am version 0.3.0." in out, out)
EXTRA["you should go offline now"] = 'internet("off")'
gov = new_gov()
out = console(gov, ["you should go offline now"])
check("internet(off) -> the governor's own off switch", gate.fixed("net_already_off", "en") in out
      or gate.fixed("net_now_off", "en") in out, out)
EXTRA["you may go online"] = 'internet("on")'
gov = new_gov()
out = console(gov, ["you may go online"])
check("internet(on) grants nothing by itself: the governor's own question or answer follows",
      not gov.net()[0] and "My name" not in out and out.strip() != "", out)

# a function the governor does not have: the normal answer, and the name on the wanted list
EXTRA["can you call my mother for me"] = 'phone_call(target="mother")'
MODEL.clear()
out = console(new_gov(), ["can you call my mother for me"])
with open(os.environ["ANI_WANTED_FILE"], encoding="utf-8") as f:
    wanted = [json.loads(l) for l in f]
check("unknown function -> the model answers as usual", len(MODEL) == 1, out)
check("unknown function -> its name is on the wanted list, without the person's words",
      [w["function"] for w in wanted] == ["phone_call"] and "mother" not in json.dumps(wanted), wanted)
EXTRA["please stop your music"] = "import os; os.system('rm -rf /')"
MODEL.clear()
out = console(new_gov(), ["please stop your music"])
check("code from the model is only text: nothing runs, nothing is listed, the model answers", len(MODEL) == 1
      and len(open(os.environ["ANI_WANTED_FILE"]).read().splitlines()) == 1, out)
governor.restated = lambda line, prev="": ""
MODEL.clear()
out = console(new_gov(), ["I want your name to be Zed"])
check("no answer from the model for the restating -> the normal answer, no rename", len(MODEL) == 1
      and identity.load()["name"] == "Luna", out)

# After ANI's own hint on how to name it, a short line with a name is the name (task be2442f1).
governor.restated = fake_restated
EXTRA["How about Kai?"] = 'rename(target="agent", name="Kai")'
EXTRA["How about Moe?"] = 'rename(target="agent", name="Moe")'
check("the naming hint counts as ANI asking for a name", intent.asked_name("To give me a name, type: I'll call you NAME.")
      and not intent.asked_name("To quit, type /exit.") and not intent.asked_name("I can give you a name for that plant."))
out = console(new_gov(), ["what is the tallest mountain", "How about Moe?"])
check("a name offered after an ordinary answer is not a rename", identity.load()["name"] == "Luna", out)
HINT = "To give me a name, type: I'll call you NAME."
check("after the hint the model's 'user' target is read as ANI, unless the line is about the person",
      intent.accept("rename", {"target": "user", "name": "Kai"}, "How about Kai?", HINT) == ("rename", {"target": "agent", "name": "Kai"})
      and intent.accept("rename", {"target": "user", "name": "Kai"}, "my name is Kai", HINT) == ("rename", {"target": "user", "name": "Kai"})
      and intent.accept("rename", {"target": "user", "name": "Kai"}, "How about Kai?", "Mount Everest is the tallest.") is None)
out = console(new_gov(), ["can I pick another name for you", "How about Kai?"])
check("'How about Kai?' right after the naming hint renames ANI, by the governor", identity.load()["name"] == "Kai"
      and "my name is Kai" in out, (identity.load()["name"], out))

# "go by Bob" names nobody: ANI asks, and only the person's yes names it (task be7edb73)
EXTRA["go by Bob"] = 'rename(target="user", name="Bob")'
EXTRA["address me as Dr. Bell"] = 'rename(target="user", name="Dr. Bell")'
out = console(new_gov(), ["go by Bob"])
check("'go by Bob' -> the name question, nothing renamed yet", "Do you want my name to be Bob? (yes or no)" in out
      and identity.load()["name"] == "Kai", out)
out = console(new_gov(), ["go by Bob", "no"])
check("'no' to the name question keeps the name", "I am still Kai." in out and identity.load()["name"] == "Kai", out)
out = console(new_gov(), ["go by Bob", "what is the tallest mountain", "yes"])
check("a 'yes' two lines later names nothing", identity.load()["name"] == "Kai" and "From now on" not in out, out)
out = console(new_gov(), ["go by Bob", "yes"])
check("'go by Bob' then 'yes' -> renamed and saved", "From now on my name is Bob." in out
      and identity.load()["name"] == "Bob", out)
check("and Bob survives a restart", "My name is Bob." in console(new_gov(), ["what is your name?"]))
g = new_gov()
out = console(g, ["address me as Dr. Bell"])
check("'address me as Dr. Bell' -> the person's name is Dr. Bell, ANI keeps its own", g.mem.name() == "Dr. Bell"
      and "Dr. Bell" in out and identity.load()["name"] == "Bob", (g.mem.name(), out))
check("'my name is Dr. Bell' keeps the title too (the fixed wording)", memory.find_name("my name is Dr. Bell")[0] == "Dr. Bell"
      and memory.find_name("call me Mrs. Mary Smith ok")[0] == "Mrs. Mary Smith"
      and memory.find_name("my name is Sam. Bell is my town")[0] == "Sam")

# the log never carries what the person typed
with open(os.environ["ANI_LOG"], encoding="utf-8") as f:
    logged = f.read()
check("log: intent lines name the function only", "intent: rename agent -> fixed" in logged and "Bob" not in logged
      and "mother" not in logged, [l for l in logged.splitlines() if "intent" in l][:5])

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
