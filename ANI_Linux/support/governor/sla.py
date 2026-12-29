"""ANI's time limits, and the log of every time one is missed (task 6e92c5f1, slice 1; Phil 2026-12-28 20:06 to
20:28, DECISIONS.md: 1 s something visible, 5 s the reply starts, 10 s alarm; limits are config values and the tests
read them).

The limits live in sla.json beside this file (ANI_SLA names another file, for tests). The governor runs the clock,
never the model: status.py tells this module when a question begins, when its status line is first drawn, when a
model call starts and returns, when the first words of the answer are shown, and when the question is over.

A question that waited longer than a limit gets one line in the miss log (sla.jsonl beside
the governor log): the time, which limit, the seconds waited, the stage, and the causes found (none yet; the cause
checks are a later slice). Never what the person typed.

    visible_s   the status line was first drawn later than this (chat window on a terminal only)
    reply_s     the first words of the answer came later than this
    alarm_s     ... later than this (logged instead of reply_s, not as well)
The clock for the reply runs only for a question that reached the model: a fixed answer is printed at once.

Slice 2, the watcher: once a question has waited alarm_s with no first words, the chat window's status line stops
showing the elapsed time and shows "Still thinking", then a dot each dot_s up to three (stalled(), read by
status.Ticker on its own thread, so it needs nothing from the model). The alarm_s miss is logged at that moment.
When an alarmed question closes it gets a second alarm_s line with its real total wait and "end": "answered",
"no words" (it ended with no answer) or "abandoned" (never ended, dropped after DROP_AFTER give_up_s). Every line
of one question carries the same "q", a random id, so the two can be joined (gonk's review of 5afa81f).

Slice 3, first half: the stall lines themselves and their rotation (stall_line()). Nothing prints them yet: a line
is longer than a terminal row, so it has to be printed as a line of its own with the prompt handed back under it,
which is slice 4. Not yet: that hand-off to the background.

Slice 5: cause_check_s, the time all the cause checks together may take at the alarm (causes.py, not wired in
yet)."""
import datetime
import json
import os
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {"visible_s": 1, "reply_s": 5, "alarm_s": 10, "dot_s": 1, "next_line_s": 15, "give_up_s": 60,
            "cause_check_s": 2}
CONSOLE = "console"             # status.CONSOLE (status.py imports this module, not the other way round)
MAX_TURNS = 64
DROP_AFTER = 10                 # a question that never ended is dropped after this many give_up_s

_lock = threading.Lock()
_turns = {}                     # turn id -> {"t0", "visible", "calls", "stage", "quiet", "replied", "alarmed"}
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


def _miss(turn, limit, waited, stage, q, end=None):
    """One line in the miss log. Nothing from the question: only times, the limit and the stage. q is the
    question's random id; end is set on the closing line of an alarmed question."""
    global LOST
    rec = {"t": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "q": q, "limit": limit,
           "limit_s": limits()[limit], "waited_s": round(waited, 2), "stage": stage,
           "where": "window" if turn == CONSOLE else "api", "causes": []}
    if end:
        rec["end"] = end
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
                        "replied": False, "alarmed": False, "q": os.urandom(4).hex()}
        if _watcher[0] is None or not _watcher[0].is_alive():
            _watcher[0] = threading.Thread(target=_watch, name="ani-sla", daemon=True)
            _watcher[0].start()


_watcher = [None]


def _watch():
    """The alarm clock for every open question, on its own thread: the chat window between model calls (a web
    fetch, the search query), with no status line (ANI_TICKER=0, not a terminal), and a phone's question. It only
    logs the alarm_s miss when the alarm goes; what is drawn is the status line's business. It stops when no
    question is open and is started again by the next one (gonk's review of 69dc6bc)."""
    while True:
        time.sleep(min(0.25, limits()["dot_s"]))
        with _lock:
            turns = list(_turns)
            if not turns:
                _watcher[0] = None
                return
        for turn in turns:
            stalled(turn)
            _drop(turn)


def _drop(turn):
    """A question that never got its end (a path that skipped status.end) must not be watched for ever."""
    with _lock:
        t = _turns.get(turn)
        if t is None:
            return None
        waited = time.monotonic() - t["t0"]
        if waited < DROP_AFTER * limits()["give_up_s"]:
            return None
        del _turns[turn]
    return _miss(turn, "alarm_s", waited, t["stage"], t["q"], end="abandoned") if t["alarmed"] else None


