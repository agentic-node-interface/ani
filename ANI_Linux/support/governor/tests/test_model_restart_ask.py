#!/usr/bin/env python3
"""After a model server restart (task 6e92c5f1, item 2): governor.ask() with a stand-in model call. The in-flight call
dies with the server; with no word of the answer shown yet it is asked again once the server is healthy, not ended
with "ANI's chat engine stopped"; with words already shown the answer ends with one plain line, never a second copy.
Without a restart asked for the question, a failed call still fails as before. No model, no network, no Podman.
    python3 ANI_Linux/support/governor/tests/test_model_restart_ask.py
"""
import contextlib
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
T = tempfile.mkdtemp()
MEM = os.path.join(T, "memory")
os.makedirs(MEM)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=os.path.join(T, "nokey"), ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_USERS=os.path.join(MEM, "users.json"),
                  ANI_SLA=os.path.join(T, "sla.json"), ANI_SLA_LOG=os.path.join(T, "sla.jsonl"))
for k in ("ANI_MODELCTL_IN", "ANI_MODELCTL_OUT", "ANI_MODEL_SOCKET"):
    os.environ.pop(k, None)
sys.path.insert(0, GOV)
import governor  # noqa: E402
import modelrestart  # noqa: E402
import sla  # noqa: E402
import status  # noqa: E402

sla.cause_check = lambda **want: []
passed = failed = 0


def check(name, ok, got=""):
    global passed, failed
    if ok:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  " + name + ("   got: %r" % (got,) if got != "" else ""))


def chunk(text):
    return b"data: " + json.dumps({"choices": [{"delta": {"content": text}}]}).encode() + b"\n"


CALLS = []


def fake_post(script):
    """script: one entry per call: "refused" (the call fails at once), "cut" (one piece, then the server dies),
    or a list of pieces (a whole answer)."""
    @contextlib.contextmanager
    def post(body):
        CALLS.append(1)
        step = script.pop(0)
        if step == "refused":
            raise ConnectionRefusedError("model socket gone")

        def stream():
            if step == "cut":
                yield chunk("Paris is")
                raise ConnectionResetError("model server restarted")
            for p in step:
                yield chunk(p)
            yield b"data: [DONE]\n"
        yield stream()
    return post


def run(script, restart, healthy=True):
    """ask() once for a question; restart: whether a model server restart was asked for it. (answer or the error)"""
    del CALLS[:]
    governor.post = fake_post(list(script))
    modelrestart.wait_healthy = lambda deadline, probe=None: healthy
    status.begin(status.CONSOLE)
    try:
        if restart:
            with sla._lock:
                sla._turns[status._clock()]["restart"] = "0123456789abcdef"
        return governor.ask([{"role": "user", "content": "What is the capital of France?"}], show=False)
    except OSError as e:
        return e
    finally:
        status.end(status.CONSOLE)


got = run(["refused"], restart=False)
check("no restart asked: a failed call fails as before", isinstance(got, OSError) and len(CALLS) == 1, (got, CALLS))
got = run(["refused", ["Paris", " is the capital of France."]], restart=True)
check("restart asked, nothing shown: asked again once healthy, the whole answer comes",
      got == "Paris is the capital of France." and len(CALLS) == 2, (got, CALLS))
got = run(["cut", ["Paris", " is the capital of France."]], restart=True)
check("restart asked, words already shown: one plain line ends the answer, not asked again",
      isinstance(got, str) and got.startswith("Paris is") and got.endswith(governor.RESTART_CUT)
      and "capital" not in got and len(CALLS) == 1, (got, CALLS))
got = run(["refused", ["never"]], restart=True, healthy=False)
check("restart asked, the server never comes back healthy: the call fails as before",
      isinstance(got, OSError) and len(CALLS) == 1, (got, CALLS))
got = run(["refused", "refused"], restart=True)
check("asked again only once: a second failure fails", isinstance(got, OSError) and len(CALLS) == 2, (got, CALLS))

# Failed outright before the alarm (live run 12-30: the model's box had stopped and the chat ended): with somewhere to
# ask, the restart is asked for at once and the question asked again; never while loading, never where none can be.
import causes  # noqa: E402
ASKED = []
real_available, real_health = modelrestart.available, causes._model_health


def early(script, health, can_ask=True, healthy=True):
    del ASKED[:]
    modelrestart.available = lambda: can_ask
    causes._model_health = lambda timeout: health
    sla.model_restart = lambda: ASKED.append(1) or "fedcba9876543210"
    try:
        return run(script, restart=False, healthy=healthy)
    finally:
        modelrestart.available, causes._model_health, sla.model_restart = real_available, real_health, None


got = early(["refused", ["Paris", " is the capital of France."]], "model server: ConnectionRefusedError")
check("box stopped, nothing shown: restart asked at once, asked again, the whole answer comes",
      got == "Paris is the capital of France." and len(CALLS) == 2 and ASKED == [1], (got, CALLS, ASKED))
got = early(["refused"], "model server: ConnectionRefusedError", can_ask=False)
check("box stopped, nowhere to ask (Mac/Windows, tests): fails as before, nothing asked",
      isinstance(got, OSError) and len(CALLS) == 1 and ASKED == [], (got, CALLS, ASKED))
got = early(["refused"], "model server: HTTP 503")
check("loading (503): no restart asked, fails as before", isinstance(got, OSError) and ASKED == [], (got, ASKED))
got = early(["refused"], None)
check("health answers (the call failed for another reason): no restart asked",
      isinstance(got, OSError) and ASKED == [], (got, ASKED))
got = early(["refused", "refused"], "model server: ConnectionRefusedError")
check("restart asked at once, second call fails too: fails, asked only once",
      isinstance(got, OSError) and len(CALLS) == 2 and ASKED == [1], (got, CALLS, ASKED))
got = early(["refused", ["never"]], "model server: ConnectionRefusedError", healthy=False)
check("restart asked at once, never healthy: fails", isinstance(got, OSError) and ASKED == [1], (got, ASKED))

# The stall line names the restart asked before the alarm: the unplug line once, not a second request.
status.begin(status.CONSOLE)
tid = status._clock()
with sla._lock:
    tt = sla._turns[tid]
    tt.update(calls=1, alarmed=True, restart="0123456789abcdef", found={"model": "model server: ConnectionRefusedError"})
    tt["t0"] -= 30
del ASKED[:]
sla.model_restart = lambda: ASKED.append(1) or "x"
line = sla.stall_due(tid)
sla.model_restart = None
status.end(status.CONSOLE)
check("stall line after an early restart: cause + unplug line, no second request",
      line and "unplug" in line and ASKED == [], (line, ASKED))

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
