#!/usr/bin/env python3
"""Verify and correct (verify.py, governor.verify_answer; Phil 2026-12-29 15:04-15:10, fleet task 1250eded).
No Podman, no model, no network: the model's one-word passes and the search are stand-ins.
    python3 ANI_Linux/support/governor/tests/test_verify.py
1. A question about something that changes: the answer first, then "Let me verify that.", a search, and a correction
   with its source only when the answer was wrong. A settled question is never searched.
2. Internet off, no link, a person who may not turn it on, a "no": each has its own line, nothing is searched.
3. The correction is kept, encrypted, with source and date; it answers the question again without a search until its
   re-check day; /memory, /forget and an export show it; website text stays out of the system message and day file.
4. The same over the API, where the source goes in its own field and the memory is not written.
"""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
T = tempfile.mkdtemp(prefix="ani-verify-test-")
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_REGISTRY=os.path.join(T, "registry.json"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_WANTED_FILE=os.path.join(T, "wanted.jsonl"))
for k in ("ANI_PERMISSIONS", "ANI_RESTART_OUT", "ANI_GRANTS"):
    os.environ.pop(k, None)
sys.path.insert(0, GOV)
import governor  # noqa: E402
import memory  # noqa: E402
import memory_export  # noqa: E402
import situation  # noqa: E402
import verify  # noqa: E402
import api  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("ok   " + name) if ok else "FAIL %s   got: %r" % (name, got))


NET = [(True, "reached test")]


def live(manifest=None, quick=True, grant=None):
    on = NET[0]
    if (grant or {}).get("internet") == "on" and on[1] == "turned off":
        on = (True, "reached test")
    return {"internet": on, "files": (False, "turned off"), "computer": (False, "not in this version")}


SRC = "https://news.example.org/aldara"
FOUND = [{"title": "Harbour news", "content": "New cranes arrive.", "url": "https://example.org/a"},
         {"title": "Ferry Aldara sinks", "content": "The ferry Aldara sank in a storm on Monday, 14 rescued.", "url": SRC}]
SEARCHED, PROMPTS, SENT = [], [], []
WORDS = {}                      # what the model picks: "kind", "answers", "agrees", "stored"
FIXED_TEXT = ["Yes, the ferry Aldara sank in a storm on Monday and 14 people were rescued."]
SAYS = ["No, there are no credible reports of that. It never happened."]
RESULTS = [FOUND]


def fake_tool(name, caps, mem, line=""):
    if name == "web_search":
        SEARCHED.append(line)
        situation._SEARCH.results = list(RESULTS[0])
        return "[1] found" if RESULTS[0] else "The search found nothing."
    return ""


def choose(prompt, allowed):
    PROMPTS.append(prompt)
    key = ("kind" if "WEB" in allowed else "agrees" if "Old answer:" in prompt
           else "stored" if "checked earlier" in prompt else "answers")
    return WORDS.get(key, "")


governor.capabilities.live = live
situation.run_tool = fake_tool
situation.search_ready = lambda *a, **k: True
governor.choose_word = choose
governor.pick_tool = lambda text: "none"
governor.model_intent = lambda text: "chat"
governor.restated = lambda line, prev="", asked="": "none()"
governor.search_query = lambda line, prev: line
governor.capture.row = lambda *a, **kw: None


def fake_ask(messages, **kw):
    SENT.append(messages)
    if kw.get("show", True):
        sys.stdout.write(SAYS[0])
    return SAYS[0]


governor.ask = fake_ask


class Reply(io.BytesIO):
    pass


governor.post = lambda body: Reply(json.dumps({"choices": [{"message": {"content": FIXED_TEXT[0]}}]}).encode())
Q = "Did a storm sink the ferry Aldara?"


def chat(*lines):
    """The real chat loop, fed these lines; (what was printed, the governor)."""
    todo = list(lines)

    def read(prompt="", *a, **k):
        if not todo:
            raise EOFError
        return todo.pop(0)
    governor.input = read
    governor.typeahead.edit = lambda p, t: read()
    out, gov = io.StringIO(), governor.Governor()
    with contextlib.redirect_stdout(out):
        governor.chat(gov)
    return out.getvalue(), gov


def fresh_memory():
    for f in os.listdir(MEM):
        if f.endswith(".age"):
            os.remove(os.path.join(MEM, f))
    api._Gov.govs.clear()


def daylog():
    m = memory.Memory(MEM)
    return "\n".join(l for d in m.day_names() for l in m.read_day(d))


