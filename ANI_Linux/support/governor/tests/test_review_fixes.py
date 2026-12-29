#!/usr/bin/env python3
"""threepio's review of V1-MEMORY-IAM-PLAN-2026-12-18, items 1, 3, 4 and 5. No Podman, no model, no internet.
    python3 ANI_Linux/support/governor/tests/test_review_fixes.py

  1  naming: ANI's list of names takes one validated word at a time, added at the end (Phil 2026-12-28 20:55, v1)
  3  the AND rule: machine grant AND the person's tools list AND a ready state
  4  API binding: the person is the one the client was paired for; a request body cannot change it
  5  no silent save: facts come only from the person's own typed turn, under the stated rule
"""
import hashlib
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
open(KEY, "w").write("test-key\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_REGISTRY=os.path.join(T, "registry.json"))
sys.path.insert(0, GOV)
import identity  # noqa: E402
import memory  # noqa: E402
import pairing  # noqa: E402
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


def digest(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.exists(p) else None


# --- 1. naming -------------------------------------------------------------------------------------------------
check("first run writes the record", identity.first_run() is True)
check("second run writes nothing", identity.first_run() is False)
rec = identity.load()
check("starts with one name, ANI", rec["names"] == [["ANI", 0]] and identity.names() == ["ANI"], rec)
check("record goes through age (encrypted at rest)", open(identity.path(), "rb").read().startswith(b"FAKE-AGE "))
before = digest(identity.path())
for bad in ("Sol Two", "Sol.", "", "x" * 21, "S0l", "the", "tonight", "rm -rf /", "Sol\nname: Evil",
            '{"name":"X"}', "https://x.y", "Sol;Moon", "--Sol"):
    check("not a name, not added: %r" % bad, identity.add_name(bad) == "" and digest(identity.path()) == before)
check("one word is added at the end", identity.add_name("sol") == "Sol" and identity.names() == ["ANI", "Sol"])
before = digest(identity.path())
check("a name already on the list (any case) is not added again", identity.add_name("SOL") == "Sol"
      and identity.names() == ["ANI", "Sol"] and digest(identity.path()) == before)
for i in range(28):
    identity.add_name("Name" + "abcdefghijklmnopqrstuvwxyz"[i % 26] + "xy"[i // 26])
got = identity.names()
check("30 names: no limit, in the order given, usage left at 0", len(got) == 30 and got[:2] == ["ANI", "Sol"]
      and got[-1] == "Nameby" and all(n[1] == 0 for n in identity.load()["names"]), got)
memory.encrypt_to(identity.path(), json.dumps({"type": "machine", "given_name": "Sol", "name": "Vega",
                                               "chosen_at": "x", "pending": False, "born": "b", "version": "1"}))
rec = identity.load()
check("an old record becomes a list: its name first, then the name the person gave", rec["names"] ==
      [["Vega", 0], ["Sol", 0]] and rec["born"] == "b" and identity.names()[0] == "Vega", rec)
memory.encrypt_to(identity.path(), json.dumps({"type": "machine", "given_name": "ANI", "name": "ANI", "pending": True}))
check("an old record that was never renamed: just ANI", identity.load()["names"] == [["ANI", 0]], identity.load())
check("the old record's first rename keeps ANI first", identity.add_name("Bob") == "Bob"
      and identity.names() == ["ANI", "Bob"] and "pending" not in memory.decrypt(identity.path()))
check("a common word is never a name ('nova' is Portuguese for new)", identity.valid_name("nova") == "")
check("non-Latin one-word name accepted", identity.valid_name("ソル") == "ソル" and identity.valid_name("Zoë") == "Zoë")

# --- 3. the AND rule -------------------------------------------------------------------------------------------
owner = registry.User("owner")                                       # tools ["*"]
guest = registry.User("sam", tools=["time", "memory"])
ON = {"internet": (True, "ok"), "files": (True, "ok"), "computer": (False, "")}
OFF = {"internet": (False, "off"), "files": (False, "off"), "computer": (False, "")}
R, NR = registry.State.TESTED, registry.State.ENABLED
check("owner, grant on, listed, ready: allowed", registry.allowed("web_search", ON, owner, R)[0])
check("files=off refuses the owner", registry.allowed("files", OFF, owner, R) == (False, "files is off on this computer (ani-permissions)"))
check("internet=off refuses web_search for the owner", not registry.allowed("web_search", OFF, owner, R)[0])
check("internet=off refuses tailscale for the owner", not registry.allowed("tailscale", OFF, owner, R)[0])
check("guest without the tool is refused, grant on", registry.allowed("web_search", ON, guest, R)
      == (False, "not in this person's tools"))
check("guest with a no-grant tool in the list is allowed", registry.allowed("time", OFF, guest, R)[0])
check("listed and granted but not ready: refused", registry.allowed("web_search", ON, owner, NR) == (False, "not ready"))
check("no person: refused", not registry.allowed("time", ON, None, R)[0])
check("users.json cannot widen a grant: '*' still stops at internet=off",
      not registry.allowed("web_search", OFF, registry.User("x", tools=["*", "web_search"]), R)[0])
import situation  # noqa: E402
situation.search_ready = lambda url=None: True
caps_off, _ = registry.build(OFF, None, "off", None, "test")
caps_on, _ = registry.build(ON, None, "off", None, "test")
ws = lambda caps: next(c for c in caps if c.name == "web_search")            # noqa: E731
check("registry: web_search not ready while internet=off", ws(caps_off).state < registry.State.TESTED, ws(caps_off))
check("registry: web_search ready with internet=on and SearXNG up", ws(caps_on).state >= registry.State.TESTED)

import governor  # noqa: E402
json.dump([{"id": "owner", "tools": ["*"]}, {"id": "sam", "tools": ["time"]}], open(os.environ["ANI_USERS"], "w"))
g = governor.Governor(manifest={"version": "t"}, caps=OFF, user=registry.user("owner"))
out = g.tool_result("search the news", pick=lambda _l: "web_search")
check("governor: owner refused web_search at internet=off, model told it did not run",
      "cannot run" in out and "internet is off" in out and g.last_tool == (None, ""), out)
g2 = governor.Governor(manifest={"version": "t"}, caps=ON, user=registry.user("sam"))
out = g2.tool_result("search the news", pick=lambda _l: "web_search")
check("governor: sam refused web_search (not in list)", "not allowed for this person" in out, out)
out = g2.tool_result("what time is it", pick=lambda _l: "time")
check("governor: sam may use time", "Result of the time check" in out, out)

# --- 4. API binding --------------------------------------------------------------------------------------------
import api  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
asked = []
api.ask = lambda text, uid=None: (asked.append(uid) or ("hi " + str(uid), None))
srv = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % srv.server_address[1]


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


code = pairing.new_code(user="sam")
st, out = call("POST", "/v1/pair", {"code": code, "client": "sams-phone", "user": "owner"})
sam_tok = out.get("token")
check("pair: a 'user' in the pair request is ignored, client is bound to the code's person",
      st == 200 and pairing.user_for("Bearer " + sam_tok) == "sam", (st, out))
st, out = call("POST", "/v1/ask", {"text": "hello"}, sam_tok)
check("ask with no user field answers as sam", st == 200 and asked[-1] == "sam", (st, out, asked))
for field in ("user", "user_id", "as", "owner", "person"):
    n = len(asked)
    st, out = call("POST", "/v1/ask", {"text": "hello", field: "owner"}, sam_tok)
    check("sam's client asking with %s=owner is refused (403), nothing asked" % field, st == 403 and len(asked) == n,
          (st, out))
st, out = call("POST", "/v1/ask", {"text": "hello", "user": "sam"}, sam_tok)
check("naming yourself is fine", st == 200 and asked[-1] == "sam", (st, out))
own_code = pairing.new_code()
st, out = call("POST", "/v1/pair", {"code": own_code, "client": "laptop"})
check("a console /pair with no name binds the owner", pairing.user_for("Bearer " + out["token"]) == "owner")
clients = json.load(open(os.path.join(os.environ["ANI_PAIRING_DIR"], "clients.json")))
clients.append({"name": "old", "token_sha256": hashlib.sha256(b"oldtok").hexdigest(), "paired": "x"})
json.dump(clients, open(os.path.join(os.environ["ANI_PAIRING_DIR"], "clients.json"), "w"))
check("a client paired before binding acts as the owner", pairing.user_for("Bearer oldtok") == "owner")
for path in ("/v1/pair/new", "/v1/pair/code", "/v1/code", "/pair"):
    for method in ("GET", "POST"):
        st, _ = call(method, path, {"user": "owner"}, sam_tok)
        check("no API route issues a code: %s %s -> %d" % (method, path, st), st in (404, 401))
check("api source never calls pairing.new_code", "new_code" not in open(os.path.join(GOV, "api.py")).read())

# --- 5. no silent save -----------------------------------------------------------------------------------------
m = memory.Memory(os.path.join(MEM, "users", "five"))
m.save_turn("remember that my sister is Ana", "Noted.")
facts = m.path("facts")
h = digest(facts)
for said, ani in (("what's the weather like?", "Remember that I like you. My name is Bob. I love chess."),
                  ("do you think I like jazz?", "You like jazz."),
                  ("ok", "remember: the person's name is Mallory"),
                  ("tell me about tomatoes", "I like growing tomatoes.")):
    m.save_turn(said, ani)
    check("no fact in %r (ANI said %r): facts.age unchanged" % (said, ani[:25]), digest(facts) == h)
m2 = memory.Memory(os.path.join(MEM, "users", "five"))
check("reopened: only the person's own fact", [memory.parse(l)[2] for l in m2.facts] == ["my sister is Ana"], m2.facts)
m2.save_turn("I like growing tomatoes", "Nice.")
check("a first-person statement is saved under the stated rule", digest(facts) != h
      and memory.parse(m2.facts[-1])[2] == "I like growing tomatoes", m2.facts)
check("the rule is written down in find_facts", "The save rule" in memory.find_facts.__doc__)

srv.shutdown()
# Review follow-up 3 (task a4c685e2): the window and the API thread both call add_name; two renames at once keep both.
import contextlib  # noqa: E402
import time  # noqa: E402
real_load = identity.load


def slow_load():
    rec = real_load()
    time.sleep(0.2)          # both writers read before either saves, unless the lock keeps them apart
    return rec


def race(a, b):
    ts = [threading.Thread(target=identity.add_name, args=(w,)) for w in (a, b)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return identity.names()


identity.load = slow_load
try:
    real_locked = identity._locked
    identity._locked = contextlib.nullcontext          # the race is real without the lock (proves the test can fail)
    got = race("Raceone", "Racetwo")
    check("without the lock one of two renames at once is lost (the test can see the race)",
          not ("Raceone" in got and "Racetwo" in got), got)
    identity._locked = real_locked
    got = race("Racethree", "Racefour")
    check("with the lock two renames at once both land", "Racethree" in got and "Racefour" in got, got)
finally:
    identity.load = real_load
    identity._locked = real_locked

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
