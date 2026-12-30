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


def fake_restated(line, prev="", asked=""):
    ASKED.append(line)
    if line in EXTRA:
        return EXTRA[line]
    return RECORDED.get((line, prev if intent.asked_name(prev) else ""), "none()")


def fake_ask(messages, **kw):
    MODEL.append(messages)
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


def names():
    return identity.names()


def sysmsg(i=-1):
    return MODEL[i][0]["content"] if MODEL else ""


NOTE = "OK, %s is on your list of names."


def key(call):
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
          or (r["line"], key(call)) == ("go by Bob", "none")):
        right += 1          # quit and stop share one fixed answer; "go by Bob" names nobody, so it is left as is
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
check("recorded: 'go by Bob' names nobody, so it is not acted on (no name question, Phil 2026-12-28 20:55)",
      intent.accept(*intent.read(RECORDED[("go by Bob", "")]), "go by Bob") is None)

# --- the second recording (2026-12-27 03:10, task be7edb73): naming orders, titles, and lines that only look like them
with open(os.path.join(HERE, "fixtures", "intent_recorded_2.jsonl"), encoding="utf-8") as f:
    ROWS2 = [json.loads(l) for l in f if l.strip()]
fired2, bad2 = [], []
for r in ROWS2:
    go = intent.worth_asking(r["line"])
    call = intent.accept(*intent.read(r["raw"]), r["line"]) if go else None
    k = key(call)
    if r["kind"] == "ordinary":
        (fired2 if call else []).append((r["line"], k))
    elif k.lower() != ("none" if r["want"] == "left" or r["want"].startswith("ask:") else r["want"].lower()):
        bad2.append((r["line"], k, r["want"]))
check("recording 2: no ordinary line fires a function (%d lines)" % sum(r["kind"] == "ordinary" for r in ROWS2),
      fired2 == [], fired2)
check("recording 2: every command wording does what is wanted (rename, or left to the model: 'go by Bob')",
      bad2 == [], bad2)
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
check("1 'I want your name to be Bob' -> Bob added to ANI's names", names() == ["ANI", "Bob"], identity.load())
check("1 the rename line gets the governor's fixed reply, never the model (Phil 12-29 15:55)", len(MODEL) == 1
      and NOTE % "Bob" not in sysmsg(0)
      and "This is your list of names: ANI, Bob. Any of them is acceptable." in sysmsg(0), [sysmsg(0)[-80:]])
check("1 fixed reply: 'Okay, you can call me Bob. I also go by ANI.'",
      "Okay, you can call me Bob. I also go by ANI." in out and "my name is" not in out.lower(), out)
check("1 not saved as a fact about the person", not any("Bob" in f for f in gov.mem.facts), gov.mem.facts)

gov = new_gov()
out = console(gov, ["I don't like that, can I name you something else?", "How about Sol?"])
check("2 nothing is added by the question alone", names() == ["ANI", "Bob"], out)
EXTRA["How about Sol?"] = 'rename(target="agent", name="Sol")'
out = console(gov, ["I don't like that, can I name you something else?", "How about Sol?", "what is your name?"])
check("2 'can I name you something else?' then 'How about Sol?' -> Sol added at the end", names() == ["ANI", "Bob", "Sol"], out)
out = console(new_gov(), ["How about Bob?"])
check("2 'How about Bob?' with no name question before it changes nothing", names() == ["ANI", "Bob", "Sol"], out)

for n, line, name in ((3, "call yourself Bob", "Bob"), (4, "can you be Bob", "Bob"), (5, "change your name to Max", "Max"),
                      (6, "I'd like to name you Luna", "Luna")):
    MODEL.clear()
    out = console(new_gov(), [line])
    check("%d %r -> on the list once, the governor's fixed reply" % (n, line), names().count(name) == 1
          and ("Okay, you can call me %s." % name) in out and not MODEL, (names(), out))
MODEL.clear()
console(new_gov(), ["what is your name?"])
check("6 the list survives a restart, in order", "This is your list of names: ANI, Bob, Sol, Max, Luna." in sysmsg(),
      sysmsg()[:300])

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
    before = names()
    out = console(new_gov(), [line])
    check("ordinary %r -> the model answers as usual" % line, len(MODEL) == 1 and STOP not in out
          and names() == before and "version" not in out.lower(), out)