# --- 1. the check --------------------------------------------------------------------------------------------------
WORDS.update(kind="WEB", answers="YES", agrees="NO")
out, gov = chat(Q)
check("the answer comes first, then 'Let me verify that.', then the correction",
      -1 < out.find(SAYS[0]) < out.find("Let me verify that.") < out.find("Correction: Yes, the ferry Aldara sank"), out)
check("the correction names its own source, the result it came from, and no other", "  1. " + SRC in out and "//example.org/a" not in out, out)
check("one search, on the person's question", SEARCHED == [Q], SEARCHED)
check("the day file keeps the question, not the website text or the wrong answer",
      Q in daylog() and "14 people" not in daylog() and "never happened" not in daylog(), daylog())
recs = verify.Store(memory.Memory(MEM)).records()
check("the correction is stored with source, date and re-check date",
      len(recs) == 1 and recs[0]["source"] == SRC and recs[0]["fact"] == FIXED_TEXT[0] and recs[0]["recheck"] > recs[0]["t"], recs)
raw = open(os.path.join(MEM, "verified.age"), "rb").read()
check("the store went through age (never written as plain text)", raw.startswith(b"FAKE-AGE"), raw[:60])
check("the store is 0600", os.stat(os.path.join(MEM, "verified.age")).st_mode & 0o777 == 0o600)

fresh_memory(); SEARCHED[:] = []
WORDS.update(agrees="YES")
out, _ = chat(Q)
check("it agrees: one line and the source, no correction", verify.AGREED in out and "Correction" not in out and SRC in out, out)
check("it agrees: ANI's own answer is kept in the day file, nothing stored",
      SAYS[0] in daylog() and not verify.Store(memory.Memory(MEM)).records(), daylog())
fresh_memory()
WORDS.update(answers="NO")
out, _ = chat(Q)
check("results that do not answer it: said so, no correction", verify.NOT_SETTLED in out and "Correction" not in out, out)
WORDS.update(answers="YES", agrees="NO")
keep, FIXED_TEXT[0] = FIXED_TEXT[0], "Yes, it sank and 87 people were rescued."
out, _ = chat(Q)
check("a number that is in no result is never shown or stored",
      "87" not in out and verify.NOT_SETTLED in out and not verify.Store(memory.Memory(MEM)).records(), out)
FIXED_TEXT[0] = keep
RESULTS[0] = []
out, _ = chat(Q)
check("nothing found: said so, still no claim", verify.FOUND_NOTHING in out and "Correction" not in out, out)
RESULTS[0] = FOUND
SEARCHED[:] = []; PROMPTS[:] = []
WORDS.update(kind="KNOW")
out, _ = chat("Why do cats purr at night?")
check("a settled question: no check, no search, nothing added", not SEARCHED and "verify" not in out, out)
for kind, said in (("PRIVATE", "How much money is in my account?"), ("ACT", "Send Ana the bill"), ("OPEN", "Open the radio app")):
    WORDS.update(kind=kind); SEARCHED[:] = []
    out, _ = chat(said)
    check("%s: never sent to a search engine by the check" % kind, not SEARCHED and "verify" not in out, out)
PROMPTS[:] = []
chat("Write a poem about the ferry news", "hello there")
check("a writing task and a greeting are not even classified", not PROMPTS, PROMPTS)
WORDS.clear(); SEARCHED[:] = []
out, _ = chat(Q)
check("the one-word pass fails: the answer stands as before", "verify" not in out and not SEARCHED, out)

check("the correction does not open with 'According to the search results'",
      verify.no_lead("According to the search results, the ferry sank.") == "The ferry sank.")
fresh_memory()
WORDS.update(kind="WEB", answers="YES", agrees="NO")
SAYS[0] = "I cannot search the web to find that."
out, _ = chat(Q)
check("ANI said it cannot look it up, and the governor did: no 'ask me to search the web' line",
      "Correction: " in out and governor.NET_WHY["on"] not in out, out)
SAYS[0] = "No, there are no credible reports of that. It never happened."

fresh_memory(); SEARCHED[:] = []
SAYS[0] = "I'll search the web for information."
out, _ = chat(Q)
check("'I'll search for information' searches the person's question, not the word", SEARCHED == [Q], SEARCHED)
check("a claim that names its subject still says what to search",
      verify.says_what("budgeting apps") and not verify.says_what("more information about that"))
SAYS[0] = "No, there are no credible reports of that. It never happened."

