#!/usr/bin/env python3
"""Unit tests for ANI pairing (pairing.py) and the API's pairing gate. No Podman, no model needed.
    python3 ANI_Linux/support/governor/tests/test_pairing.py
"""
import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
GOV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = tempfile.mkdtemp()
os.environ.update(ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_MEMORY_DIR=os.path.join(T, "memory"), ANI_KEY_FILE=os.path.join(T, "key"),
                  ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"))
os.makedirs(os.path.join(T, "memory"))
USERS = os.path.join(T, "memory", "users.json")
with open(USERS, "w") as f:
    json.dump([{"id": "owner", "tools": ["*"]}, {"id": "sam", "name": "Sam", "tools": ["time", "memory"]}], f)
sys.path.insert(0, GOV)
import pairing  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("ok   " + name) if ok else "FAIL %s   got: %r" % (name, got))


# pairing.py
check("no code yet -> refused", pairing.pair("123456", "phone")[0] is None)
code = pairing.new_code()
check("code is 6 digits", len(code) == 6 and code.isdigit(), code)
check("bad client name refused", pairing.pair(code, "../etc")[0] is None)
tok, why = pairing.pair("000000" if code != "000000" else "111111", "phone")
check("wrong code refused", tok is None and why == "wrong code", why)
tok, why = pairing.pair(code, "phone")
check("right code gives a token", tok and why is None, why)
check("code works once", pairing.pair(code, "laptop")[0] is None)
check("token found", pairing.client_for("Bearer " + tok) == "phone")
check("bad token not found", pairing.client_for("Bearer nope") is None and pairing.client_for(None) is None)
check("token not stored in clear", tok not in open(os.path.join(T, "pairing", "clients.json")).read())
check("file private", oct(os.stat(os.path.join(T, "pairing", "clients.json")).st_mode & 0o777) == "0o600")
code = pairing.new_code()
for _ in range(pairing.CODE_TRIES):
    t, why = pairing.pair("x", "laptop")
check("too many wrong tries voids the code", pairing.pair(code, "laptop")[0] is None, why)
code = pairing.new_code(now=1000)
check("expired code refused", pairing.pair(code, "laptop", now=1000 + pairing.CODE_LIFE + 1)[0] is None)
check("clients listed", [c["name"] for c in pairing.clients()] == ["phone"])
check("unpair", pairing.unpair("phone") and pairing.client_for("Bearer " + tok) is None)

# plan item 8 / test 12: a token belongs to one person
check("plain /pair token is the owner's", pairing.binding("Bearer " + pairing.pair(pairing.new_code(), "a")[0])
      == ("a", "owner"))
sam_tok = pairing.pair(pairing.new_code(user_id="sam"), "sams phone")[0]
check("/pair sam token is sam's", pairing.binding("Bearer " + sam_tok) == ("sams phone", "sam"))
check("person shown in /paired", {"name": "sams phone", "user_id": "sam"}.items()
      <= next(c for c in pairing.clients() if c["name"] == "sams phone").items())
old = "old-token-from-before-binding"
cl = json.load(open(os.path.join(T, "pairing", "clients.json")))
cl.append({"name": "old", "token_sha256": pairing._hash(old), "paired": "2026-12-14 18:00:00"})
pairing._save("clients.json", cl)
check("old token with no person maps to owner", pairing.binding("Bearer " + old) == ("old", "owner"))
check("no token, no person", pairing.binding("Bearer nope") == (None, None))

# console /pair NAME: who may pair for whom (governor.Governor.pair_person), no model
import governor  # noqa: E402
import registry  # noqa: E402
g = governor.Governor.__new__(governor.Governor)
g.user = registry.user("owner")
check("owner /pair at the console is refused: owner codes come from ani-pair on the host (task 273efc3a)",
      g.pair_person("")[0] is None and "ani-pair" in g.pair_person("")[1], g.pair_person(""))
check("owner /pair owner refused the same way", g.pair_person("Owner")[0] is None and "ani-pair" in g.pair_person("owner")[1])
check("owner /pair Sam -> sam (by name, any case)", g.pair_person("SAM") == ("sam", None))
check("owner /pair nobody refused with ani-users hint", g.pair_person("nobody")[0] is None
      and "ani-users add" in g.pair_person("nobody")[1])