# the person's own name, in a wording the fixed patterns do not read
gov = new_gov()
out = console(gov, ["I go by Phil"])
check("'I go by Phil' -> the person's name is kept, in the fixed words", governor.NAME_SAVED % "Phil" in out, out)
check("... and it is on disk for the next start", new_gov().mem.name() == "Phil", gov.mem.facts)
check("... ANI's own names are untouched", names() == ["ANI", "Bob", "Sol", "Max", "Luna"])
MODEL.clear()
out = console(new_gov(), ["go by Mo"])
check("'go by Mo' (the model says the PERSON is Mo): nothing is renamed, the model answers",
      "Mo" not in names() and new_gov().mem.name() == "Phil" and len(MODEL) == 1
      and "on your list of names." not in sysmsg(), out)

# questions about ANI's own code are the governor's answer, never the model's (Phil 12-29 15:20, task f0957917)
for q in ("Where can I find your source code?", "are you open source?", "can I see your code?"):
    MODEL.clear()
    out = console(new_gov(), [q])
    check("%r -> ANI's own source answer, the model is not asked" % q,
          governor.SOURCE_ANSWER in out and not MODEL and "Gemma" not in out, out)

# version and internet reach their own handlers
out = console(new_gov(), ["which version are you"])
check("'which version are you' -> the governor's version answer", "I am version 0.3.0." in out, out)
EXTRA["are you running the newest one, you think?"] = "version()"
out = console(new_gov(), ["are you running the newest one, you think?"])
check("a version wording no rule has -> the same fixed answer, no number (not asked for)",
      "I am version" not in out and "0.3.0" not in out and ("up to date" in out or "check" in out), out)
EXTRA["what number version are you on?"] = "version()"
out = console(new_gov(), ["what number version are you on?"])
check("a version-number wording no rule has -> the number is said", "I am version 0.3.0." in out, out)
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
governor.restated = lambda line, prev="", asked="": ""
MODEL.clear()
out = console(new_gov(), ["I want your name to be Zed"])
check("no answer from the model for the restating: 'I want your name to be Zed' is still caught by the governor's"
      " own rule (identity.GIVE, 0.3.1)", not MODEL and "Zed" in names() and "Okay, you can call me Zed." in out, out)

# After ANI's own hint on how to name it, a short line with a name is the name (task be2442f1).
governor.restated = fake_restated
EXTRA["How about Kai?"] = 'rename(target="agent", name="Kai")'
EXTRA["How about Moe?"] = 'rename(target="agent", name="Moe")'
check("the naming hint counts as ANI asking for a name", intent.asked_name("To give me a name, type: I'll call you NAME.")
      and not intent.asked_name("To quit, type /exit.") and not intent.asked_name("I can give you a name for that plant."))
# replay 12-30 row 5 (task 898da257): the model asked "call me?" and the governor's verify question came after it
ROW5 = ("Yes, Alex, you can name me something else! I am open to suggestions. What would you like to call me?\n\n"
        "Let me verify that. Can I have your permission to check the internet for that? You can say yes for this one "
        "question, give me standing permission, or say no.")
check("'What would you like to call me?' asks for a name", intent.asked_name("What would you like to call me?"))
for said in ("That is perfectly fine, Alex. You can name me whatever you like. I am happy to be called anything you prefer.",
             "Yes, Alex. You can name me whatever you like. I am here to assist you in any way I can, within the "
             "limitations of my current capabilities."):       # replay 12-30 repeats 2 and 3, row 5: no question at all
    check("an invitation to name it counts: %s" % said[:40], intent.asked_name(said + "\n\nLet me verify that. Can I "
          "have your permission to check the internet for that?"))
check("'you can call me' about something else is not it", not intent.asked_name("If it breaks, call the shop."))
check("'You can call me ANI.' tells its name, it does not ask", not intent.asked_name("You can call me ANI.")
      and not intent.asked_name("Okay, you can call me Bob. I also go by ANI."))