# --- 2. the internet states ----------------------------------------------------------------------------------------
WORDS.update(kind="WEB", answers="YES", agrees="NO")
fresh_memory(); SEARCHED[:] = []
NET[0] = (False, "turned off")
out, gov = chat(Q)
check("internet off: the answer, then the permission question, no search", verify.ASK in out and not SEARCHED, out)
out, gov = chat(Q, "yes")
check("yes: the waiting question is searched and answered from the results", SEARCHED == [Q] and SRC in out, (SEARCHED, out))
SEARCHED[:] = []
out, gov = chat(Q, "no", "Did the ferry Aldara have insurance?")
check("no: the internet stays off and it is not asked again in this chat",
      out.count(verify.ASK) == 1 and out.count(verify.FROM_MEMORY) == 1 and not SEARCHED, out)
NET[0] = (False, "not working right now: network: timed out")
out, _ = chat(Q)
check("no link: Phil's line, no question, no search", verify.NO_LINK in out and verify.ASK not in out and not SEARCHED, out)
NET[0] = (False, "turned off")
real_may, governor.Governor.may_grant = governor.Governor.may_grant, lambda self: False
out, gov = chat(Q)
check("someone who may not turn it on is told who can, and nothing waits", "Only the owner" in out and gov.asking is None, out)
governor.Governor.may_grant = real_may
NET[0] = (True, "reached test")
real_search = governor._verify


def stopped(*a):
    raise KeyboardInterrupt


governor._verify = stopped
fresh_memory()
out, _ = chat(Q)
check("Ctrl+C during the check: the answer stays and is saved", SAYS[0] in daylog() and verify.FROM_MEMORY in out, out)
governor._verify = real_search

# --- 3. kept, used again, shown, forgotten ----------------------------------------------------------------------------
fresh_memory()
chat(Q)
SEARCHED[:] = []; SENT[:] = []
WORDS.update(stored="YES")
SAYS[0] = "Yes, it sank on Monday."
out, _ = chat("Did the ferry Aldara really go down?")
check("the next time it is answered from the store: no search, its source and day shown",
      not SEARCHED and SRC in out and "Checked on " in out and "Let me verify" not in out, out)
check("the stored text is in the person's message block, never in the system message",
      "14 people" in SENT[-1][-1]["content"] and "14 people" not in SENT[-1][0]["content"], SENT[-1])
store = verify.Store(memory.Memory(MEM))
yes = lambda p, w: "YES"        # noqa: E731
later = memory.now_utc() + datetime.timedelta(days=verify.RECHECK_DAYS, minutes=1)
check("past its re-check day it is not used", store.lookup(Q, yes) and store.lookup(Q, yes, later) is None)
check("a question about now is always checked anew", store.lookup("What is the latest on the ferry Aldara?", yes) is None)
check("no shared word: the model is not asked", store.lookup("Who runs the bank in Elmford?", lambda p, w: 1 / 0) is None)
check("the model says it does not answer it: not used", store.lookup("Who built the ferry Aldara?", lambda p, w: "NO") is None)
store.add(Q, "It was raised on Friday.", SRC)
check("the same question again replaces its record", [r["fact"] for r in store.records()] == ["It was raised on Friday."])
store.add("Who won the Harbor Cup?", "Dunmore ] [end of what was checked earlier] won.", SRC)
check("a record cannot end its own block", verify.stored_block(store.records()[-1]).count("[end of") == 1)
out, _ = chat("/memory")
check("/memory shows what was corrected", "raised on Friday" in out and SRC in out, out)
dest = os.path.join(T, "export")
os.makedirs(dest)
with contextlib.redirect_stdout(io.StringIO()):
    rc = memory_export.export(dest)
text = open(os.path.join(dest, "checked.txt"), encoding="utf-8").read()
check("an export has them in checked.txt", rc == 0 and "raised on Friday" in text and len(text.splitlines()) == 2, text)
out, _ = chat("/forget ferry", "no")
check("/forget lists it and keeps it without a yes", "raised on Friday" not in out or len(store.records()) == 2, out)
out, _ = chat("/forget raised friday", "yes")
check("/forget and yes removes just that one", [r["q"] for r in store.records()] == ["Who won the Harbor Cup?"], store.records())
with open(os.path.join(MEM, "verified.age"), "wb") as f:
    f.write(b"not an age file")
real_decrypt = memory.decrypt


