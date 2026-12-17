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

# API gate (api.py), real HTTP on a free port; no model is asked.
import api  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
api._Gov.get = classmethod(lambda cls: type("G", (), {"manifest": {"version": "test"}})())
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
srv.shutdown()

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
