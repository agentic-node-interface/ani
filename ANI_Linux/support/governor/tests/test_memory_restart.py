#!/usr/bin/env python3
"""Memory across a restart (task 38aa2e8f, Phil's UAT 2026-12-27 rows 24-27). In session 1 Phil said "Did you know I
live in Thorold, ON ?" and the chat ran on; after /exit and a relaunch ANI said "I do not have access to your
location" and searched the weather for Florida. Cause: a place was not a fact, and the model got only the last 12
lines of the most recent day. Now: the place and the age are facts, the last 24 hours are distilled into the start
prompt (Phil, DECISIONS 2026-12-27 00:41), a local search uses the remembered place, and a name ANI was given is
used after the restart. Fake age, fake model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_memory_restart.py
"""
import contextlib
import datetime
import io
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))   # repository top
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"))
sys.path.insert(0, GOV)
import governor  # noqa: E402
import identity  # noqa: E402
import memory  # noqa: E402
import situation  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


# --- facts: place and age, from the person's own words only ---------------------------------------------------------
def kinds(text):
    return dict(memory.find_facts(text))


check("place: 'Did you know I live in Thorold, ON ?' (the UAT wording)",
      kinds("Did you know I live in Thorold, ON ?").get("place") == "Thorold, ON")
check("place: lower-case 'i live in Thorold'", kinds("i live in Thorold").get("place") == "Thorold")
check("place: with the name in one line", kinds("My name is Phil and I live in Thorold, Ontario.")
      == {"name": "Phil", "place": "Thorold, Ontario"})
check("place: 'I moved to St. Catharines'", kinds("I moved to St. Catharines last year").get("place") == "St. Catharines")
for q in ("Where do I live?", "Do I live in Thorold?", "I live in fear", "did I live in Toronto?"):
    check("place: not saved from %r" % q, "place" not in kinds(q), kinds(q))
check("age: 'I am 56 years old'", kinds("I am 56 years old").get("age") == "56")
check("age: 'my age is 56'", kinds("my age is 56").get("age") == "56")
check("age: not from 'am I 56 years old?'", "age" not in kinds("am I 56 years old?"))
check("age: not from an impossible age", "age" not in kinds("I am 400 years old"))

# --- clock: session 1 at 05:00 UTC, the restart at 05:15, a day-old chat the evening before ----------------------
NOW = [datetime.datetime(2026, 12, 27, 5, 0, tzinfo=datetime.timezone.utc)]
memory.now_utc = lambda: NOW[0]


def at(h, m=0, day=27):
    NOW[0] = datetime.datetime(2026, 12, day, h, m, tzinfo=datetime.timezone.utc)


# Two days back: older than 24 hours, must not be in the digest.
at(3, 0, day=25)
old = memory.Memory()
old.save_turn("I like gardening in the spring", "Nice.")
old.save_turn("My cousin Dave visits on Fridays", "Good to know.")

