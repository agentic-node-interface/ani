#!/usr/bin/env python3
"""ani-memory show and export count and write a person's waiting lines: what they asked over the API that the
start-up pass has not moved into their days yet (task e2fa821d). Fake age, no model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_memory_waiting.py
"""
import contextlib
import io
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
USERS = os.path.join(MEM, "users.json")
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=USERS, ANI_PERMISSIONS="internet=off")
sys.path.insert(0, GOV)
import memory  # noqa: E402
import memory_export  # noqa: E402
import registry  # noqa: E402
import users_tool  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def quiet(fn, *a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fn(*a)
    return rc, out.getvalue()


quiet(users_tool.main, ["add", "Jo"], USERS)
jo = next(u for u in registry.users(USERS) if u.id == "jo")
P = memory.Pending()

rc, out = quiet(memory_export.show, "jo")
check("show: no memory and nothing waiting says so plainly", rc == 0 and "no memory of Jo yet" in out
      and "Waiting" not in out, out)

P.add_turn(jo.id, jo.created, "remember that my locker is 42", "Noted, locker 42.")
P.add("a stranger said this")                     # untagged: belongs to no one, never shown for Jo
rc, out = quiet(memory_export.show, "jo")
check("show: nothing in the days yet, but the waiting lines are counted", rc == 0 and "no memory of Jo yet" in out
      and "Waiting: 2 lines asked over the API" in out, out)

mem = memory.Memory(memory.folder(jo))
mem.save_turn("hello", "hi Jo")
rc, out = quiet(memory_export.show, "jo")
check("show: days listed and waiting lines counted", rc == 0 and "Days of chats:" in out
      and "Waiting: 2 lines" in out, out)

dest = os.path.join(T, "out")
os.makedirs(dest)
rc, out = quiet(memory_export.export, dest, "jo")
w = os.path.join(dest, "waiting.txt")
txt = open(w).read() if os.path.exists(w) else ""
check("export writes waiting.txt with what Jo asked and ANI's answer", rc == 0 and "locker is 42" in txt
      and "Noted, locker 42." in txt and "waiting.txt with 2 lines" in out, (out, txt))
check("export: waiting.txt never has the stranger's line", "stranger" not in txt, txt)
check("export: waiting.txt is 0600", os.path.exists(w) and os.stat(w).st_mode & 0o777 == 0o600)
check("the store was not changed by show or export", len(P.for_person(jo.id, jo.created)) == 2, P.lines())

rc, out = quiet(memory_export.show, "owner")
check("show for the owner does not count Jo's lines", "Waiting" not in out, out)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
