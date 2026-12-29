#!/usr/bin/env python3
"""The live elapsed time while ANI works (task 4f8f48b8, chat half of 93f3eeb0; Phil 2026-12-28: "Answering... 28s",
not dots, not a bar). The stage record (status.py), the chat window's line (Ticker: only on a terminal, only while a
model call runs, wiped before the answer), and GET /v1/status for the phone's own question. No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_status.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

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
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_REGISTRY=os.path.join(T, "registry.json"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_PERMISSIONS="internet=off")
os.environ.pop("ANI_TICKER", None)
sys.path.insert(0, GOV)
import status  # noqa: E402
import governor  # noqa: E402
import pairing  # noqa: E402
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


class Tty(io.StringIO):
    def __init__(self, tty=True):
        super().__init__()
        self.tty = tty

    def isatty(self):
        return self.tty


def screen(raw):
    """What a terminal shows for raw output with \\r and erase-line: each line's text after its last wipe."""
    out = []
    for ln in raw.split("\n"):
        ln = ln.replace("\x1b[K", "")
        out.append(ln.split("\r")[-1])
    return "\n".join(out)


# --- 1. the stage record -------------------------------------------------------------------------------------------
clock = [1000.0]
real_now = status._now
status._now = lambda: clock[0]
status.TICKER = status.Ticker(out=Tty(False))          # no terminal: nothing is drawn in this part
status.begin("turn-aaaa1111", owner="owner")
check("a new question has no stage until a model call runs", status.get("turn-aaaa1111", "owner")["active"] is False)
with status.calling("intent"):
    clock[0] += 2
    rec = status.get("turn-aaaa1111", "owner")
check("the short check reads 'Checking your request', 2 s after it began",
      rec["active"] and rec["stage"] == "intent" and rec["word"] == "Checking your request" and rec["elapsed"] == 2, rec)
with status.calling("intent"):                          # a second short check: the clock goes on, not from 0
    clock[0] += 1
    rec = status.get("turn-aaaa1111", "owner")
check("two short checks in a row count from the first", rec["elapsed"] == 3, rec)
with status.calling("deep_intent"):
    clock[0] += 4
    rec = status.get("turn-aaaa1111", "owner")
check("the fuller check restarts the clock and reads 'Checking more closely'",
      rec["stage"] == "deep_intent" and rec["elapsed"] == 4 and rec["word"] == "Checking more closely", rec)
with status.calling("answer"):
    status.token(); status.token(5)
    clock[0] += 7
    rec = status.get("turn-aaaa1111", "owner")
check("answering restarts the clock and counts tokens", rec["stage"] == "answer" and rec["elapsed"] == 7
      and rec["tokens"] == 6, rec)
check("the chat window's words for it", status.line(rec) == "Answering... 7s · 6 tokens", status.line(rec))
check("someone else's client reads nothing of it", status.get("turn-aaaa1111", "sam") is None)
check("an unknown id reads nothing", status.get("turn-nope0000", "owner") is None)
status.end()
check("an ended question reads active=false", status.get("turn-aaaa1111", "owner") == {
    "active": False, "stage": None, "word": None, "since": None, "elapsed": 0, "tokens": 0},
    status.get("turn-aaaa1111", "owner"))
clock[0] += status.KEEP_ENDED + 1
status.begin("turn-bbbb2222", owner="owner")            # any new question prunes the old ones
check("an ended question is gone after KEEP_ENDED seconds", status.get("turn-aaaa1111", "owner") is None)
status.end()
with status.calling("answer"):                          # a thread with no question: nothing happens, nothing raises
    status.token()
check("a model call on a thread with no question is not recorded", "turn-cccc3333" not in status._turns)
status._now = real_now

# --- 2. the chat window's line ---------------------------------------------------------------------------------------
out = Tty(True)
status.TICKER = status.Ticker(out=out, every=0.05)
status.begin(status.CONSOLE)
with status.calling("intent"):
    time.sleep(0.15)
    drawn = out.getvalue()
check("on a terminal the line is drawn while the call runs", "Checking your request... 0s" in drawn, drawn)
after = out.getvalue()
check("and wiped when the call returns", after.endswith("\r\x1b[K") and screen(after) == "", after)
time.sleep(0.15)
check("nothing is drawn again between calls", out.getvalue() == after, out.getvalue())
status.end(status.CONSOLE)
pipe = Tty(False)
status.TICKER = status.Ticker(out=pipe, every=0.05)
status.begin(status.CONSOLE)
with status.calling("answer"):
    time.sleep(0.12)