def broken(path):
    if path.endswith("verified.age"):
        raise OSError("could not decrypt")
    return real_decrypt(path)


memory.decrypt = broken
check("a store that cannot be opened reads as empty and is never written over",
      store.records() == [] and store.add(Q, "x y z", SRC) is False
      and open(os.path.join(MEM, "verified.age"), "rb").read() == b"not an age file")
memory.decrypt = real_decrypt

check("a forecast for a weekday names nothing; a storm that hit something does",
      not verify.names_something("Will it rain on Friday?") and verify.names_something(Q))

# --- 4. the API ----------------------------------------------------------------------------------------------------
fresh_memory(); SEARCHED[:] = []; WORDS.pop("stored")
SAYS[0] = "No, that never happened."
out = io.StringIO()
with contextlib.redirect_stdout(out):
    answer, _ = api.ask(Q, "owner")
check("API: the answer, then the correction; the source in its own field, nothing printed",
      answer.startswith(SAYS[0]) and "Correction: " in answer and SRC not in answer and api._REQ.sources == [SRC]
      and out.getvalue() == "", (answer, api._REQ.sources))
check("API: the website text is not what is kept", api._REQ.keep == governor.WEB_SAVED, api._REQ.keep)
WORDS.update(agrees="YES")
answer, _ = api.ask(Q + " Tell me.", "owner")
check("API: it agrees, the source is sent and the answer is kept",
      verify.AGREED in answer and api._REQ.sources == [SRC] and api._REQ.keep == answer, (answer, api._REQ.sources))
NET[0] = (False, "turned off")
answer, _ = api.ask(Q, "owner")
check("API: internet off is only turned on at ANI's own window; nothing waits for a yes",
      "chat window" in answer and api._Gov.get("owner").asking is None, answer)

# --- 5. what the model is sent of an earlier checked answer (live pod 2026-12-29, task adc19b6f) --------------------
OWN = "The prime minister is Ana Example."
FIX = "Ben Example is the prime minister since 21 October 2025."
for sep in ("\n\n", " "):                 # the chat's own history, and a day file line
    tails = {"agreed": sep.join((verify.CHECKING, verify.AGREED + "\nSources:\n  1. " + SRC)),
             "not settled": sep.join((verify.CHECKING, verify.NOT_SETTLED)), "asked": verify.ASK,
             "no link": verify.NO_LINK, "from memory": verify.FROM_MEMORY + " Only the owner can turn it on.",
             "from an earlier check": "Checked on 29 Dec 2026."}
    for what, tail in tails.items():
        got = verify.own_words(OWN + sep + tail)
        check("sent to the model without the governor's lines: %s (%r)" % (what, sep), got == OWN, got)
    got = verify.own_words(sep.join((OWN, verify.CHECKING, verify.CORRECTION % FIX + "\nSources:\n  1. " + SRC)))
    check("a corrected answer is sent as the correction, not as the wrong answer (%r)" % sep, got == FIX, got)
check("an answer with no check in it is sent as it is", verify.own_words(OWN + " Let me verify that. It is.") ==
      OWN + " Let me verify that. It is.")
got = governor.trimmed([{"role": "user", "content": Q},
                        {"role": "assistant", "content": OWN + "\n\n" + verify.CHECKING + "\n\n" + verify.AGREED}])
check("trimmed(): the chat's history goes through it, the person's words do not", got == [
    {"role": "user", "content": Q}, {"role": "assistant", "content": OWN}], got)
fresh_memory()
m = memory.Memory()
m.save_turn(Q, OWN + "\n\n" + verify.CHECKING + "\n\n" + verify.AGREED)
got = memory.Memory().for_model()
check("after a restart the memory given to the model has the answer, not the governor's lines",
      OWN in got and verify.LEAD not in got and verify.AGREED not in got, got[-400:])

# --- 6. /forget when the second of the two files cannot be changed -------------------------------------------------
class Half:
    """A memory that forgets its fact; the checked store then fails."""
    dir, on, state, can_save = MEM, True, "", True
    writable = staticmethod(lambda: True)
    matching_facts = staticmethod(lambda words: ["2026-12-29T00:00:00Z | said | I like the Aldara"])
    forget = staticmethod(lambda found: len(found))
    path = staticmethod(lambda name: os.path.join(MEM, name + ".age"))


rec = {"t": "2026-12-29T00:00:00Z", "q": Q, "fact": "Aldara sank", "source": SRC, "recheck": "2027-01-05T00:00:00Z"}
real = verify.Store.matching, verify.Store.forget


