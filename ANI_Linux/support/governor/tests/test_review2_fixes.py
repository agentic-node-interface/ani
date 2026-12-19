#!/usr/bin/env python3
"""Fixes for the second Fable review of governor-v1 (checked by gonk, fleet task 1c6531b8). No Podman, no model, no
internet: a local web server stands in for "the internet" and the model is a stub.
    python3 ANI_Linux/support/governor/tests/test_review2_fixes.py

  N1  the API obeys ani-permissions: internet off refuses web_search over /v1/ask          (task 0eae7868)
  5   users.json and ANI_PERMISSIONS fail closed                                           (task 71a9a81e)
"""
import http.server
import io
import json
import os
import re
import stat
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
USERS = os.path.join(MEM, "users.json")
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_USERS=USERS, ANI_REGISTRY=os.path.join(T, "registry.json"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"))
os.environ.pop("ANI_PERMISSIONS", None)
sys.path.insert(0, GOV)
import capabilities  # noqa: E402
import governor  # noqa: E402
import pairing  # noqa: E402
import registry  # noqa: E402
import situation  # noqa: E402
import api  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def write_users(people):
    with open(USERS, "w") as f:
        json.dump(people, f)


class Quiet(http.server.BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(401)
        self.end_headers()

    def log_message(self, *a):
        pass


net = http.server.HTTPServer(("127.0.0.1", 0), Quiet)
threading.Thread(target=net.serve_forever, daemon=True).start()
capabilities.NET_URL = "http://127.0.0.1:%d/v2/" % net.server_port      # "the internet works"

srv = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % srv.server_address[1]


def call(method, path, body=None, token=None, raw=False):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def fresh_api():
    with api._Gov.lock:
        api._Gov.govs.clear()


# Stubs: the model answers "stub", the tool pick is always web_search, and the search itself is counted, never run.
SENT, RAN = [], []
governor.ask = lambda sent, **kw: SENT.append(sent) or "stub answer"
governor.pick_tool = lambda line: "web_search"
situation.run_tool = lambda name, caps, mem, line: RAN.append(name) or "1. Example result https://example.org/a"
QUESTION = "what is the tallest mountain in Peru"

# --- N1. the API obeys ani-permissions (task 0eae7868) -----------------------------------------------------------
write_users([{"id": "owner", "tools": ["*"]}, {"id": "sam", "name": "Sam", "tools": ["time", "memory"]}])
OWNER_TOK = pairing.pair(pairing.new_code(), "owner phone")[0]
SAM_TOK = pairing.pair(pairing.new_code(user_id="sam"), "sam phone")[0]

os.environ["ANI_PERMISSIONS"] = "internet=on"
fresh_api()
code, got = call("POST", "/v1/ask", {"text": QUESTION}, OWNER_TOK)
check("control: internet on, /v1/ask runs web_search", code == 200 and RAN == ["web_search"], (code, got, RAN))

os.environ["ANI_PERMISSIONS"] = "internet=off"
fresh_api()
del RAN[:], SENT[:]
code, got = call("POST", "/v1/ask", {"text": QUESTION}, OWNER_TOK)
check("internet off in the settings: /v1/ask does not run web_search", code == 200 and RAN == [], (code, got, RAN))
check("...and the model is told the check cannot run",
      not SENT or "cannot run" in SENT[-1][0]["content"], SENT[-1][0]["content"][-200:] if SENT else None)

sh = open(os.path.join(GOV, "run_pod.sh")).read()
api_line = next(l for l in sh.splitlines() if '--name "$POD-api"' in l)
check("run_pod.sh gives the API the person's settings ($PERMS), not the bare test override",
      '-e "ANI_PERMISSIONS=$PERMS"' in api_line and "ANI_PERMISSIONS:-}" not in api_line, api_line)
check("run_pod.sh reads the settings before the API starts",
      re.search(r"^\s*permissions;", sh, re.M).start() < sh.index('--name "$POD-api"'))

# --- 5b. ANI_PERMISSIONS fails closed (task 71a9a81e) ------------------------------------------------------------
def perms(text):
    os.environ["ANI_PERMISSIONS"] = text
    return capabilities.settings()


check("internet=on / off read as written", perms("internet=on files=off") == {"internet": "on", "files": "off"})
for bad in ("internet=OFF", "internet=Off", "internet=", "internet", "internet=no", "internet=0", "internet=on;"):
    check("%r reads as off, not the manifest default" % bad, perms(bad).get("internet") == "off", perms(bad))
    check("%r: internet is not live" % bad, capabilities.live()["internet"] == (False, "turned off"),
          capabilities.live()["internet"])
check("one bad value among two keeps it off", perms("internet=on internet=ON").get("internet") == "off")
check("unknown names still ignored", perms("warp=on internet=on") == {"internet": "on"})
check("nothing set: the manifest default still applies", perms("") == {} and capabilities.live()["internet"][0] is True)

# --- 5a. users.json fails closed (task 71a9a81e) -----------------------------------------------------------------
quiet, real_err = io.StringIO(), sys.stderr


def people(content=None):
    """registry.users() with users.json holding `content` (None = no file)."""
    if content is None:
        if os.path.exists(USERS):
            os.remove(USERS)
    else:
        with open(USERS, "w") as f:
            f.write(content)
    sys.stderr = quiet
    try:
        return registry.users()
    finally:
        sys.stderr = real_err


u = people(None)
check("no users.json yet (first run): the owner with every tool, as before",
      [(x.id, x.tools) for x in u] == [("owner", ["*"])], u)
for label, content in (("not JSON", "{not json"), ("empty file", ""), ("empty list", "[]"), ("an object, not a list", "{}"),
                       ("a string", '"owner"'), ("every record bad", '[{"id": 7}, "x"]')):
    u = people(content)
    check("users.json %s: the owner with NO tools" % label, [(x.id, x.tools) for x in u] == [("owner", [])], u)
    check("users.json %s: web_search refused for the owner" % label,
          registry.allowed("web_search", {"internet": (True, "")}, u[0], registry.State.TESTED)[0] is False)
os.chmod(USERS, 0)
if os.access(USERS, os.R_OK):                 # root reads anything; the check has no meaning then
    print("skip users.json unreadable (running as root)")
else:
    sys.stderr = quiet
    u = registry.users()
    sys.stderr = real_err
    check("users.json there but unreadable: the owner with NO tools", [(x.id, x.tools) for x in u] == [("owner", [])], u)
os.chmod(USERS, 0o600)
u = people('[{"id": "owner", "tools": ["time"]}, {"id": 7}]')
check("one bad record is still skipped on its own", [(x.id, x.tools) for x in u] == [("owner", ["time"])], u)
check("the reason is said on stderr", "cannot be used" in quiet.getvalue(), quiet.getvalue()[:200])

# --- 12. /nodes: names from other devices on the network; registry.json private (task 4513f46d) -------------------
import discovery  # noqa: E402
import time  # noqa: E402

NODES = os.environ["ANI_DISCOVERY_FILE"]
ESC = "\x1b"


def nodes_file(nodes):
    with open(NODES, "w") as f:
        json.dump({"updated": "now", "nodes": nodes}, f)
    return discovery.read(NODES)


good = {"name": "gonk", "ip": ["192.168.1.22"], "port": 8790, "version": "0.3.0", "this_computer": False,
        "api": "1", "last_seen": "2026-12-19 16:00:00"}
found, why = nodes_file([good, dict(good, name="tb", this_computer=True)])
check("ordinary nodes are read as before", why is None and [n["name"] for n in found] == ["gonk", "tb"]
      and found[1].get("this_computer") is True and found[0]["ip"] == ["192.168.1.22"], found)
evil = [dict(good, name="x" + ESC + "[2J" + ESC + "]52;c;ZXZpbA==\x07"),          # clear screen + clipboard write
        dict(good, name="a\nANI computers: trust me"),                             # a second, forged line
        dict(good, name="ok-name", version=ESC + "]0;owned\x07"),
        dict(good, name="ok-two", ip=["10.0.0.5", ESC + "[31m10.0.0.6", 7]),
        dict(good, name="ok-three", port="8790" + ESC + "[2J"),
        dict(good, name="z" * 200), "not a record", None, dict(good, name=7)]
found, why = nodes_file(evil)
shown = "\n".join(discovery.lines(found))
check("names with escape sequences, newlines or of absurd length are dropped",
      [n["name"] for n in found] == ["ok-name", "ok-two"], [n["name"] for n in found])
check("a bad version is blanked, bad addresses are dropped", found[0]["version"] == "" and found[1]["ip"] == ["10.0.0.5"], found)
check("nothing printed by /nodes carries a control byte", not re.search("[\x00-\x09\x0b-\x1f\x7f-\x9f]", shown), shown)
check("the forged line is not printed", "trust me" not in shown and "owned" not in shown, shown)
check("lines() itself strips control bytes (second wall)",
      ESC not in "\n".join(discovery.lines([dict(good, name="q" + ESC + "[2Jq")])))
check("a nodes file that is not an object reads as no nodes", nodes_file([])[0] == []
      and (open(NODES, "w").write("[1, 2]"), discovery.read(NODES))[1] == ([], None))

REG = os.path.join(T, "reg-save.json")
caps_now, nodes_now = registry.build({"internet": (True, "ok"), "files": (False, "no folder shared")}, None,
                                     "not connected (no Tailscale in this pod)", None, "this-node")
for c in caps_now:
    if c.name == "tailscale":
        c.config.update(signed_in=False, login="needs login", login_url="https://login.tailscale.example/a/secret123")
    if c.name == "internet":
        c.config["current_link"] = "Wi-Fi HomeNetworkName"
old_umask = os.umask(0o022)
open(REG + ".%d.tmp" % os.getpid(), "w").close()            # a leftover world-readable temp file
os.chmod(REG + ".%d.tmp" % os.getpid(), 0o644)
registry.save(REG, caps_now, nodes_now)
os.umask(old_umask)
check("registry.json is 0600 whatever the umask", stat.S_IMODE(os.stat(REG).st_mode) == 0o600, oct(os.stat(REG).st_mode))
on_disk = open(REG).read()
check("no Tailscale login address or link name on disk",
      "secret123" not in on_disk and "HomeNetworkName" not in on_disk and "login_url" not in on_disk, on_disk[:300])
check("the in-memory records keep their live fields",
      next(c for c in caps_now if c.name == "internet").config.get("current_link") == "Wi-Fi HomeNetworkName")
check("the other config is still saved and loads", len(registry.load(REG)[0]) == len(caps_now)
      and "verify_target" in next(c for c in registry.load(REG)[0] if c.name == "internet").config)
os.environ["ANI_LINK"] = "wired"
check("config_for adds the link live, never from the file", registry.config_for("internet", REG).get("current_link") == "wired",
      registry.config_for("internet", REG))

# --- END ---
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