g.user = registry.user("sam")
check("sam /pair -> sam", g.pair_person("") == ("sam", None))
check("sam /pair owner refused", g.pair_person("owner")[0] is None and "Only the owner" in g.pair_person("owner")[1])

# API gate (api.py), real HTTP on a free port; no model is asked.
import api  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402


class FakeGov:
    """Stands in for governor.Governor: answers from the gate with whose memory folder it opened, no model."""
    manifest = {"version": "test"}

    def __init__(self, user):
        import memory
        self.user, self.folder = user, memory.folder(user)

    def gate(self, text, say=None):
        return "%s|%s|%s" % (self.user.id, os.path.relpath(self.folder, os.path.join(T, "memory")),
                             ",".join(self.user.tools)), "en"


api.governor.Governor = FakeGov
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


check("version open", call("GET", "/v1/version")[0] == 200)
with urllib.request.urlopen(BASE + "/", timeout=5) as r:
    page = r.read().decode()
    check("phone page open, html, no token in it", r.status == 200 and r.headers["Content-Type"].startswith("text/html")
          and "/v1/pair" in page and "Bearer" in page, r.status)
check("tools closed without token", call("GET", "/v1/tools")[0] == 401)
check("ask closed without token", call("POST", "/v1/ask", {"text": "hi"})[0] == 401)
check("pair with no code -> 403", call("POST", "/v1/pair", {"code": "1", "client": "c"})[0] == 403)
check("pair bad body -> 400", call("POST", "/v1/pair", None)[0] == 400)
code = pairing.new_code()
st, out = call("POST", "/v1/pair", {"code": code, "client": "test client"})
check("pair over HTTP gives a token", st == 200 and out.get("token"), out)
st, out2 = call("POST", "/v1/ask", None, out.get("token"))
check("paired client gets past the gate", st == 400, (st, out2))
check("wrong token still 401", call("GET", "/v1/tools", token="wrong")[0] == 401)
check("version works with the per-person governor", call("GET", "/v1/version")[1].get("ani") == "test")
st, a = call("POST", "/v1/ask", {"text": "hi"}, out.get("token"))
check("owner token answers from the volume root with all tools", st == 200 and a["answer"] == "owner|.|*", (st, a))
st, a = call("POST", "/v1/ask", {"text": "hi"}, sam_tok)
check("sam token answers from users/sam with sam's tools", st == 200 and a["answer"] == "sam|users/sam|time,memory",
      (st, a))
st, a = call("POST", "/v1/ask", {"text": "hi", "user": "owner", "user_id": "owner"}, sam_tok)
check("user id in the body never picks the person (refused, review item 4)",
      st == 403 and not a.get("answer"), (st, a))
check("old token asks as owner", call("POST", "/v1/ask", {"text": "hi"}, old)[1].get("answer", "").startswith("owner|"))
# Node list and Tailscale over the API go through registry.allowed like the chat path (task 37508b2f rumination,
# headless cycle): sam has no nodes or tailscale tool, so no node list and no Tailscale sign-in link.
api.tools_now = lambda: ([], [])
api.discovery.read = lambda: ([{"name": "x"}], "")
st, a = call("GET", "/v1/nodes", token=sam_tok)
check("sam without nodes tool: GET /v1/nodes refused", st == 403 and "nodes" in a.get("error", "") and "local" not in a,
      (st, a))
st, a = call("GET", "/v1/tailscale", token=sam_tok)
check("sam without tailscale tool: GET /v1/tailscale refused", st == 403 and "ani_nodes" not in a, (st, a))
st, a = call("POST", "/v1/tailscale/link", None, sam_tok)
check("sam without tailscale tool: POST /v1/tailscale/link refused", st == 403 and "tailscale" in a.get("error", ""),
      (st, a))
st, a = call("GET", "/v1/nodes", token=out.get("token"))
check("owner with '*': GET /v1/nodes still answers", st == 200 and a.get("local") == [{"name": "x"}], (st, a))
with open(USERS, "w") as f:
    json.dump([{"id": "owner", "tools": ["*"]}], f)
st, a = call("POST", "/v1/ask", {"text": "hi"}, sam_tok)
check("person removed since pairing -> 403, not owner", st == 403 and "no longer" in a.get("error", ""), (st, a))
srv.shutdown()

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
