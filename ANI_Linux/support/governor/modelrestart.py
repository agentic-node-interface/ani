"""The governor's side of a model server restart (task 6e92c5f1; model_restart.sh is the computer's side).

The model server is boxed outside the governor's pod (run_pod.sh), so the governor only asks: it leaves an empty file
named request.<random id> in ANI_MODELCTL_OUT, and the computer's side restarts the model's box and answers with the id
and the result in ANI_MODELCTL_IN/done. Where those two folders are not given (the Mac and Windows launchers have
no boxed model server, and a test run has none) available() is False and nothing is ever asked, so the stall line
that promises a restart is never said there.

When to ask is sla.py's decision (the cause checks found "model" and it is not just loading, HTTP 503; once a
question). This module only asks, and waits for the server to be healthy again:

    request()               the id asked with, or None when no restart can be asked for here
    result(id, timeout)     the computer's answer for that id ("rc=0", "too-soon", ...), or None if none came
    wait_healthy(deadline)  True once /health says 2xx (a 503 while the model loads is waited through), False at
                            the deadline (time.monotonic())
"""
import os
import secrets
import time

POLL = 0.25
LOADING = "model server: HTTP 503"      # causes._model_health's detail for a model that is still loading


def _dirs():
    return os.environ.get("ANI_MODELCTL_IN", ""), os.environ.get("ANI_MODELCTL_OUT", "")


def available():
    i, o = _dirs()
    return bool(i and o and os.path.isdir(i) and os.path.isdir(o))


def wanted(found):
    """Do the causes found call for a restart? Only "model", and never while it is loading (503)."""
    for c in found or ():
        if isinstance(c, dict) and c.get("cause") == "model":
            return c.get("detail") != LOADING
        if c == "model":                       # a bare name: no detail to say it is loading
            return True
    return False


def request():
    """Ask the computer's side for a restart. The id, or None when there is nowhere to ask or the write failed."""
    if not available():
        return None
    rid = secrets.token_hex(8)
    try:                                    # the id is in the name; the file stays empty and is never read
        os.close(os.open(os.path.join(_dirs()[1], "request." + rid), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except OSError:
        return None
    return rid


def result(rid, timeout=10.0):
    """The computer's answer for this id, or None if none came within timeout seconds."""
    path = os.path.join(_dirs()[0], "done")
    end = time.monotonic() + timeout
    while True:
        try:
            with open(path, encoding="ascii") as f:
                got = f.read(80).split()
            if len(got) == 2 and got[0] == rid:
                return got[1]
        except (OSError, UnicodeDecodeError):
            pass
        if time.monotonic() >= end:
            return None
        time.sleep(POLL)


def down(probe=None):
    """Is the model server down (nothing answers /health, or it answers with an error other than 503 loading)? What
    was seen, or "" when it is up or loading. For a call that failed outright before the alarm (live run 12-30)."""
    if probe is None:
        import causes
        probe = causes._model_health
    try:
        got = probe(2.0)
    except Exception:
        return ""
    return got if got and "HTTP 503" not in got else ""


def wait_healthy(deadline, probe=None):
    """Wait until the model server's /health answers 2xx. A model that is loading (503) or not up yet is waited
    through; False at the deadline. probe(timeout) -> None when healthy, else a detail (causes._model_health)."""
    if probe is None:
        import causes
        probe = causes._model_health
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        try:
            if probe(min(2.0, left)) is None:
                return True
        except Exception:
            pass
        time.sleep(min(POLL * 2, max(0.0, deadline - time.monotonic())))
