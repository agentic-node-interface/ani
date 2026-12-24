#!/usr/bin/env python3
"""The Mac and Windows chat program (ani_chat.py) never drops a turn silently (task 26cd16b9; the same rule as the
Linux governor, task 3a525ec4). What cannot be written now is held in the process and written, in order, when
memory works. Fake age, no model.
    python3 .github/tests/test_chat_held.py
"""
import glob
import hashlib
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
FAKE_AGE = os.path.join(HERE, "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE)
sys.path.insert(0, os.path.join(ROOT, "ANI_Mac", "support"))
import ani_chat as c  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def put_key():
    with open(KEY, "w") as f:
        f.write("AGE-SECRET-KEY-TEST\n")


def said():
    m = c.Memory()
    return [c.parse(l)[2] for d in m.day_names() for l in m.read_day(d)]


def plain_on_disk(word):
    return [p for p in glob.glob(os.path.join(T, "**", "*"), recursive=True)
            if os.path.isfile(p) and p != KEY and word.encode() in open(p, "rb").read()]


def reset():
    shutil.rmtree(MEM)
    os.makedirs(MEM)
    if os.path.exists(KEY):
        os.remove(KEY)


# 0. The three systems ship the same chat program.
sums = {hashlib.sha256(open(os.path.join(ROOT, d, "support", "ani_chat.py"), "rb").read()).hexdigest()
        for d in ("ANI_Linux", "ANI_Mac", "ANI_Windows")}
check("ani_chat.py is the same file on Linux, Mac and Windows", len(sums) == 1)

# 1. No key at all: nothing written, nothing lost, said once at the start and not again.
m = c.Memory()
check("no key: starts unable to save", m.state == "first" and not m.can_save and not m.could_save_at_start)
r1 = m.save_turn("my name is Robin", "Hello Robin.")
n1 = c.save_note(m, r1)
r2 = m.save_turn("I like growing tomatoes", "Nice.")
n2 = c.save_note(m, r2)
check("no key: save_turn says not saved", r1 is False and r2 is False, (r1, r2))
check("no key: both turns held, in order", [h[0] for h in m.held] == ["my name is Robin", "I like growing tomatoes"])
check("no key: the name is known at once", m.name() == "Robin", m.name())
check("no key: nothing readable on disk", not plain_on_disk("Robin") and not plain_on_disk("tomatoes"))
check("no key: no second note (the start already said it)", n1 == "" and n2 == "", (n1, n2))
put_key()
r3 = m.save_turn("what is the time", "Noon.")
n3 = c.save_note(m, r3)
check("key turns up: everything written", r3 is True and not m.held and not m.facts_unwritten, (r3, m.held))
check("key turns up: the person is told it is saved", n3 == c.SAVED_NOTE, n3)
check("key turns up: all six lines on disk, in order",
      said() == ["my name is Robin", "Hello Robin.", "I like growing tomatoes", "Nice.", "what is the time", "Noon."],
      said())
check("key turns up: facts on disk", c.Memory().name() == "Robin" and len(c.Memory().facts) == 2, c.Memory().facts)
check("nothing more to say next turn", c.save_note(m, m.save_turn("ok", "Ok.")) == "")

# 2. One failed write does not turn saving off for the rest of the chat.
reset()
put_key()
m = c.Memory()
check("start: can save", m.can_save and m.could_save_at_start)
check("first turn saved, no note", c.save_note(m, m.save_turn("one", "1")) == "")
os.remove(KEY)                                  # the key goes away in the middle of the chat
ra = m.save_turn("two", "2")
na = c.save_note(m, ra)
rb = m.save_turn("three", "3")
nb = c.save_note(m, rb)
check("write fails: never raises, turn held", ra is False and rb is False and len(m.held) == 2, m.held)
check("write fails: told once, not twice", na == c.HELD_NOTE and nb == "", (na, nb))
put_key()
rc = m.save_turn("four", "4")
check("memory works again: all written in order, none doubled",
      rc is True and said() == ["one", "1", "two", "2", "three", "3", "four", "4"], said())
check("memory works again: told once", c.save_note(m, rc) == c.SAVED_NOTE)

# 3. An age that fails (not a missing key) is held the same way, and the old day file is left whole.
real_encrypt = c.encrypt_to


def broken(path, text):
    raise OSError("could not encrypt")


c.encrypt_to = broken
rd = m.save_turn("five", "5")
check("encrypt fails: held, day file untouched", rd is False and len(m.held) == 1 and said()[-1] == "4", said())
c.encrypt_to = real_encrypt
check("encrypt works: flush writes it once", m.flush() is True and said()[-2:] == ["five", "5"]
      and said().count("five") == 1, said())

# 4. A locked memory is never written; start fresh carries the held turns into the new memory.
reset()
put_key()
m = c.Memory()
m.save_turn("old chat", "yes")
with open(os.path.join(MEM, "facts.age"), "w") as f:
    f.write("not something age can open")
before = {p: open(p, "rb").read() for p in glob.glob(os.path.join(MEM, "*.age"))}
m = c.Memory()
check("locked: state", m.state == "locked" and not m.could_save_at_start, m.state)
rl = m.save_turn("said while locked", "noted")
check("locked: held, files exactly as they were, no extra note",
      rl is False and len(m.held) == 1 and c.save_note(m, rl) == ""
      and before == {p: open(p, "rb").read() for p in glob.glob(os.path.join(MEM, "*.age"))})
m.set_aside()
m.state = "first"
check("start fresh: the held turn starts the new memory", m.flush() is True
      and said() == ["said while locked", "noted"], said())
check("start fresh: the old files are kept, set aside", len(glob.glob(os.path.join(MEM, "unopened-*", "*.age"))) == 2)

# 5. Memory switched off holds nothing.
shutil.rmtree(MEM)
m = c.Memory()
check("memory off: nothing held, no note", m.save_turn("x", "y") is False and not m.held
      and c.save_note(m, False) == "")

shutil.rmtree(T, ignore_errors=True)
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
