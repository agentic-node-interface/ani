#!/usr/bin/env python3
"""Per-person memory folders (V1-MEMORY-IAM-PLAN-2026-12-18, section 4 tests 1-2). Fake age, no model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_memory_folders.py
"""
import contextlib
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
                  ANI_USERS=os.path.join(MEM, "users.json"))
sys.path.insert(0, GOV)
import governor  # noqa: E402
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


def snapshot(top):
    """Every file under top -> its bytes."""
    out = {}
    for d, _, fs in os.walk(top):
        for f in fs:
            p = os.path.join(d, f)
            with open(p, "rb") as h:
                out[os.path.relpath(p, top)] = h.read()
    return out


def shown(mem, arg=""):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        governor.show_memory(mem, arg)
    return buf.getvalue()


OWNER = registry.User("owner")
SAM = registry.User("sam", "Sam", tools=["time", "memory"])

# --- test 1: owner memory saved before this change opens unchanged --------------------------------------------------
# Written exactly as the old code did: facts.age and the day file straight at the volume root.
memory.encrypt_to(os.path.join(MEM, "facts.age"),
                  "2026-12-10T10:00:00Z | name | Robin\n2026-12-10T10:01:00Z | note | I like pizza\n")
memory.encrypt_to(os.path.join(MEM, "2026-12-10.log.age"),
                  "2026-12-10T10:00:00Z | YOU | my name is Robin\n2026-12-10T10:00:01Z | ANI | Hi Robin.\n")
before = snapshot(MEM)

check("1: no users.json means one user, the owner", [u.id for u in registry.users()] == ["owner"])
check("1: the owner's folder is the volume root", memory.folder(registry.users()[0]) == MEM
      and memory.folder(None) == MEM)
old = memory.Memory()                        # how the governor opened memory before this change
owner = memory.Memory(memory.folder(OWNER))
check("1: owner memory opens as known", owner.state == "known", owner.state)
check("1: same facts as before the change", owner.facts == old.facts and len(owner.facts) == 2, owner.facts)
check("1: owner's name still found", owner.name() == "Robin", owner.name())
check("1: same days as before the change", owner.day_names() == ["2026-12-10"], owner.day_names())
check("1: the old day still reads", owner.read_day("2026-12-10")[0].endswith("my name is Robin"))
check("1: opening it moved or changed nothing", snapshot(MEM) == before)
gov = governor.Governor(manifest={"version": "test"}, caps={})
check("1: the governor opens the owner at the root", gov.user.id == "owner" and gov.mem.dir == MEM
      and gov.mem.facts == owner.facts)
check("1: owner /memory shows the old facts", "Your name is Robin" in shown(gov.mem) and "pizza" in shown(gov.mem))
# ANI's own record (plan item 6) will sit at the root too; it is not the owner's memory.
memory.encrypt_to(os.path.join(MEM, "self.json.age"), '{"name": "ANI"}\n')
check("1: other root files are not owner memory", [os.path.basename(f) for f in memory.Memory().files()]
      == ["2026-12-10.log.age", "facts.age"])
os.remove(os.path.join(MEM, "self.json.age"))

# --- test 2: a second person, sam ---------------------------------------------------------------------------------
root_before = {k: v for k, v in snapshot(MEM).items()}
check("2: sam's folder is users/sam", memory.folder(SAM) == os.path.join(MEM, "users", "sam"))
sam_gov = governor.Governor(manifest={"version": "test"}, caps={}, user=SAM)
sam = sam_gov.mem
check("2: sam starts with nothing remembered", sam.state == "first" and not sam.facts, sam.state)
check("2: sam's prompt has no owner fact", "Robin" not in sam_gov.mem.for_model()
      and "pizza" not in sam_gov.mem.for_model(), sam_gov.mem.for_model())
sam.save_turn("my name is Sam. I like chess", "Hi Sam.")
after = snapshot(MEM)
new = sorted(set(after) - set(root_before))
check("2: a turn as sam writes only under users/sam/", new and all(p.startswith("users/sam/") for p in new), new)
check("2: sam's turn changed none of the owner's files", all(after[k] == v for k, v in root_before.items()))
check("2: sam's folder is private (0700)", os.stat(os.path.join(MEM, "users", "sam")).st_mode & 0o777 == 0o700)
owner2 = memory.Memory(memory.folder(OWNER))
check("2: the owner's /memory does not show sam", "Sam" not in shown(owner2) and "chess" not in shown(owner2),
      shown(owner2))
check("2: the owner's days do not include sam's", sam.day_names()[0] not in owner2.day_names()
      or owner2.read_day(sam.day_names()[0]) == [])
sam2 = memory.Memory(memory.folder(SAM))
check("2: sam's memory reopens as known", sam2.state == "known" and sam2.name() == "Sam", (sam2.state, sam2.facts))
p = sam2.for_model()
check("2: sam's prompt has sam's facts", "Sam" in p and "chess" in p, p)
check("2: sam's prompt still has no owner fact", "Robin" not in p and "pizza" not in p, p)
check("2: sam's /memory shows only sam", "Sam" in shown(sam2) and "Robin" not in shown(sam2))

# Folders stay inside the volume.
for bad in (registry.User("../etc"), registry.User("x", memory_dir="../../tmp"), registry.User("x", memory_dir="/tmp")):
    try:
        memory.folder(bad)
        ok = False
    except ValueError:
        ok = True
    check("2: no folder outside the volume (%s %s)" % (bad.id, bad.memory_dir), ok)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