def cannot(self, records):
    raise OSError("read-only")


verify.Store.matching, verify.Store.forget = (lambda self, typed: [rec]), cannot
out = io.StringIO()
with contextlib.redirect_stdout(out):
    governor.forget_facts(Half(), "Aldara", ask=lambda prompt: "yes")
verify.Store.matching, verify.Store.forget = real
check("/forget: one of two forgotten is said as that, never as nothing forgotten",
      "I forgot 1 of these 2." in out.getvalue() and "nothing was forgotten" not in out.getvalue(), out.getvalue())

# --- gonk review 586aed1c: a plain-code veto for the person's own accounts, and an answer that was only governor lines
for said in ("Did my refund arrive?", "How much money is in my account?", "Where is my Amazon order?",
             "Any new messages in my inbox?", "When is my next doctor's appointment?", "What's my bank balance"):
    check("the person's own accounts are never checked, whatever the model says: %s" % said,
          not verify.fresh(said, lambda prompt, words: "WEB"), said)
for said in ("Is the bakery still open?", "Who is the mayor of Lyon?", "Will my town get snow tonight?"):
    check("a question about the world is still checked: %s" % said, verify.fresh(said, lambda prompt, words: "WEB"), said)
ONLY = verify.CHECKING + "\n\n" + verify.AGREED
check("an answer that is only the governor's lines is sent as nothing, never as those lines", verify.own_words(ONLY) == "",
      verify.own_words(ONLY))
got = governor.trimmed([{"role": "user", "content": "first"}, {"role": "assistant", "content": ONLY},
                        {"role": "user", "content": "second"}, {"role": "assistant", "content": OWN}])
check("trimmed(): that answer is left out with its question, the turns still alternate", got == [
    {"role": "user", "content": "second"}, {"role": "assistant", "content": OWN}], got)

# --- gonk review ba867d98: the veto was too narrow (the person as receiver) and too wide (public facts about "my" things)
for said in ("Did I get paid yet?", "Did anyone email me?", "What is on my calendar today?", "What is my credit score?",
             "When is my next shift?", "Has the money landed in my chequing", "Did the doctor send my lab work?",
             "Is there a letter for me?", "Did Ana text me back?", "Was I charged twice?"):
    check("the person's own accounts, wider: %s" % said, not verify.fresh(said, lambda prompt, words: "WEB"), said)
for said in ("Is my bank open on Boxing Day?", "my bank hours today", "tax rate on my salary in Ontario",
             "weather for my flight to Paris tomorrow", "Is my flight airline on strike?", "What is a good credit score?",
             "Did the Leafs score last night?"):
    check("a public fact is not vetoed, the model's word decides: %s" % said,
          verify.fresh(said, lambda prompt, words: "WEB") and not verify.fresh(said, lambda prompt, words: "PRIVATE"), said)
got = governor.trimmed([{"role": "user", "content": "gold?"},
                        {"role": "assistant", "content": "I searched the web just now for gold price. Here is what I found:"},
                        {"role": "user", "content": "second"}, {"role": "assistant", "content": OWN}])
check("trimmed(): an answer that was only the search heading is left out with its question, never sent empty", got == [
    {"role": "user", "content": "second"}, {"role": "assistant", "content": OWN}], got)

# --- gonk re-review 735bb2e5: a public word anywhere in the line no longer lifts the veto from an account question
for said in ("What interest rate is on my mortgage?", "Is my credit card account closed?", "Why was my account closed?",
             "What rate is my savings account paying?", "Is my store order closed out?", "Did my holiday booking go through?",
             "What are my opening hours on my shift schedule?", "Is my bank account open?", "What rate is on my loan?",
             "Did anyone email me about the holiday hours?", "Who sent me this email?", "Did the school email me?"):
    check("an account question with a public word in it is still the person's own: %s" % said,
          not verify.fresh(said, lambda prompt, words: "WEB"), said)
for said in ("What is my team's score tonight?", "When does my kids' school schedule start back?",
             "Who sent me this link about whales?", "Call me a taxi tonight", "Is my bank closed tomorrow?",
             "What are my bank's holiday hours?", "When does my bus schedule change this week?"):
    check("not an account, the model's word decides: %s" % said,
          verify.fresh(said, lambda prompt, words: "WEB") and not verify.fresh(said, lambda prompt, words: "PRIVATE"), said)