check("'call me whatever you like' asks", intent.asked_name("Sure. Call me whatever you like."))
check("a governor verify question after it does not hide that", intent.asked_name(ROW5))
check("nor the internet-off reason", intent.asked_name("What would you like to call me?\n\nMy internet is off right now: network."))
for said, line in (("What should I call you?", "Phil"), ("Would you like me to call you a taxi?", "Yes, Sam"),
                   ("I can't call you, I have no phone. Can I help otherwise?", "No thanks, Bob")):
    check("ANI asking about the person is no name question: %s" % said[:30], not intent.asked_name(said)
          and intent.accept("rename", {"target": "agent", "name": line.split()[-1]}, line, said) is None)
check("the model's own 'My internet is off' keeps its later question (gonk 7b2aa896)", intent.asked_name(
      "Sure. My internet is off right now, so I cannot look that up. What would you like to call me?"))
check("and with the governor's paragraph after it too", intent.asked_name(
      "Sure. My internet is off right now, so I cannot look that up. What would you like to call me?\n\n"
      "My internet is off right now: network."))
check("so 'How about Bob?' is worth asking after it", intent.worth_asking("How about Bob?", ROW5))
check("the model is shown ANI's own question, not the verify line", "call me?" in intent.messages("How about Bob?", ROW5)[1]
      ["content"] and "verify" not in intent.messages("How about Bob?", ROW5)[1]["content"])
check("a verify question alone is not a name question", not intent.asked_name(
      "Paris is the capital.\n\nLet me verify that. Can I have your permission to check the internet for that?"))
RUN3 = ("Yes, you can! I am open to suggestions. Please let me know what you would like to call me. I will try my "
        "best to respond accordingly.\n\nLet me verify that. Can I have your permission to check the internet for that?")
check("'what you would like to call me' mid-answer asks (12-30 run3 row 5)", intent.asked_name(RUN3))
ASK = "Can I name you something else?"
NOQ = "Yes, of course. I am happy to help."      # an answer that says nothing about a name
check("the person's own 'can I name you something else?' counts, whatever ANI said", intent.asked_name(NOQ, ASK)
      and intent.worth_asking("How about Bob?", NOQ, ASK) and "call" not in NOQ)
for q in ("can I name you something else?", "Could I call you something else?", "may I rename you?", "can i give... no. Can I call you by a different name?"):
    check("person asks to name ANI: %s" % q, intent.asked_name("", q))
for q in ("what should I call you?", "What can I call you?", "Can I call you?", "can I call you later?", "can you call me Bob?", "Can I name my cat Bob?", "what should I call my dog?", ""):
    check("not a naming question: %r" % q, not intent.asked_name(NOQ, q))
check("ANI's answer goes to the model when the person asked", "happy to help" in intent.messages("How about Bob?", NOQ, ASK)[1]["content"])
check("'How about Bob?' read as the person's name still names ANI after the person asked",
      intent.accept("rename", {"target": "user", "name": "Bob"}, "How about Bob?", NOQ, ASK) == ("rename", {"target": "agent", "name": "Bob"}))
check("but 'call me Bob' after it names the person", intent.accept("rename", {"target": "user", "name": "Bob"}, "call me Bob", NOQ, ASK)
      == ("rename", {"target": "user", "name": "Bob"}))
check("without the person's question 'How about Bob?' is not taken", intent.accept("rename", {"target": "user", "name": "Bob"},
      "How about Bob?", NOQ) is None)
check("governor.you_prev is the person's line before ANI's answer", governor.you_prev(
      [{"role": "user", "content": ASK}, {"role": "assistant", "content": NOQ}]) == ASK and governor.you_prev([]) == ""
      and governor.you_prev([{"role": "assistant", "content": NOQ}]) == "")