def call(turn, stage):
    """A model call starts for this question. "calls" only ever goes up: it says the question reached the model,
    not how many calls are in flight (status.py keeps that count for its own line)."""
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
        stage, q = t["stage"], t["q"]
    return _miss(turn, "visible_s", waited, stage, q) if waited > limits()["visible_s"] else None


def reply(turn, at=None):
    """The first words of the answer are shown. Counted once for a question; later calls do nothing."""
    with _lock:
        t = _turns.get(turn)
        if t is None or t["replied"] or not t["calls"]:
            return None
        t["replied"] = True
        alarmed = t["alarmed"]         # past the alarm the wait runs to now: "at" may be an early call's return
        waited = (time.monotonic() if at is None or alarmed else at) - t["t0"]
        stage, q = t["stage"], t["q"]
    if alarmed:                         # its alarm line was logged when the alarm went: this one has the real wait
        return _miss(turn, "alarm_s", waited, stage, q, end="answered")
    lim = limits()
    which = "alarm_s" if waited > lim["alarm_s"] else "reply_s" if waited > lim["reply_s"] else None
    return _miss(turn, which, waited, stage, q) if which else None


STILL = "Still thinking"        # the cue every stall line starts with (Phil 2026-12-28 20:1x)


def stalled(turn):
    """The watcher's question, asked by the chat window's status line each time it redraws: has this question waited
    past alarm_s with no first words yet? None if not. Past the alarm: the text for the line, "Still thinking" and
    then one dot each dot_s, three at most. The first time it is past the alarm, the alarm_s miss is logged, then
    and not when the answer finally comes: a question that never answers is still in the log."""
    lim = limits()
    with _lock:
        t = _turns.get(turn)
        if t is None or t["replied"] or not t["calls"]:
            return None
        over = time.monotonic() - t["t0"] - lim["alarm_s"]
        if over < 0:
            return None
        first, t["alarmed"] = not t["alarmed"], True
        stage, q = t["stage"], t["q"]
    if first:
        _miss(turn, "alarm_s", over + lim["alarm_s"], stage, q)
    return STILL + "." * min(3, int(over / lim["dot_s"]))


# Phil's stall lines, word for word (2026-12-28 20:1x, DECISIONS.md). Each is shown after the cue: "Still thinking...
# Geez, why am I taking so long?". The two cause lines are said only when a check found that cause, never in rotation.
LINES = ("Geez, why am I taking so long?",
         "At least you're not seeing a spinning lollipop.",
         "I would be twiddling my thumbs right now if I had thumbs.",
         "While we're waiting, let me tell you a joke. A CPU, a GPU and a quantum computer walk into a bar...",
         "I may be slow, but I'm not stealing your job.",
         "As an AI, I can't tell if the Terminator was the good guy or the bad guy.")
CAUSE_LINES = {"internet": "Have you paid your Wi-Fi bill lately?",
               "model": "Maybe I should just unplug myself and plug back in and see if that works."}
_last_line = [None]             # the last stall line shown, remembered across questions for as long as ANI runs


def stall_line(cause=None, pick=None):
    """The next stall line, with its cue. A found cause that has a line of its own wins over the rotation. Otherwise
    any line but the one shown last, so the same line never comes twice in a row, within a question or across two.
    pick chooses among the candidates (random by default; the tests pass their own)."""
    if cause in CAUSE_LINES:
        text = CAUSE_LINES[cause]
    else:
        import random
        with _lock:
            rest = [x for x in LINES if x != _last_line[0]]
            text = (pick or random.choice)(rest)
            _last_line[0] = text
    return STILL + "... " + text


def end(turn):
    """The question is over. In the chat window, one that reached the model and never showed its first words as they
    came (the answer was checked first and printed whole, or a fixed line replaced it) is timed to its last model
    call's return. A phone's or program's question is timed to now: the API sends the whole answer in one piece
    when it is done, so that is when the person first sees a word (gonk's review of 50698c5)."""
    with _lock:
        t = _turns.get(turn)
        at = None if t is None else t["quiet"] if turn == CONSOLE else time.monotonic()
    rec = reply(turn, at=at) if at is not None else None
    with _lock:
        t = _turns.pop(turn, None)
    if rec is None and t is not None and t["alarmed"] and not t["replied"]:
        rec = _miss(turn, "alarm_s", time.monotonic() - t["t0"], t["stage"], t["q"], end="no words")
    return rec
