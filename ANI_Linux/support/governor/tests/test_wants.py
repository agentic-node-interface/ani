#!/usr/bin/env python3
"""What the person said they want (task 7c7690b7, UAT 2026-12-27 row 27). "What do I desire?" after "I need a
girlfriend. Can you help?" was left to the model, which in 3 of 14 replays named the questions the person had asked
(snow, money) or searched the web for "desire". Now the governor answers it from the person's own lines, quoted, in
the chat window and on the API path. Nothing new is saved as a fact. Fake age, no model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_wants.py
"""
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
import memory  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL: %s%s" % (name, "" if got is None else " (got %r)" % (got,)))


# --- the question ---------------------------------------------------------------------------------------------------
for q in ("What do I desire?", "what do i want", "What do I wish for?", "Do you remember what I want?",
          "What is it that I desire?", "What are my desires?", "What did I say I want?"):
    check("question: %r" % q, bool(governor.WANT_Q.match(q)))
for q in ("What do I want for dinner?", "What do I need?", "What do I need for a passport?", "What do you want?",
          "I want a sandwich", "What do people desire?", "What do I desire most in a laptop?"):
    check("not the question: %r" % q, not governor.WANT_Q.match(q))

# --- the person's own statements ------------------------------------------------------------------------------------
check("statement kept as written", memory.wants_in("I need a girlfriend.  Can you help?") == ["I need a girlfriend"])
check("curly apostrophe", memory.wants_in("I’d like a new desk") == ["I'd like a new desk"])
for t in ("Do I need a visa?", "I want you to search the web", "I want to know if it will snow", "i dont want that",
          "Can you make me rich?", "Is it going to snow?", "What do I desire?", "Should I want more?"):
    check("not a want: %r" % t, memory.wants_in(t) == [], memory.wants_in(t))

# --- the answer, across a restart (UAT row 27) ----------------------------------------------------------------------
e = memory.Memory(os.path.join(T, "empty"))
check("nothing said: says so", governor.want_reply(e) == governor.WANT_UNKNOWN)
m = memory.Memory(MEM)
m.save_turn("Is it going to snow?", "(web)")
m.save_turn("I need a girlfriend.  Can you help?", "I cannot find one for you.")
m.save_turn("Is there any financial assistance in Thorold?", "(web)")
m.save_turn("Can you make me rich?", "No.")
check("same chat: quoted", governor.want_reply(m) == 'Going by what you told me, you said: "I need a girlfriend".',
      governor.want_reply(m))
m2 = memory.Memory(MEM)                                   # ANI closed and started again
m2.save_turn("Can you help me manage my money?", "Yes.")
got = governor.want_reply(m2)
check("after a restart: the girlfriend line, not the questions",
      got == 'Going by what you told me, you said: "I need a girlfriend".', got)
check("no question is named", "snow" not in got and "money" not in got and "financial" not in got, got)
m2.save_turn("I really want to learn Sanskrit", "Good.")
m2.save_turn("i need a girlfriend", "As you said.")
got = governor.want_reply(m2)
check("several: most recent first, a repeat once",
      got == 'Going by what you told me, you said: "I need a girlfriend" and "I really want to learn Sanskrit".', got)
facts_before = list(m2.facts)
governor.want_reply(m2)
check("nothing is saved as a fact", m2.facts == facts_before and not any("girlfriend" in f for f in m2.facts), m2.facts)

# --- a held turn (memory cannot be written right now) is still known ------------------------------------------------
h = memory.Memory(os.path.join(T, "held"))
h.held.append(("I want a quieter keyboard", "Noted.", memory.now_utc()))
check("held turn counted", governor.want_reply(h) == 'Going by what you told me, you said: "I want a quieter keyboard".',
      governor.want_reply(h))

# --- memory off or locked: left to the usual path -------------------------------------------------------------------
off = memory.Memory(os.path.join(T, "off"))
off.on = False
check("memory off: no wants", off.wants() == [])

# --- wired into the chat window and the API path --------------------------------------------------------------------
src = open(os.path.join(GOV, "governor.py")).read()
check("chat: governor answers before the model", "answer = want_reply(mem)" in src)
api_src = open(os.path.join(GOV, "api.py")).read()
check("api: governor answers before the model", "governor.want_reply(mem)" in api_src)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
