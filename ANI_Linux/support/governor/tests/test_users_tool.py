#!/usr/bin/env python3
"""ani-users host tool (V1-MEMORY-IAM-PLAN-2026-12-18 section 4 tests 10 and 13; plan item 4, task 20f04402), plus
the review rules (sandcrawler 3 and 4, threepio 3). Fake age, no model, no Podman: users_tool.py is what users.sh
runs in its one-shot container.
    python3 ANI_Linux/support/governor/tests/test_users_tool.py
"""
import contextlib
import io
import json
import os
import stat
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
import governor  # noqa: E402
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


def run(*argv, answer=None):
    """(exit code, printed text, error text) of `ani-users ARGV`; answer is what the person types at a question."""
    out, err, asked = io.StringIO(), io.StringIO(), []

    def ask(prompt):
        asked.append(prompt)
        if answer is None:
            raise EOFError
        return answer
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = users_tool.main(list(argv), USERS, ask)
    run.asked = asked
    return rc, out.getvalue(), err.getvalue()


def ids():
    return [u.id for u in registry.users(USERS)]


# list on a fresh volume: the owner record is written, as at the governor's first run
rc, out, _ = run("list")
check("list on a fresh volume shows the owner with all tools", rc == 0 and "owner" in out and "all" in out, out)
check("users.json is written 0600", stat.S_IMODE(os.stat(USERS).st_mode) == 0o600)

# 10: /user sam before and after ani-users add sam, with the chat open (users.json is read each time)
gov = governor.Governor(caps={"internet": (False, "off"), "files": (False, "off"), "computer": (False, "off")})
check("10: /user sam before adding is refused with the ani-users add hint",
      "ani-users add" in gov.switch_user("sam") and gov.user.id == "owner")
rc, out, _ = run("add", "Sam")
check("add Sam: done", rc == 0 and "Added Sam" in out, out)
rec = json.load(open(USERS))[-1]
check("add: id is the safe lowercase id, the typed name kept", rec["id"] == "sam" and rec["name"] == "Sam", rec)
check("add: default short tool list (time, memory, registry; no internet, no files)",
      rec["tools"] == ["time", "memory", "registry"], rec["tools"])
check("add: own memory folder made under users/, private",
      os.path.isdir(os.path.join(MEM, "users", "sam")) and
      stat.S_IMODE(os.stat(os.path.join(MEM, "users", "sam")).st_mode) == 0o700)
check("add: users.json stays 0600 after the rename", stat.S_IMODE(os.stat(USERS).st_mode) == 0o600)
check("add: no temporary file left", not os.path.exists(USERS + ".new"))
check("10: after adding, /user sam works in the open chat, no restart",
      "Now talking with Sam." in gov.switch_user("sam") and gov.user_id == "sam")
check("10: /user SAM finds sam", "Now talking with Sam." in gov.switch_user("SAM"))
check("sam's tools are the short list: web_search refused",
      "not allowed" in gov.tool_result("search the news", pick=lambda t: "web_search"))
gov.switch_user("owner")

# names that cannot be ids, and duplicates (sandcrawler review 3)
for bad in ("../x", "a/b", ".", "..", "", "   ", "x" * 41, "éva", "owner", "OWNER"):
    rc, _, err = run("add", bad)
    check("add %r refused" % bad, rc != 0 and ids() == ["owner", "sam"], (rc, err))
for dup in ("sam", "SAM", "Sam"):
    rc, _, err = run("add", dup)
    check("add %s again refused as a duplicate" % dup, rc != 0 and "already" in err, err)
check("no folder made outside the volume", not os.path.exists(os.path.join(T, "x")))

# tools: only known ones, only ones the machine grant allows (threepio review 3)
rc, _, err = run("add", "Kim", "--tools", "time,rocket")
check("add with an unknown tool refused", rc != 0 and "unknown tool rocket" in err and "kim" not in ids(), err)
rc, _, err = run("add", "Kim", "--tools", "time,web_search")
check("add web_search while internet is off refused, points at ani-permissions",
      rc != 0 and "ani-permissions allow internet" in err and "kim" not in ids(), err)
os.environ["ANI_PERMISSIONS"] = "internet=on"
rc, _, _ = run("add", "Kim", "--tools", "time,web_search")
check("add web_search with internet on works", rc == 0 and registry.user("kim", USERS).tools == ["time", "web_search"])
os.environ["ANI_PERMISSIONS"] = "internet=off"
rc, _, _ = run("add", "Mary Ann", "--tools", "")
check("a name with a space becomes mary-ann; empty --tools = no tools",
      rc == 0 and registry.user("mary-ann", USERS).tools == [] and registry.user("mary-ann", USERS).name == "Mary Ann")
