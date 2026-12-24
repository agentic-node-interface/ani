#!/usr/bin/env python3
"""Wake-up rule, capture first and attribute after (DECISIONS 2026-12-23 18:57, task f836944a). Fake age, no model.
    python3 ANI_Linux/support/governor/tests/test_unresolved.py
"""
import datetime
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
                  ANI_USERS=os.path.join(MEM, "users.json"))
sys.path.insert(0, GOV)
import memory  # noqa: E402
import registry  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def at(day, hms):
    return datetime.datetime.strptime("%s %s" % (day, hms), "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=datetime.timezone.utc)


P = memory.Pending()

# 1. Heard before anyone knows who spoke: saved at once, tagged, encrypted, in no person's folder.
l1 = P.add("my name is Robin and I like pizza", t=at("2026-12-23", "10:00:05"))
l2 = P.add("noted", who="ANI", t=at("2026-12-23", "10:00:06"))
l3 = P.add("remember: the cat is called Miso", t=at("2026-12-22", "09:00:00"))
check("saved at once, tagged speaker unresolved", memory.parse(l1)[1] == "speaker unresolved", l1)
check("ANI's own line keeps ANI", memory.parse(l2)[1] == "ANI", l2)
check("unresolved store lists all, oldest day first", P.lines() == [l3, l1, l2], P.lines())
f = os.path.join(MEM, "unresolved", "2026-12-23.log.age")
check("file in /memory/unresolved/, mode 0600", os.path.exists(f) and os.stat(f).st_mode & 0o777 == 0o600)
with open(f, "rb") as h:
    raw = h.read()
check("written through age like a person's day file (fake age marks it)", raw.startswith(b"FAKE-AGE"), raw[:60])

# 2. Nobody's memory sees unresolved lines before attach.
owner = memory.Memory(memory.folder(None))
check("owner memory does not read the unresolved store", owner.files() == [] and owner.state == "first",
      owner.files())
check("chat_text names the tag", "Someone (speaker unresolved)" in memory.chat_text(l1), memory.chat_text(l1))

# 3. Speaker resolved: attach moves lines into that person's day files, in time order, and learns facts.
sam = registry.User("sam")
mem = memory.Memory(memory.folder(sam))
mem.save_turn("hello again", "hi Sam")          # an existing line later the same day stays in order
existing = mem.read_day(datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"))
n = mem.attach([l1, l2, l3, l1, "2026-12-23T00:00:00Z | speaker unresolved | never stored"])
check("attach counts each stored line once, skips unknown lines", n == 3, n)
day23 = mem.read_day("2026-12-23")
check("moved as YOU / ANI with the time it was heard",
      "2026-12-23T10:00:05Z | YOU | my name is Robin and I like pizza" in day23
      and "2026-12-23T10:00:06Z | ANI | noted" in day23, day23)
check("time order kept within the day", [memory.parse(x)[0] for x in day23] == sorted(memory.parse(x)[0] for x in day23))
check("an earlier day goes to its own day file", any("Miso" in x for x in mem.read_day("2026-12-22")))
check("facts learned from attached lines (name, like, remember)",
      mem.name() == "Robin" and any("pizza" in x for x in mem.facts) and any("Miso" in x for x in mem.facts),
      mem.facts)
check("store emptied of attached lines, files removed", P.lines() == [] and not os.path.exists(f), P.lines())
reopened = memory.Memory(memory.folder(sam))
check("on disk after reopen", any("Robin" in x for x in reopened.read_day("2026-12-23")) and reopened.name() == "Robin")
check("owner untouched by sam's attach", memory.Memory(memory.folder(None)).files() == [])

# 4. Attach only what is named: other unresolved lines stay waiting (a second voice in the room).
a = P.add("I'm the neighbour, just dropping a key off", t=at("2026-12-23", "11:00:00"))
b = P.add("thanks", t=at("2026-12-23", "11:00:02"))
check("attach takes only the named lines", mem.attach([b]) == 1 and P.lines() == [a], P.lines())

# 5. Never dropped: when the person's memory cannot be written, the lines stay in the store.
locked = memory.Memory(memory.folder(registry.User("lee")))
locked.can_save = False
try:
    locked.attach([a])
    raised = False
except OSError:
    raised = True
check("attach to an unwritable memory raises and moves nothing", raised and P.lines() == [a], P.lines())


def boom(*_a, **_k):
    raise OSError("disk full")


real = memory.encrypt_to
memory.encrypt_to = boom
try:
    memory.Memory(memory.folder(registry.User("kim"))).attach([a])
except OSError:
    pass
memory.encrypt_to = real
check("a failed person write leaves the line in the store", P.lines() == [a], P.lines())

# 6. Capture with no key says so (OSError), never a silent drop.
os.rename(KEY, KEY + ".gone")
try:
    P.add("heard with no key")
    raised = False
except OSError:
    raised = True
os.rename(KEY + ".gone", KEY)
check("add with no key raises, not silent", raised)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
