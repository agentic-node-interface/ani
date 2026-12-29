#!/usr/bin/env python3
"""The model server restart (task 6e92c5f1): the computer's side (model_restart.sh watch) and the governor's side
(modelrestart.py) against each other, with a stand-in podman that only writes down what it was asked. No model, no
network, no Podman. Covers: one request gives one `podman restart <pod>-model` and an answer with the same id; a
second request within the gap is refused, not acted on; the id is taken from the file's name only, never its content
(a link, a folder or a bad name is removed and never acted on); no folders (the Mac and Windows launchers) means nothing is asked; wanted() asks
for "model" only, never for a 503 (still loading); wait_healthy() waits a 503 through and gives up at its deadline.
    python3 ANI_Linux/support/governor/tests/test_model_restart.py
"""
import os
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
sys.path.insert(0, GOV)
import modelrestart  # noqa: E402

passed = failed = 0


def check(name, ok, got=""):
    global passed, failed
    if ok:
        passed += 1
        print("ok    " + name)
    else:
        failed += 1
        print("FAIL  " + name + ("   got: %r" % (got,) if got != "" else ""))


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return cond()


T = tempfile.mkdtemp()
BIN = os.path.join(T, "bin")
os.makedirs(BIN)
CALLS = os.path.join(T, "podman.calls")
with open(os.path.join(BIN, "podman"), "w") as f:
    f.write('#!/bin/sh\necho "$*" >> "%s"\nexit 0\n' % CALLS)
os.chmod(os.path.join(BIN, "podman"), 0o755)
IN, OUT = os.path.join(T, "in"), os.path.join(T, "out")
os.makedirs(IN)
os.makedirs(OUT)
SECRET = os.path.join(T, "secret")
with open(SECRET, "w") as f:
    f.write("0123456789abcdef0123\n")          # hex on purpose: a link to it must still not be read


def calls():
    try:
        with open(CALLS) as f:
            return f.read().splitlines()
    except OSError:
        return []


env = dict(os.environ, PATH=BIN + os.pathsep + os.environ.get("PATH", ""), POD="ani-test", MODELCTL_IN=IN,
           MODELCTL_OUT=OUT, ANI_MODEL_RESTART_GAP="60", ANI_MODEL_RESTART_POLL="0.1")
w = subprocess.Popen(["sh", os.path.join(GOV, "model_restart.sh"), "watch"], env=env)
try:
    # No folders: nothing is asked (Mac, Windows, a test run).
    for k in ("ANI_MODELCTL_IN", "ANI_MODELCTL_OUT"):
        os.environ.pop(k, None)
    check("no folders: not available", not modelrestart.available())
    check("no folders: request() is None", modelrestart.request() is None)
    os.environ.update(ANI_MODELCTL_IN=IN, ANI_MODELCTL_OUT=OUT)
    check("folders given: available", modelrestart.available())

    # Old style, the id in the content: never read, removed, nothing done.
    with open(os.path.join(OUT, "request"), "w") as f:
        f.write("0123456789abcdef\n")
    check("an id inside the file is never used: removed", wait_for(lambda: not os.path.exists(os.path.join(OUT, "request"))))
    check("an id inside the file: no restart, no answer", calls() == [] and not os.path.exists(os.path.join(IN, "done")),
          calls())

    # A link to a host file under a name with no valid id: removed (the link only), never read or acted on.
    os.symlink(SECRET, os.path.join(OUT, "request.link"))
    check("link with a bad name removed", wait_for(lambda: not os.path.lexists(os.path.join(OUT, "request.link"))))
    check("link with a bad name: no restart, no answer", calls() == [] and not os.path.exists(os.path.join(IN, "done")),
          calls())
    check("link target untouched", open(SECRET).read() == "0123456789abcdef0123\n")

    # Not a hex id in the name: removed, nothing done.
    bad = os.path.join(OUT, "request.$(reboot)")
    open(bad, "w").close()
    check("bad id in the name removed", wait_for(lambda: not os.path.exists(bad)))
    check("bad id: no restart", calls() == [], calls())
    short = os.path.join(OUT, "request.abc123")
    open(short, "w").close()
    check("too short an id removed, no restart", wait_for(lambda: not os.path.exists(short)) and calls() == [], calls())

    # Not a plain file under a VALID name: a folder survives rm -f and would be acted on every MIN_GAP; a link is
    # not the governor's empty file either. Both removed, never acted on.
    d = os.path.join(OUT, "request.0123456789abcdef")
    os.mkdir(d)
    check("folder with a valid name removed", wait_for(lambda: not os.path.lexists(d)))
    check("folder with a valid name: no restart, no answer", calls() == [] and not os.path.exists(os.path.join(IN, "done")),
          calls())
    ln = os.path.join(OUT, "request.fedcba9876543210")
    os.symlink(SECRET, ln)
    check("link with a valid name removed", wait_for(lambda: not os.path.lexists(ln)))
    check("link with a valid name: no restart, no answer", calls() == [] and not os.path.exists(os.path.join(IN, "done")),
          calls())
    check("link target still untouched", open(SECRET).read() == "0123456789abcdef0123\n")

    # One real request: one restart of the model's box, and the answer carries the same id.
    rid = modelrestart.request()
    check("request() gives a 16-digit hex id", bool(rid) and len(rid) == 16, rid)
    check("the request is an empty file named after the id", not os.listdir(OUT) or os.listdir(OUT) == ["request." + rid]
          and os.path.getsize(os.path.join(OUT, "request." + rid)) == 0, os.listdir(OUT))
    got = modelrestart.result(rid, timeout=5)
    check("answer for the same id: rc=0", got == "rc=0", got)
    check("exactly one restart, of <pod>-model", calls() == ["restart -t 5 ani-test-model"], calls())

    # A second request inside the gap: refused, not acted on.
    rid2 = modelrestart.request()
    got = modelrestart.result(rid2, timeout=5)
    check("second request within the gap: too-soon", got == "too-soon", got)
    check("still exactly one restart", len(calls()) == 1, calls())
    check("an old id gets no answer", modelrestart.result("ffffffffffffffff", timeout=0.3) is None)
finally:
    w.terminate()
    w.wait(5)

# When to ask: "model" only, and never while it is loading.
check("wanted: model down", modelrestart.wanted([{"cause": "model", "detail": "model server: ConnectionRefusedError"}]))
check("wanted: model 503 is loading, no", not modelrestart.wanted([{"cause": "model", "detail": "model server: HTTP 503"}]))
check("wanted: internet only, no", not modelrestart.wanted([{"cause": "internet", "detail": "x"}]))
check("wanted: hardware then model", modelrestart.wanted([{"cause": "hardware", "detail": "load"},
                                                            {"cause": "model", "detail": "model server: HTTP 500"}]))
check("wanted: nothing found, no", not modelrestart.wanted([]))

# Waiting for /health: a 503 (loading) is waited through; at the deadline, False.
seq = ["model server: ConnectionRefusedError", "model server: HTTP 503", "model server: HTTP 503", None]
check("wait_healthy waits through a 503", modelrestart.wait_healthy(time.monotonic() + 10, probe=lambda t: seq.pop(0)))
check("wait_healthy: all four probes used", seq == [], seq)
t0 = time.monotonic()
ok = modelrestart.wait_healthy(time.monotonic() + 0.5, probe=lambda t: "model server: HTTP 503")
check("wait_healthy gives up at the deadline", not ok and time.monotonic() - t0 < 2.0, time.monotonic() - t0)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
