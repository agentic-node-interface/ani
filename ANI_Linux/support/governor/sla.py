"""ANI's time limits, and the log of every time one is missed (task 6e92c5f1, slice 1; Phil 2026-12-28 20:06 to
20:28, DECISIONS.md: 1 s something visible, 5 s the reply starts, 10 s alarm; limits are config values and the tests
read them).

The limits live in sla.json beside this file (ANI_SLA names another file, for tests). The governor runs the clock,
never the model: status.py tells this module when a question begins, when its status line is first drawn, when a
model call starts and returns, when the first words of the answer are shown, and when the question is over.

This slice only measures. A question that waited longer than a limit gets one line in the miss log (sla.jsonl beside
the governor log): the time, which limit, the seconds waited, the stage, and the causes found (none yet; the cause
checks are a later slice). Never what the person typed.

    visible_s   the status line was first drawn later than this (chat window on a terminal only)
    reply_s     the first words of the answer came later than this
    alarm_s     ... later than this (logged instead of reply_s, not as well)
The clock for the reply runs only for a question that reached the model: a fixed answer is printed at once."""
import datetime
import json
import os
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {"visible_s": 1, "reply_s": 5, "alarm_s": 10, "dot_s": 1, "next_line_s": 15, "give_up_s": 60}
CONSOLE = "console"             # status.CONSOLE (status.py imports this module, not the other way round)
MAX_TURNS = 64

_lock = threading.Lock()
_turns = {}                     # turn id -> {"t0", "visible", "calls", "stage", "quiet", "replied"}
_limits = None
LOST = 0                        # miss lines that could not be written


def path():
    return os.environ.get("ANI_SLA") or os.path.join(HERE, "sla.json")


def load(file=None):
    """The limits from sla.json. A missing file, a broken file or a value that is not a positive number falls back
    to the default for that key: a bad config file must not stop ANI answering."""
    global _limits
    got = dict(DEFAULTS)
    try:
        with open(file or path(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if isinstance(data, dict):
        for k in DEFAULTS:
            v = data.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                got[k] = v
    _limits = got
    return got


def limits():
    return _limits if _limits is not None else load()


def log_path():
    if os.environ.get("ANI_SLA_LOG"):
        return os.environ["ANI_SLA_LOG"]
    if os.environ.get("ANI_LOG"):
        return os.path.join(os.path.dirname(os.environ["ANI_LOG"]), "sla.jsonl")
    import memory
    return os.path.join(memory.MEM, "sla.jsonl")


def _miss(turn, limit, waited, stage):
    """One line in the miss log. Nothing from the question: only times, the limit and the stage."""
    global LOST
    rec = {"t": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "limit": limit,
           "limit_s": limits()[limit], "waited_s": round(waited, 2), "stage": stage,
           "where": "window" if turn == CONSOLE else "api", "causes": []}
    try:
        with open(log_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:
        LOST += 1
    return rec


def begin(turn):
    """A new question: its clock starts now."""
    with _lock:
        while len(_turns) >= MAX_TURNS:
            del _turns[next(iter(_turns))]
        _turns.pop(turn, None)
        _turns[turn] = {"t0": time.monotonic(), "visible": None, "calls": 0, "stage": None, "quiet": None,
                        "replied": False}


def call(turn, stage):
    """A model call starts for this question."""
    with _lock:
        t = _turns.get(turn)
        if t is not None:
            t["calls"] += 1
            t["stage"] = stage


def quiet(turn):
    """A model call returned."""
    with _lock:
        t = _turns.get(turn)
        if t is not None and t["calls"]:
            t["quiet"] = time.monotonic()


def visible(turn):
    """The status line was drawn for the first time for this question."""
    with _lock:
        t = _turns.get(turn)
        if t is None or t["visible"] is not None:
            return None
        t["visible"] = waited = time.monotonic() - t["t0"]
        stage = t["stage"]
    return _miss(turn, "visible_s", waited, stage) if waited > limits()["visible_s"] else None


def reply(turn, at=None):
    """The first words of the answer are shown (or, for a phone's question, the first piece of the answer has come).
    Counted once for a question; later calls do nothing."""
    with _lock:
        t = _turns.get(turn)
        if t is None or t["replied"] or not t["calls"]:
            return None
        t["replied"] = True
        waited = (time.monotonic() if at is None else at) - t["t0"]
        stage = t["stage"]
    lim = limits()
    which = "alarm_s" if waited > lim["alarm_s"] else "reply_s" if waited > lim["reply_s"] else None
    return _miss(turn, which, waited, stage) if which else None


def end(turn):
    """The question is over. One that reached the model and never showed its first words as they came (the answer
    was checked first and printed whole, or a fixed line replaced it) is timed to its last model call's return."""
    with _lock:
        t = _turns.get(turn)
        at = t["quiet"] if t is not None else None
    rec = reply(turn, at=at) if at is not None else None
    with _lock:
        _turns.pop(turn, None)
    return rec