status.end(status.CONSOLE)
check("into a pipe or a log nothing is drawn", pipe.getvalue() == "", pipe.getvalue())
off = Tty(True)
status.TICKER = status.Ticker(out=off, every=0.05)
os.environ["ANI_TICKER"] = "0"
status.begin(status.CONSOLE)
with status.calling("answer"):
    time.sleep(0.12)
status.end(status.CONSOLE)
os.environ.pop("ANI_TICKER")
check("ANI_TICKER=0 turns it off", off.getvalue() == "", off.getvalue())


# --- 3. a streamed answer: the line goes before the first words ------------------------------------------------------
class FakeStream:
    def __init__(self, pieces, delay):
        self.pieces, self.delay = pieces, delay

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        time.sleep(self.delay)                          # the model thinks before its first token
        for p in self.pieces:
            yield b"data: " + json.dumps({"choices": [{"delta": {"content": p}}]}).encode()
        yield b"data: [DONE]"


real_post = governor.post
governor.post = lambda body: FakeStream(["Paris is ", "the capital", " of France."], 0.2)
term = Tty(True)
status.TICKER = status.Ticker(out=term, every=0.05)
status.begin(status.CONSOLE)
with contextlib.redirect_stdout(term):
    answer = governor.ask([{"role": "user", "content": "capital of France?"}])
status.end(status.CONSOLE)
raw = term.getvalue()
check("while the model thinks, 'Answering... Ns' is on the screen", "Answering... 0s" in raw, raw)
check("the answer is printed whole, after the line was wiped", screen(raw) == "Paris is the capital of France."
      and raw.index("\r\x1b[K", raw.index("Answering")) < raw.index("Paris"), raw)
check("the answer itself is unchanged", answer == "Paris is the capital of France.", answer)
governor.post = real_post

# --- 4. over HTTP: GET /v1/status for the phone's own question --------------------------------------------------------
status.TICKER = status.Ticker(out=Tty(False))
go, inside = threading.Event(), threading.Event()


def slow_ask(sent, **kw):
    with status.calling("answer"):
        status.token(3)
        inside.set()
        go.wait(10)
    return "stub answer"


governor.ask = slow_ask
governor.pick_tool = lambda line: "none"
governor.model_intent = lambda text: "chat"
governor.capture.row = lambda *a, **kw: None
srv = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % srv.server_address[1]
TOK = pairing.pair(pairing.new_code(), "owner phone")[0]


def req(method, path, body=None, token=TOK, turn=None):
    r = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body else None)
    if token:
        r.add_header("Authorization", "Bearer " + token)
    if turn:
        r.add_header("X-ANI-Turn", turn)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


TURN = "0123456789abcdef01234567"
got = {}
asker = threading.Thread(target=lambda: got.update(r=req("POST", "/v1/ask", {"text": "tell me about the moon"},
                                                         turn=TURN)))
asker.start()
inside.wait(10)
code, rec = req("GET", "/v1/status?turn=" + TURN)
check("while the phone's question is answered, its status reads Answering with a token count",
      code == 200 and rec.get("active") and rec.get("stage") == "answer" and rec.get("word") == "Answering"
      and rec.get("tokens") == 3 and isinstance(rec.get("elapsed"), int), (code, rec))
code, rec = req("GET", "/v1/status?turn=" + TURN, token=None)
check("no token: refused like every other route", code == 401, (code, rec))
code, rec = req("GET", "/v1/status?turn=bad%20id!")
check("a malformed id is refused", code == 400, (code, rec))
code, rec = req("GET", "/v1/status?turn=ffffffffffffffff")
check("an id nobody sent reads inactive, nothing more", code == 200 and rec == {"active": False, "stage": None},
      (code, rec))
go.set()
asker.join(15)
check("the answer still comes back as before", got.get("r", (0, {}))[0] == 200
      and got["r"][1].get("answer") == "stub answer", got.get("r"))
code, rec = req("GET", "/v1/status?turn=" + TURN)
check("after the answer the status reads inactive", code == 200 and rec.get("active") is False, (code, rec))
srv.shutdown()

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