out = console(new_gov(), ["what is the tallest mountain", "How about Moe?"])
check("a name offered after an ordinary answer is not a rename", "Moe" not in names(), out)
HINT = "To give me a name, type: I'll call you NAME."
check("after the hint the model's 'user' target is read as ANI, unless the line is about the person",
      intent.accept("rename", {"target": "user", "name": "Kai"}, "How about Kai?", HINT) == ("rename", {"target": "agent", "name": "Kai"})
      and intent.accept("rename", {"target": "user", "name": "Kai"}, "my name is Kai", HINT) == ("rename", {"target": "user", "name": "Kai"})
      and intent.accept("rename", {"target": "user", "name": "Kai"}, "How about Kai?", "Mount Everest is the tallest.") is None)
MODEL.clear()
out = console(new_gov(), ["can I pick another name for you", "How about Kai?"])
check("'How about Kai?' right after the naming hint adds Kai", names()[-1] == "Kai"
      and "Okay, you can call me Kai." in out, (names(), out))

# "go by Bob" names nobody: no name question any more (Phil 2026-12-28 20:55), the model answers it as usual
EXTRA["go by Bob"] = 'rename(target="user", name="Bob")'
EXTRA["address me as Dr. Bell"] = 'rename(target="user", name="Dr. Bell")'
EXTRA["go by Zia"] = 'rename(target="user", name="Zia")'
MODEL.clear()
out = console(new_gov(), ["go by Zia", "yes"])
check("'go by Zia' -> no name question, nothing added, both lines answered by the model",
      "yes or no" not in out and "Zia" not in names() and len(MODEL) == 2, out)
g = new_gov()
out = console(g, ["address me as Dr. Bell"])
check("rename(user): 'address me as Dr. Bell' -> Dr. Bell joins the person's names, ANI's names untouched",
      g.mem.names()[-1] == "Dr. Bell" and governor.NAME_SAVED % "Dr. Bell" in out and "Bell" not in " ".join(names()),
      (g.mem.names(), out))
check("'my name is Dr. Bell' keeps the title too (the fixed wording)", memory.find_name("my name is Dr. Bell")[0] == "Dr. Bell"
      and memory.find_name("call me Mrs. Mary Smith ok")[0] == "Mrs. Mary Smith"
      and memory.find_name("my name is Sam. Bell is my town")[0] == "Sam")

# the log never carries what the person typed
with open(os.environ["ANI_LOG"], encoding="utf-8") as f:
    logged = f.read()
check("log: intent lines name the function only", "intent: rename agent -> names" in logged and "Bob" not in logged
      and "mother" not in logged, [l for l in logged.splitlines() if "intent" in l][:5])

# ANI asks the person's name back: a bare name never renames ANI, whichever target the model wrote (trailblazer
# review of f3b72d7, 12-30: "What should I call you?" -> "I'm ANI. What's your name?" -> "Phil" renamed ANI).
for back in ("I'm ANI. What's your name?", "You can call me ANI. And you?", "I am ANI. What should I call you?",
             "I am ANI, a private assistant. What is your name?"):
    for tgt in ("user", "agent"):
        check("ask-back %r + 'Phil' as %s renames nothing" % (back, tgt),
              intent.accept("rename", {"target": tgt, "name": "Phil"}, "Phil", back, "What should I call you?") is None
              and not intent.asked_name(back, "what should I call you?"))
check("ask-back does not stop 'my name is Phil'", intent.accept("rename", {"target": "user", "name": "Phil"}, "my name is Phil",
      "I'm ANI. What's your name?", "What should I call you?") == ("rename", {"target": "user", "name": "Phil"}))
check("ANI asking for its own name still counts", intent.asked_name("Sure. What would you like to call me?", "can I name you something else?")
      and intent.asked_name("What name would you like me to use?"))
# "What should I call you?" asks ANI's name: nothing after it renames ANI, ask-back or not (gonk 0.3.8 re-check 5cc0f888).
for said, line, nm in (("I'm ANI, a chatbot running on your computer. Nice to meet you!", "Phil", "Phil"),
                       ("You can call me ANI.", "Thanks, Sam", "Sam")):
    for tgt in ("user", "agent"):
        check("'What should I call you?' -> %r -> %r as %s renames nothing" % (said, line, tgt),
              intent.accept("rename", {"target": tgt, "name": nm}, line, said, "What should I call you?") is None)
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
