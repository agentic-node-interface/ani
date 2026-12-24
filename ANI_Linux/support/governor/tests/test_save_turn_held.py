#!/usr/bin/env python3
"""A turn is never dropped silently (Phil, DECISIONS 2026-12-23: "never leave a memory on the table"; task 3a525ec4).
What cannot be written now is held in the process and written, in order, when memory works. Fake age, no model.
    python3 ANI_Linux/support/governor/tests/test_save_turn_held.py
"""
import glob
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_EVENTS=os.path.join(T, "events.log"))
sys.path.insert(0, GOV)
import memory  # noqa: E402
import governor  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def put_key(text="AGE-SECRET-KEY-TEST\n"):
    with open(KEY, "w") as f:
        f.write(text)


def said(m):
    return [memory.parse(l)[2] for d in memory.Memory(m.dir).day_names() for l in memory.Memory(m.dir).read_day(d)]


def plain_on_disk(word):
    return [p for p in glob.glob(os.path.join(T, "**", "*"), recursive=True)
            if os.path.isfile(p) and p != KEY and word.encode() in open(p, "rb").read()]


# 1. No key at all: nothing is written, nothing is lost, the caller is told.
m = memory.Memory()
check("no key: starts unable to save", m.state == "first" and not m.can_save and not m.could_save_at_start)
r1 = m.save_turn("my name is Robin", "Hello Robin.")
r2 = m.save_turn("I like growing tomatoes", "Nice.")
check("no key: save_turn says not saved", r1 is False and r2 is False, (r1, r2))
check("no key: both turns held, in order", [h[0] for h in m.held] == ["my name is Robin", "I like growing tomatoes"])
check("no key: nothing on disk", glob.glob(os.path.join(MEM, "*")) == [], glob.glob(os.path.join(MEM, "*")))
check("held text is never written unencrypted", plain_on_disk("tomatoes") == [], plain_on_disk("tomatoes"))
check("facts of a held turn are known in this chat at once", m.name() == "Robin" and len(m.facts) == 2, m.facts)

# 2. The key turns up in the middle of the chat: the next turn writes everything, in order, with its own times.
put_key()
times = [h[2] for h in m.held]
r3 = m.save_turn("what is the weather", "I can't see the weather.")
check("key appears: save_turn says saved", r3 is True and m.held == [] and m.can_save, (r3, m.held))
check("all three turns on disk in order", said(m) == ["my name is Robin", "Hello Robin.", "I like growing tomatoes",
                                                      "Nice.", "what is the weather", "I can't see the weather."],
      said(m))
day = memory.Memory().day_names()[-1]
first = memory.parse(memory.Memory().read_day(day)[0])[0]
check("a held turn keeps the time it was said", first == memory.stamp(times[0]), (first, memory.stamp(times[0])))
fresh = memory.Memory()
check("facts written too: a new start knows the name and the liking",
      fresh.state == "known" and fresh.name() == "Robin" and len(fresh.facts) == 2, fresh.facts)

# 3. A write fails in the middle (the key file goes away): the turn is held, not dropped; no line is ever doubled.
os.remove(KEY)
raw = {p: open(p, "rb").read() for p in glob.glob(os.path.join(MEM, "*.age"))}
r4 = m.save_turn("remember that my sister is Ana", "Noted.")
check("failed write: held, no exception", r4 is False and len(m.held) == 1, (r4, m.held))
check("failed write: the files on disk are unchanged, no .tmp left",
      raw == {p: open(p, "rb").read() for p in glob.glob(os.path.join(MEM, "*"))})
put_key()
check("flush alone writes it", m.flush() is True and m.held == [])
got = said(m)
check("nothing doubled, nothing missing", len(got) == 8 and got[-2:] == ["remember that my sister is Ana", "Noted."],
      got)
check("the fact from the held turn is on disk", any("my sister is Ana" in l for l in memory.Memory().facts),
      memory.Memory().facts)

# 4. age itself fails although the key is there (bad key for an existing file is 'locked'; here: age missing).
real = memory.AGE
memory.AGE = os.path.join(T, "no-age")
r5 = m.save_turn("I like chess", "Good game.")
check("age missing: held", r5 is False and len(m.held) == 1)
memory.AGE = real
check("age back: written", m.save_turn("ok", "ok") is True and said(m)[-4:] == ["I like chess", "Good game.", "ok", "ok"],
      said(m)[-4:])

# 5. A locked memory is never written, its files stay byte for byte; the turns are held all the same.
put_key("AGE-SECRET-KEY-OTHER\n")
before = {p: open(p, "rb").read() for p in glob.glob(os.path.join(MEM, "*.age"))}
lk = memory.Memory()
check("wrong key: locked", lk.state == "locked" and not lk.could_save_at_start, lk.state)
r6 = lk.save_turn("my name is Sam", "Hi Sam.")
check("locked: held, not written", r6 is False and len(lk.held) == 1 and lk.flush() is False)
check("locked: files untouched", before == {p: open(p, "rb").read() for p in glob.glob(os.path.join(MEM, "*.age"))})
check("locked: no new file", sorted(before) == sorted(glob.glob(os.path.join(MEM, "*.age"))))
# start fresh (the chat window does exactly this): old files set aside, the held turn starts the new memory
lk.set_aside()
lk.state = "first"
check("start fresh: the held turn is written under the key in use", lk.flush() is True and lk.held == [])
nf = memory.Memory()
check("start fresh: new memory holds only this chat", nf.state == "known" and nf.name() == "Sam" and
      said(nf) == ["my name is Sam", "Hi Sam."], (nf.state, said(nf)))
check("start fresh: old files kept aside", len(glob.glob(os.path.join(MEM, "unopened-*", "*.age"))) == len(before))

# 6. Memory switched off (no volume when ANI started): nothing held, nothing written, no growth.
shutil.move(MEM, MEM + ".away")
off = memory.Memory()
r7 = off.save_turn("hello", "hi")
check("memory off: nothing held", r7 is False and off.held == [] and not off.on)
shutil.move(MEM + ".away", MEM)

# 7. What the chat window tells the person: once when holding starts, once when saved, never every turn.
for f in glob.glob(os.path.join(MEM, "*")):
    shutil.rmtree(f) if os.path.isdir(f) else os.remove(f)
put_key()
g = memory.Memory()
notes = [governor.save_note(g, g.save_turn("hello", "hi"))]
os.remove(KEY)
notes += [governor.save_note(g, g.save_turn("one", "1")), governor.save_note(g, g.save_turn("two", "2"))]
put_key()
notes += [governor.save_note(g, g.save_turn("three", "3")), governor.save_note(g, g.save_turn("four", "4"))]
check("working memory: silent; held: told once; saved again: told once",
      notes == ["", governor.HELD_NOTE, "", governor.SAVED_NOTE, ""], notes)
os.remove(KEY)
for f in glob.glob(os.path.join(MEM, "*")):
    os.remove(f)
n = memory.Memory()                      # the chat window already said "will not be remembered" at the start
notes = [governor.save_note(n, n.save_turn("a", "b"))]
put_key()
notes += [governor.save_note(n, n.save_turn("c", "d")), governor.save_note(n, n.save_turn("e", "f"))]
check("never set up: no second note while held; told once when it starts working",
      notes == ["", governor.SAVED_NOTE, ""], notes)
check("and that whole chat is on disk", said(n) == ["a", "b", "c", "d", "e", "f"], said(n))
check("the notes promise nothing false", "will save it as soon as" in governor.HELD_NOTE and
      "will not be remembered" in governor.HELD_NOTE)

shutil.rmtree(T, ignore_errors=True)
print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
