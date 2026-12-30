#!/usr/bin/env python3
"""The API leaves at once on a stop signal (task 03717acf, Phil 2026-12-27: "It took a little longer than I would
like, but it did exit"). The API is process 1 in its container; a stop signal it does not handle is ignored there,
and `podman pod rm` then waits 10 seconds before killing it, on every exit. The real api.main runs here in a child
with a stand-in model wait; no Podman, no model.
    python3 ANI_Linux/support/governor/tests/test_api_stop.py
"""
import os
import signal
import subprocess
import sys
import tempfile
import time

GOV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


CHILD = ("import sys, time; sys.path.insert(0, %r)\n"
         "import api\n"
         "api.governor.wait_for_model = lambda *a, **k: %s\n"
         "print('up', flush=True)\n"
         "api.main()\n")


def run(wait):
    """Start the API, send the stop signal, and give (exit code, seconds it took to leave)."""
    work = tempfile.mkdtemp()
    env = dict(os.environ, ANI_API_HOST="127.0.0.1", ANI_API_PORT="0", ANI_MEMORY_DIR=work, HOME=work)
    p = subprocess.Popen([sys.executable, "-c", CHILD % (GOV, wait)], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    p.stdout.readline()
    time.sleep(1.0)                       # past wait_for_model (or inside it), in serve_forever
    t = time.monotonic()
    p.send_signal(signal.SIGTERM)
    try:
        rc = p.wait(timeout=8)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = "still running after 8 s"
    return rc, time.monotonic() - t


rc, took = run("None")
check("while serving: a stop signal ends the API by its own handler (exit 0), not by a kill", rc == 0, rc)
check("while serving: it leaves within 2 seconds", took < 2, took)
rc, took = run("time.sleep(30)")
check("while still waiting for the model: the same", rc == 0 and took < 2, (rc, took))
SRC = open(os.path.join(GOV, "api.py")).read()
check("the handler is set before anything that can wait", SRC.index("signal.signal(signal.SIGTERM") <
      SRC.index("governor.wait_for_model()"))

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
