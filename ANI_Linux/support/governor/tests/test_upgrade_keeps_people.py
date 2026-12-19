#!/usr/bin/env python3
"""An upgrade keeps every person and never widens anyone's tools (V1-MEMORY-IAM-PLAN-2026-12-18, threepio review
item 10). upgrade.sh never touches the memory volume or its key (test_install_checks.sh, memory_kept); this checks the
other half: the NEW version's code, started on the memory an older version left, reads users.json, self.json.age and
each person's folder exactly as they are, writes none of them again, still recalls a fact, and reads every users.json
record no wider than it was written. Fake age, no model.
    python3 ANI_Linux/support/governor/tests/test_upgrade_keeps_people.py
"""
import hashlib
import json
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
USERS = os.path.join(MEM, "users.json")
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=USERS)
sys.path.insert(0, GOV)
import governor  # noqa: E402
import identity  # noqa: E402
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


def tree():
    """Every file under the memory volume and a digest of its bytes."""
    out = {}
    for d, _, files in os.walk(MEM):
        for n in files:
            p = os.path.join(d, n)
            if n in ("governor.log", "events.jsonl"):   # the governor's own log and event records
                continue
            with open(p, "rb") as f:
                out[os.path.relpath(p, MEM)] = hashlib.sha256(f.read()).hexdigest()
    return out


ON = {"internet": (True, "test"), "files": (True, "test"), "computer": (True, "test")}

# What an older version left: the owner, sam with a narrow list, ANI's own record, and a fact in sam's folder.
with open(USERS, "w", encoding="utf-8") as f:
    json.dump([{"id": "owner", "type": "human", "name": "Robin", "tools": ["*"], "memory_dir": ""},
               {"id": "sam", "type": "human", "name": "Sam", "tools": ["time", "memory"], "memory_dir": "users/sam"}],
              f, indent=1)
check("old version: ANI's own record written", identity.first_run() is True)
sam_mem = memory.Memory(memory.folder(registry.user("sam")))
sam_mem.save_turn("my name is Sam", "Hi Sam.")
check("old version: sam's fact saved in sam's folder",
      os.path.exists(os.path.join(MEM, "users", "sam", "facts.age")), sorted(tree()))
before = tree()

# The new version starts on the same memory: governor (owner), then sam at the console, then the identity step.
g = governor.Governor(caps=ON)
check("new version: owner is still the first person", g.user.id == "owner" and g.user.name == "Robin", g.user)
check("new version: /user sam opens sam's folder", g.switch_user("sam") == "Now talking with Sam.")
check("new version: sam's fact still recalled", "Your name is Sam" in "\n".join(map(memory.fact_text, g.mem.facts)),
      g.mem.facts)
check("new version: ANI's own record is not made again", identity.first_run() is False)
check("new version: ANI's own record still reads", identity.load().get("name") == "ANI", identity.load())
check("new version: users.json not written again", registry.ensure_users() is False)
check("new version: users.json, self.json.age and every folder byte for byte as they were", tree() == before,
      sorted(set(tree().items()) ^ set(before.items())))
check("new version: sam's tools are what was written, no wider", registry.user("sam").tools == ["time", "memory"],
      registry.user("sam").tools)
ok, _ = registry.allowed("web_search", ON, registry.user("sam"), registry.State.TESTED)
check("new version: sam still cannot search the web, even with internet on", not ok)

# Records from another version or a hand edit: never wider than written.
with open(USERS, "w", encoding="utf-8") as f:
    json.dump([{"id": "owner", "name": "Robin"},                                       # older: no tools key
               {"id": "old", "name": "Old"},                                           # older guest: no tools key
               {"id": "str", "name": "Str", "tools": "web_search,time"},               # a string, not a list
               {"id": "junk", "name": "Junk", "tools": ["time", 7, None, {"*": 1}]},   # entries that are not names
               {"id": "new", "name": "New", "tools": ["time"], "pin": "1234"}], f)    # newer: unknown key
check("record with no tools: the owner keeps every tool", registry.user("owner").tools == ["*"],
      registry.user("owner").tools)
check("record with no tools: anyone else gets none, never '*'", registry.user("old").tools == [],
      registry.user("old").tools)
for tool in ("time", "web_search", "memory"):
    ok, _ = registry.allowed(tool, ON, registry.user("old"), registry.State.TESTED)
    check("guest with no tools list refused %s" % tool, not ok)
check("tools as a string: read as none", registry.user("str").tools == [], registry.user("str").tools)
ok, _ = registry.allowed("time", ON, registry.user("str"), registry.State.TESTED)
check("tools as a string: 'time' is not matched inside 'web_search,time'", not ok)
check("entries that are not names are dropped", registry.user("junk").tools == ["time"], registry.user("junk").tools)
check("newer record with an unknown key still reads, tools as written",
      registry.user("new") is not None and registry.user("new").tools == ["time"])

# The owner is narrowed the same way (task 55fe880e follow-up): a tools value that is there but not a list reads as
# none, not "*"; and one record that cannot be read is skipped alone, never dropping the file to the default owner.
with open(USERS, "w", encoding="utf-8") as f:
    json.dump([{"id": "owner", "name": "Robin", "tools": "time"}], f)
check("owner tools as a string: read as none, never '*'", registry.user("owner").tools == [],
      registry.user("owner").tools)
ok, _ = registry.allowed("web_search", ON, registry.user("owner"), registry.State.TESTED)
check("owner tools as a string: web search refused", not ok)
with open(USERS, "w", encoding="utf-8") as f:
    json.dump([{"id": "owner", "name": "Robin", "tools": ["time"]}, {"id": "sam", "tools": ["memory"]},
               "junk", {"name": "no id"}, {"id": 7}, {"id": "bad", "memory_dir": 5}], f)
check("a bad record does not widen the owner", registry.user("owner").tools == ["time"], registry.user("owner").tools)
check("a bad record does not drop the good ones", [u.id for u in registry.users()] == ["owner", "sam"],
      [u.id for u in registry.users()])
check("a record whose memory_dir is not a string is skipped", registry.user("bad") is None)
with open(USERS, "w", encoding="utf-8") as f:
    json.dump({"id": "owner"}, f)
check("users.json that is not a list: the default owner", [u.id for u in registry.users()] == ["owner"],
      registry.users())

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