rc, out, _ = run("list")
check("list shows everyone with their tools", all(x in out for x in ("owner", "sam", "kim", "mary-ann", "web_search")),
      out)

# 13: remove asks keep or delete; keep leaves users/sam/ intact
os.makedirs(os.path.join(MEM, "users", "sam"), exist_ok=True)
with open(os.path.join(MEM, "users", "sam", "facts.age"), "w") as f:
    f.write("x")
rc, out, _ = run("remove", "sam", answer="keep")
check("13: remove asks keep or delete", run.asked and "keep or delete" in run.asked[0], run.asked)
check("13: keep: sam is gone from users.json", rc == 0 and "sam" not in ids(), ids())
check("13: keep: users/sam/ is intact", os.path.isfile(os.path.join(MEM, "users", "sam", "facts.age")))
check("13: keep: says the memory is kept", "kept" in out, out)
check("after remove, /user sam is refused again", "ani-users add" in gov.switch_user("sam"))
rc, out, _ = run("remove", "kim", answer="")
check("remove: anything but 'delete' keeps the memory", rc == 0 and os.path.isdir(os.path.join(MEM, "users", "kim")))
rc, out, _ = run("remove", "Mary Ann", answer="DELETE")
check("remove: typed delete removes the folder", rc == 0 and not os.path.exists(os.path.join(MEM, "users", "mary-ann")),
      out)
rc, _, _ = run("add", "Lee")
rc, _, _ = run("remove", "lee")                  # no one at the keyboard (end of input): keep
check("remove with no answer keeps the memory", rc == 0 and os.path.isdir(os.path.join(MEM, "users", "lee")))
rc, _, _ = run("add", "Lee")
rc, _, _ = run("remove", "lee", "--delete")
check("remove --delete needs no question", rc == 0 and not run.asked and not os.path.exists(os.path.join(MEM, "users", "lee")))
rc, _, err = run("remove", "owner", answer="delete")
check("the owner cannot be removed", rc != 0 and ids()[0] == "owner" and os.path.isdir(MEM), err)
rc, _, err = run("remove", "nobody")
check("removing someone not here is refused", rc != 0 and "no one called" in err, err)
check("the owner's memory root was never touched", os.path.isdir(MEM) and os.path.isfile(USERS))

# waiting lines (task e2fa821d): what a removed person asked over the API and the start-up pass never moved
import memory  # noqa: E402
P = memory.Pending()


def person(name):
    return next(u for u in registry.users(USERS) if u.id == name)


run("add", "Ray")
ray = person("ray")
P.add_turn(ray.id, ray.created, "remember that my bike is blue", "Noted, your bike is blue.")
other = P.add("someone else said this")
rc, out, _ = run("remove", "ray", "--keep")
check("remove --keep moves their waiting lines into the kept memory", rc == 0 and not P.for_person(ray.id, ray.created)
      and "Moved 2 lines" in out, out)
kept = memory.Memory(memory.folder(ray))
check("the kept memory has what they asked", any("my bike is blue" in l for d in kept.day_names()
                                                 for l in kept.read_day(d)), kept.day_names())
check("other waiting lines are not touched", other in P.lines(), P.lines())
run("add", "Ash")
ash = person("ash")
P.add_turn(ash.id, ash.created, "remember that I am allergic to nuts", "Noted.")
rc, out, _ = run("remove", "ash", "--delete")
check("remove --delete drops their waiting lines", rc == 0 and not P.for_person(ash.id, ash.created)
      and "Deleted 2 waiting lines" in out and not any("allergic" in l for l in P.lines()), out)
check("delete leaves the other waiting lines", other in P.lines(), P.lines())
rc, out, _ = run("add", "Ray")
check("someone new called Ray does not get the old Ray's lines",
      not P.for_person(person("ray").id, person("ray").created), P.lines())
P.remove([other])
run("remove", "ray", "--delete")

# usage
check("no arguments: usage, exit 2", run()[0] == 2)
check("unknown command: usage, exit 2", run("grant", "sam")[0] == 2)

# the host side: users.sh runs users_tool.py in a one-shot, network-less container on the memory volume only
sh = open(os.path.join(GOV, "users.sh")).read()
run_line = sh[sh.index("exec podman run"):]
check("users.sh: one-shot container, no network, no capabilities, only the memory volume",
      "--rm --network none --cap-drop=all" in run_line and '-v "$MEMORY:/memory"' in run_line
      and run_line.count(" -v ") == 1 and "/governor/users_tool.py" in run_line, run_line)
check("users_tool.py is in the governor image", "users_tool.py" in open(os.path.join(GOV, "Containerfile")).read())

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
