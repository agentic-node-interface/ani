#!/usr/bin/env python3
"""Server mode: the memory key stays with the person, never on the server's disk (Phil 2026-12-24 14:25, task
763be999). The API starts with memory locked; the owner's own paired device opens it with POST /v1/unlock; the key is
kept only in the RAM folder run_pod.sh mounts (here a temp folder stands in); turns asked while locked are held and
written once memory is open. Fake age and age-keygen, stub model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_server_key.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
SUPPORT = os.path.dirname(GOV)
ROOT = os.path.dirname(os.path.dirname(SUPPORT))
T = tempfile.mkdtemp()
MEM, RAM = os.path.join(T, "memory"), os.path.join(T, "unlock")
os.makedirs(MEM)
os.makedirs(RAM, mode=0o700)
KEY = os.path.join(RAM, "key")
GOOD = "AGE-SECRET-KEY-1" + "Q" * 58
OTHER = "AGE-SECRET-KEY-1" + "Z" * 58
MADE = "AGE-SECRET-KEY-1" + "M" * 58
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
KEYGEN = os.path.join(T, "age-keygen")
with open(KEYGEN, "w") as f:
    f.write("#!/bin/sh\necho '# created: 2026-12-24T00:00:00Z'\necho '# public key: age1test'\necho '%s'\n" % MADE)
os.chmod(KEYGEN, 0o755)
USERS = os.path.join(MEM, "users.json")
ENV = dict(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_AGE_KEYGEN=KEYGEN, ANI_KEY_MODE="person",
           ANI_LOG=os.path.join(T, "gov.log"), ANI_PAIRING_DIR=os.path.join(T, "pairing"),
           ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"), ANI_USERS=USERS,
           ANI_REGISTRY=os.path.join(T, "registry.json"), ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"),
           ANI_PERMISSIONS="internet=off")
os.environ.update(ENV)
sys.path.insert(0, GOV)
import governor  # noqa: E402
import memory  # noqa: E402
import pairing  # noqa: E402
import unlock  # noqa: E402
import api  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("ok   " + name) if ok else "FAIL %s   got: %r" % (name, got))


SAM = "2026-12-18T10:00:00Z-aaaa1111"
with open(USERS, "w") as f:
    json.dump([{"id": "owner", "name": "", "tools": ["*"]},
               {"id": "sam", "name": "Sam", "tools": ["time"], "memory_dir": "users/sam", "created": SAM}], f)

# Memory made earlier with GOOD (as a server that ran before would have), then the key taken away: a restart.
with open(KEY, "w") as f:
    f.write(GOOD + "\n")
memory.encrypt_to(os.path.join(MEM, "facts.age"), memory.entry("note", "my dentist is Dr Okafor") + "\n")
os.remove(KEY)

SENT, ANSWER = [], ["stub answer"]
governor.ask = lambda sent, **kw: SENT.append(sent) or ANSWER[0]
governor.pick_tool = lambda line: "none"
srv = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % srv.server_address[1]


def call(path, body=None, token=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, method=method or ("POST" if data else "GET"), data=data)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


OWNER = pairing.pair(pairing.new_code(), "owner phone")[0]
SAMT = pairing.pair(pairing.new_code(user_id="sam", generation=SAM), "sam phone")[0]

# --- 1. after a start: locked, answers without memory, holds the turn ----------------------------------------------
check("no token: /v1/memory and /v1/unlock answer 401", call("/v1/memory")[0] == 401
      and call("/v1/unlock", {"key": GOOD})[0] == 401)
code, got = call("/v1/memory", token=OWNER)
check("locked after a start; the key is the person's; the owner's device may open it",
      code == 200 and got == {"key": "person", "state": "locked", "can_unlock": True}, got)
check("another paired person is told it is locked but may not open it",
      call("/v1/memory", token=SAMT)[1].get("can_unlock") is False)
code, got = call("/v1/ask", {"text": "who is my dentist"}, OWNER)
check("a question while locked is answered, without memory, and says memory is locked",
      code == 200 and got.get("memory") == "locked" and got.get("remembered") is False
      and "Okafor" not in json.dumps(SENT[-1]), got)

# --- 2. who may unlock, and with what ------------------------------------------------------------------------------
code, got = call("/v1/unlock", {"key": GOOD}, SAMT)
check("another paired person cannot unlock, even with the right key (403), and memory stays locked",
      code == 403 and unlock.state() == "locked" and not os.path.exists(KEY), got)
code, got = call("/v1/unlock", {"key": "hunter2"}, OWNER)
check("something that is not a key is refused, nothing kept", code == 403 and not os.listdir(RAM), (got, os.listdir(RAM)))
code, got = call("/v1/unlock", {"key": OTHER}, OWNER)
check("a key that does not open this memory is refused and not kept (not even the trial copy)",
      code == 403 and "does not open" in got.get("error", "") and not os.listdir(RAM), (got, os.listdir(RAM)))
check("a server with memory never makes a new key over it", call("/v1/unlock", {"new": True}, OWNER)[0] == 409
      and not os.listdir(RAM))
code, got = call("/v1/unlock", {"key": "pasted with its comments:\n# public key: age1x\n" + GOOD + "\n"}, OWNER)
check("the right key opens memory; the held turn is written at once", code == 200 and got == {
    "state": "open", "held_saved": True} and api._Held.turns == [], got)
check("the key is kept only in the RAM folder, owner-only, one line",
      os.listdir(RAM) == ["key"] and os.stat(KEY).st_mode & 0o777 == 0o600 and open(KEY).read() == GOOD + "\n")
check("the turn asked while locked is in the store now, for the owner",
      [memory.parse(l)[2] for l in memory.Pending().for_person("owner")] == ["who is my dentist", "stub answer"])
del SENT[:]
code, got = call("/v1/ask", {"text": "who is my dentist"}, OWNER)
check("after unlocking, the next question is answered from memory and is remembered",
      code == 200 and got.get("memory") == "open" and got.get("remembered") is True
      and "Okafor" in SENT[-1][0]["content"], got)
check("sending the same key again is fine; a different one is refused while open",
      call("/v1/unlock", {"key": GOOD}, OWNER)[0] == 200 and call("/v1/unlock", {"key": OTHER}, OWNER)[0] == 403)
ev = open(ENV["ANI_EVENTS_FILE"]).read()
check("events record the unlock and the refusals, never the key",
      '"memory_unlocked"' in ev and '"unlock_refused"' in ev and GOOD not in ev and OTHER not in ev
      and "hunter2" not in ev, ev[-400:])

# --- 3. too many tries ----------------------------------------------------------------------------------------------
os.remove(KEY)
del unlock._tries[:]
codes = [call("/v1/unlock", {"key": OTHER}, OWNER)[0] for _ in range(unlock.TRIES_PER_MINUTE + 1)]
check("more than %d tries a minute: refused with 429, even the right key" % unlock.TRIES_PER_MINUTE,
      codes[-1] == 429 and call("/v1/unlock", {"key": GOOD}, OWNER)[0] == 429 and not os.path.exists(KEY), codes)
del unlock._tries[:]

# --- 4. a new server: no memory, no key -> the device gets a new key, once ------------------------------------------
for d, _dirs, files in os.walk(MEM):
    for f in files:
        if f.endswith(".age"):
            os.remove(os.path.join(d, f))
check("no memory and no key: state new", call("/v1/memory", token=OWNER)[1].get("state") == "new")
check("another paired person cannot have a key made", call("/v1/unlock", {"new": True}, SAMT)[0] == 403
      and not os.path.exists(KEY))
code, got = call("/v1/unlock", {"new": True}, OWNER)
check("the owner's device gets the new key once; it is kept in RAM here",
      code == 200 and got.get("key") == MADE and open(KEY).read() == MADE + "\n", got)
code, got = call("/v1/unlock", {"new": True}, OWNER)
check("asked again: no second key, and the key is not given out again", code == 409 and "key" not in got, got)
check("/v1/memory never carries the key", MADE not in json.dumps(call("/v1/memory", token=OWNER)[1]))

# --- 5. not in server mode: nothing changes ---------------------------------------------------------------------------
os.environ["ANI_KEY_MODE"] = ""
check("key on this computer (desktop): /v1/unlock is refused (409), /v1/memory says so",
      call("/v1/unlock", {"key": GOOD}, OWNER)[0] == 409
      and call("/v1/memory", token=OWNER)[1].get("key") == "computer")
code, got = call("/v1/ask", {"text": "hello"}, OWNER)
check("the desktop /v1/ask answer has no memory field", code == 200 and "memory" not in got, got)
os.environ["ANI_KEY_MODE"] = "person"

# --- 6. the launcher, server.sh, uninstall, docs ------------------------------------------------------------------------
pod = open(os.path.join(GOV, "run_pod.sh")).read()
server = open(os.path.join(SUPPORT, "server.sh")).read()
check("server.sh: ani-server runs in person key mode and writes the marker for ani-chat",
      "ANI_KEY_MODE=person" in server and "key-with-person" in server and "server_key.sh" in server)
person = pod[pod.index('if [ "$KEYMODE" = person ]; then'):pod.index("elif keyring; then")]
check("run_pod.sh, person mode: no key read from or put in the keyring or Podman's store",
      "secret create" not in person and "kr_put" not in person and "kr_get" not in person)
check("run_pod.sh, person mode: the RAM folder is in $RUN (tmpfs) and mounted for the API at the key's folder",
      'UNLOCK="$RUN/unlock"' in person and "/run/ani-unlock:z" in person and "ANI_KEY_FILE=/run/ani-unlock/key" in person
      and 'XDG_RUNTIME_DIR:-/dev/shm' in pod)
check("run_pod.sh: the key never goes in Podman's store unless the key is on this computer",
      re.search(r'if \[ "\$KEYMODE" = computer \] && \[ -z "\$KEY" \] && ! in_podman && ! memory_files; then\n'
                r'(.*\n){2}\s*podman run --rm --network none --entrypoint age-keygen .*\n\s*\| podman secret create', pod))
check("run_pod.sh: the RAM key is removed when ANI stops", 'rm -f "$RUN/unlock/key" "$RUN/unlock/key.try"' in pod)
check("uninstall removes the marker", "key-with-person" in open(os.path.join(SUPPORT, "uninstall.sh")).read())
files = subprocess.run(["sh", os.path.join(GOV, "upgrade.sh"), "files"], capture_output=True, text=True).stdout.split()
check("unlock.py is in the image and server_key.sh is installed", "unlock.py" in files and "server_key.sh" in files)
doc = open(os.path.join(SUPPORT, "SERVER.md")).read()
check("SERVER.md says the key is with the person, not kept by Podman on the server",
      "kept by Podman on the server" not in doc and "ani-server key move" in doc and "/v1/unlock" not in doc.split("## Your key")[0])
apidoc = open(os.path.join(GOV, "API.md")).read()
check("API.md documents /v1/memory and /v1/unlock", "/v1/memory" in apidoc and "/v1/unlock" in apidoc)

srv.shutdown()
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