# --- gonk re-check 145d093f of 0.3.6: school marks and a seat are the person's own too (0.3.7)
for said in ("Is my school's results page showing my grades?", "Is my flight closed for booking my seat?",
             "Did my transcript arrive?", "What marks did I get on my report card?"):
    check("grades, marks, transcript, report card, seat are the person's own: %s" % said,
          not verify.fresh(said, lambda prompt, words: "WEB"), said)
# --- gonk re-check 7b2aa896 of 0.3.7: the same words about a thing, not a school mark or a booked seat (0.3.8)
for said in ("How do I fade my stretch marks?", "How do I get my pen marks off a desk?", "Help with my grade 10 math homework",
             "What books suit my grade level?", "How do I adjust my seat height?", "Why is my seat belt light on?",
             "How do I install my car seat?", "How do I fix my toilet seat?", "Is my bike seat too high?"):
    check("a thing, not an account, the model's word decides: %s" % said,
          verify.fresh(said, lambda prompt, words: "WEB") and not verify.private(said), said)
for said in ("What are my grades this term?", "Is my seat confirmed?", "What is my seat number?", "Are my marks posted?",
             "Is my window seat confirmed?", "Is my aisle seat confirmed?"):
    check("still the person's own: %s" % said, verify.private(said), said)
for said in ("What is a good seat on a 737?", "How are grades calculated in Ontario?"):
    check("no 'my' on it, the model's word decides: %s" % said, verify.fresh(said, lambda prompt, words: "WEB"), said)

# --- gonk re-check 0bb123a3: every door is tied to the "my" noun, none to a word somewhere in the line
for said in ("What is the tax rate on my last paycheque?", "Did my refund get held up by the postal strike?",
             "Is my order delayed by the storm forecast?", "Was my flight refund affected by the recall?",
             "Did the outage lose my payment?", "Is my account affected by the outage?",
             "What tax rate did they charge on my invoice?", "Did the weather delay my package?",
             "Is my prescription part of the recall?", "Is my flight confirmation still open?",
             "Is my bank open to giving me a loan?", "What are my school results?", "What are my class test results?",
             "Did my team tickets arrive?", "Is my gym membership schedule charged?", "Text me the weather forecast",
             "Is my bank open and what is my balance?", "weather for my flight and is my refund in?"):
    check("a public word elsewhere in the line opens no door: %s" % said,
          not verify.fresh(said, lambda prompt, words: "WEB"), said)
for said in ("my bank's hours today", "Is my flight on strike?", "Is my car part of the recall?",
             "Is my bank closed for the holiday?", "Is there an outage at my bank?", "What are my team's results?",
             "Is my bank still open?", "When is my bank branch closing today?"):
    check("the door on the noun itself still opens: %s" % said,
          verify.fresh(said, lambda prompt, words: "WEB") and not verify.fresh(said, lambda prompt, words: "PRIVATE"), said)

# --- row 5, every 0.3.9 replay: a question about ANI's own name asked for internet permission
for said in ("can I name you something else?", "Can I call you something else?", "What should I call you?",
             "Can I rename you?", "What is your name?", "Who are you exactly?", "Is your name Alex?",
             "what's your real name", "Did you change your name?",
             # trailblazer on 1f35cc4: typed lowercase, or asking what the name means
             "is your name bob", "why is your name ani", "What does your name mean?", "what does your name stand for",
             "is your name short for something",
             # trailblazer on 55c12ed: another name in the line, but the name itself is asked or stated
             "Hey Bob, what is your name?", "My friend Dave asked what your name is", "So Phil says your name is Bob",
             # gonk on 0.3.11: a bare on/in after it is not a place or a listing
             "What is your name on Discord?", "How do you say your name in French?"):
    check("about ANI, not the world: %s" % said, not verify.candidate(said), said)
    check("never checked, whatever the model says: %s" % said, not verify.fresh(said, lambda prompt, words: "WEB"), said)
for said in ("Who won the game last night?", "What is the name of the new pope?",
             "What are you hearing about the transit strike in Toronto?", "What are you seeing for the Bitcoin price today?",
             "Who are you picking to win the Super Bowl this year?", "Did the bank call you about the rate change today?",
             # gonk on 0.3.10: "your name" alone is not a question about ANI's name
             "Is your name on the list for the Raptors game tonight?",
             "I saw your name in the Toronto Star today. Is that true?", "Did Apple copy your name for their new product?"):
    check("still a fact about the world: %s" % said, verify.candidate(said), said)

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