# Session 1, the evening before the restart day (UTC 26th 22:00, inside 24 h of 27th 05:15).
at(22, 0, day=26)
s1 = memory.Memory()
s1.save_turn("my name is Phil", "Thanks, Phil.")
at(4, 59)
s1.save_turn("I don't like that, can I name you something else?", "What name would you like me to use?")
s1.save_turn("How about Bob?", "Okay, Bob. I will use Bob. What can I do for you?")
s1.save_turn("Did you know I live in Thorold, ON ?", "Yes, you live in Thorold, ON.")
s1.save_turn("I am 56 years old", "Thanks.")
s1.save_turn("I need a girlfriend. Can you help?", "I cannot help you find a girlfriend.")
for i in range(20):         # the session runs on: the old 12-line window would have lost everything above
    at(5, 1 + i // 3)
    s1.save_turn("tell me about topic number %d please" % i, "Here is topic %d." % i)
check("session 1: place and age are facts on disk", s1.fact("place") == "Thorold, ON" and s1.fact("age") == "56",
      s1.facts)

# --- restart ---------------------------------------------------------------------------------------------------------
at(5, 15)
s2 = memory.Memory()
p = s2.for_model()
check("restart: the name is known", "Their name is Phil." in p, p)
check("restart: the place is known", "They live in Thorold, ON." in p, p)
check("restart: the age is known, with the day it was said", "They told you they are 56 years old (" in p, p)
check("restart: the 24 h digest has the girlfriend line from session 1",
      "I need a girlfriend. Can you help?" in p, p)
check("restart: the digest has the line from the evening before (UTC 26th)", "my name is Phil" in p, p)
check("restart: the digest has none of the chat older than 24 hours", "cousin Dave" not in p, p)
check("restart: ANI's own lines are not in the person's digest (no false 'I will use Bob')",
      "I will use Bob" not in p.split("The end of your most recent")[0], p)
check("restart: the last lines said come as they were", "The end of your most recent earlier chat" in p
      and "ANI: Here is topic 19." in p and "Person: tell me about topic number 19 please" in p, p)
check("restart: one-word or repeated lines are not in the digest", p.count("tell me about topic number 3 please") <= 1)
said, tail = s2.digest()
check("restart: digest capped", len(said) <= memory.DIGEST_LINES and
      sum(len(memory.parse(l)[2]) for l in said) <= memory.DIGEST_CHARS and len(tail) == memory.DIGEST_TAIL,
      (len(said), len(tail)))

# The start prompt is frozen for the chat (llama.cpp re-reads everything after the first changed token).
at(5, 16)
s2.save_turn("what is the weather forecast?", "Snow later.")
check("during the chat: the digest does not change with each turn", s2.for_model() == p)

# Old facts file without place/age keeps working, and a new place replaces the old one.
at(5, 20)
s2.save_turn("I moved to Toronto", "OK.")
check("a new place replaces the old one", s2.fact("place") == "Toronto" and
      sum(1 for l in s2.facts if memory.parse(l)[1] == "place") == 1, s2.facts)
check("/memory shows the place and age in plain words", "You live in Toronto" in [memory.Memory.shown(l) for l in s2.facts]
      and "You are 56 years old" in [memory.Memory.shown(l) for l in s2.facts])

# Nothing in the last 24 hours: the most recent day, as before.
at(5, 15, day=29)
later = memory.Memory()
q = later.for_model()
check("two days on: no 24 h digest, the most recent day is shown as before",
      "in the last 24 hours" not in q and "Your most recent earlier chat with them" in q and "They live in Toronto." in q, q)

# --- a local search uses the remembered place ---------------------------------------------------------------------
check("search: 'What is the weather forecast?' -> in Toronto",
      situation.local_query("What is the weather forecast?", later) == "What is the weather forecast in Toronto")
check("search: a named place is kept", situation.local_query("weather in Paris", later) == "weather in Paris")
check("search: the place already in the line is not added twice",
      situation.local_query("toronto weather", later) == "toronto weather")
check("search: not a local question, unchanged", situation.local_query("who won the game", later) == "who won the game")
check("search: no place known, unchanged", situation.local_query("weather", memory.Memory(os.path.join(T, "x")))
      == "weather")

# --- the name ANI was given is used after a restart --------------------------------------------------------------
SENT = []
governor.ask = lambda messages, **kw: (SENT.append(messages), "keep")[1]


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


def new_gov():
    g = governor.Governor(manifest={"version": "test"}, caps={n: (False, "off") for n in ("internet", "files", "computer")})
    g.gate = lambda line, **kw: (None, "en")
    g.tool_result = lambda line, pick=None: ""
    return g


out = console(new_gov(), ["I'll call you Bob"])
check("rename: 'I'll call you Bob' saved", identity.load()["name"] == "Bob", out)
SENT.clear()
out = console(new_gov(), ["what is your name?", "hello"])          # a new governor: the restart
check("rename: after a restart 'what is your name?' -> Bob", "My name is Bob." in out, out)
chat = [m for m in SENT if m and "being named" not in m[0]["content"]]
sys_text = chat[-1][0]["content"] if chat else ""
check("rename: after a restart the model is told its name is Bob", "Your name is Bob." in sys_text, sys_text[:300])
check("rename: the model is told never to accept a new name itself", "only the governor changes your name" in sys_text)
check("restart prompt carries the place too", "They live in Toronto." in sys_text, sys_text[-1500:])

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
