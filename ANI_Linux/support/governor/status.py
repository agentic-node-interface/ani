"""What the governor is doing for a question right now, so the person can see ANI is not frozen (task 4f8f48b8,
chat half of 93f3eeb0; Phil 2026-12-28 15:3x: a live elapsed time like "Answering... 28s", not dots, not a bar).

A turn is one question. While a model call runs for it, the turn has a stage, the time that stage began and, while
the answer is written, a token count. Stage names are shared with the cell governor's "[ani:status]" line
(governor.cpp, trailblazer): intent (the short intent/tool check), deep_intent (the fuller restatement),
answer (writing the answer).

The chat window shows the stage as "<word>... <N>s" on one line (Ticker), only while a model call runs, and wipes
it before anything else is printed. The phone page reads the same record for its own question through
GET /v1/status?turn=<id> (api.py). Nothing here is kept on disk or in memory after the turn ends."""
import sys
import threading
import time

import sla

STAGES = ("intent", "deep_intent", "answer")
WORDS = {"intent": "Checking your request", "deep_intent": "Checking more closely", "answer": "Answering"}
CONSOLE = "console"             # the chat window's turn id; the API uses the phone's own id for each question
KEEP_ENDED = 30                 # seconds an ended turn still answers a poll with active=false (then it is gone)
MAX_TURNS = 64                  # a client that never ends its turns cannot grow this without bound

_lock = threading.Lock()
_turns = {}                     # turn id -> {"owner", "stage", "since", "tokens", "calls", "ended"}
_local = threading.local()      # this thread's turn id (api.py runs each request in its own thread)


def _now():
    return time.time()


def _clock(turn=None):
    """The time-limit clock (sla.py) for a question. One with no id of its own (an API request without X-ANI-Turn)
    is timed under its thread, so two such requests at once do not share a clock (gonk's review of 50698c5)."""
    return turn if turn is not None else getattr(_local, "clock", None)


def begin(turn=CONSOLE, owner=None):
    """A new question on this thread. The previous record for the same id, if any, is replaced."""
    _local.turn = turn
    _local.clock = turn if turn is not None else ("thread", threading.get_ident())
    with _lock:
        _prune()
        _turns[turn] = {"owner": owner, "stage": None, "since": None, "tokens": 0, "calls": 0, "ended": None}
    sla.begin(_clock())             # the question's clock for the time limits (task 6e92c5f1)


def end(turn=None):
    """The question is answered. Kept KEEP_ENDED seconds so a last poll reads active=false, not unknown."""
    clock = _clock(turn)
    turn = turn or getattr(_local, "turn", None)
    with _lock:
        t = _turns.get(turn)
        if t is not None:
            t.update(stage=None, calls=0, ended=_now())
    sla.end(clock)
    if turn == CONSOLE:
        TICKER.wipe()
    _local.turn = _local.clock = None


def _prune():
    now = _now()
    for k in [k for k, t in _turns.items() if t["ended"] is not None and now - t["ended"] > KEEP_ENDED]:
        del _turns[k]
    while len(_turns) >= MAX_TURNS:
        others = [k for k in _turns if k != CONSOLE]
        if not others:
            break
        del _turns[min(others, key=lambda k: _turns[k]["since"] or 0)]


class calling:
    """`with status.calling("intent"):` around one model call. A new stage restarts the clock; the same stage
    again (two short checks in a row) keeps counting from when it began. On a thread with no turn it does nothing."""

    def __init__(self, stage):
        self.stage = stage if stage in STAGES else "answer"

    def __enter__(self):
        turn = getattr(_local, "turn", None)
        with _lock:
            t = _turns.get(turn)
            if t is not None:
                if t["stage"] != self.stage or t["since"] is None:
                    t.update(stage=self.stage, since=_now(), tokens=0)
                t["calls"] += 1
        sla.call(_clock(), self.stage)
        if turn == CONSOLE:
            TICKER.show()
        return self

    def __exit__(self, *_exc):
        quiet()


class counted:
    """`with status.counted("intent"):` around a model call that must not draw the status line (the line it would
    wipe may hold the end of an answer already printed): the time-limit clock still knows the model was called
    and when it returned (gonk's review of 50698c5)."""

    def __init__(self, stage):
        self.stage = stage if stage in STAGES else "answer"

    def __enter__(self):
        sla.call(_clock(), self.stage)
        return self

    def __exit__(self, *_exc):
        sla.quiet(_clock())


def quiet():
    """The model call returned, or its first words are about to be printed: the chat window's line goes."""
    turn = getattr(_local, "turn", None)
    with _lock:
        t = _turns.get(turn)
        if t is not None and t["calls"] > 0:
            t["calls"] -= 1
    sla.quiet(_clock())
    if turn == CONSOLE:
        TICKER.wipe()


def shown():
    """The first words of the answer are about to be printed: the chat window's line goes (the call goes on)."""
    if getattr(_local, "turn", None) == CONSOLE:
        sla.reply(CONSOLE)          # the reply has started: the 5 s and 10 s limits are read here (task 6e92c5f1)
        TICKER.wipe()


def token(n=1):
    turn = getattr(_local, "turn", None)
    with _lock:
        t = _turns.get(turn)
        if t is not None and t["stage"] == "answer":
            t["tokens"] += n


def get(turn, owner=None, now=None):
    """The record a client may read: only its own turn (owner must match). Unknown or someone else's: None."""
    now = _now() if now is None else now
    with _lock:
        t = _turns.get(turn)
        if t is None or t["owner"] != owner:
            return None
        active = t["ended"] is None and t["stage"] is not None
        return {"active": active, "stage": t["stage"] if active else None,
                "word": WORDS.get(t["stage"]) if active else None,
                "since": t["since"] if active else None,
                "elapsed": int(now - t["since"]) if active and t["since"] else 0,
                "tokens": t["tokens"] if active else 0}


def line(rec):
    """The chat window's text for a record from get(): "Answering... 12s" (and the token count once there is one)."""
    if not rec or not rec["active"]:
        return ""
    text = "%s... %ds" % (rec["word"], rec["elapsed"])
    return text + (" · %d tokens" % rec["tokens"] if rec["tokens"] else "")


class Ticker:
    """The chat window's one status line. Drawn only on a real terminal and only while a model call runs; wiped
    (carriage return + erase line) before the governor prints anything else. Off with ANI_TICKER=0."""

    def __init__(self, out=None, every=0.25):
        self.out, self.every = out, every
        self.lock = threading.Lock()
        self.drawn = ""                 # what is on the line now ("" = nothing)
        self.on = False
        self.thread = None

    def stream(self):
        return self.out or sys.stdout

    def enabled(self):
        import os
        if os.environ.get("ANI_TICKER", "1") == "0":
            return False
        try:
            return self.stream().isatty()
        except (AttributeError, ValueError):
            return False

    def show(self):
        if not self.enabled():
            return
        with self.lock:
            self.on = True
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, name="ani-status", daemon=True)
                self.thread.start()
        self.draw()

    def draw(self):
        # Past the alarm (sla.json alarm_s) with no first words yet: "Still thinking" and its dots take the place
        # of the elapsed time (task 6e92c5f1, slice 2). The clock is the governor's; nothing is asked of the model.
        # At the third dot, and every next_line_s after, a stall line is printed as a line of its own (it is longer
        # than a row); the status line under it then stays empty (slice 3).
        text = sla.stalled(CONSOLE) or line(get(CONSOLE))
        with self.lock:
            if not self.on:
                return
            said = sla.stall_due(CONSOLE)
            if said:
                try:
                    self.stream().write("\r\x1b[K" + said + "\n")
                    self.stream().flush()
                except (OSError, ValueError):
                    return
                self.drawn = ""
            if sla.said(CONSOLE):
                return
            if not text or text == self.drawn:
                return
            try:
                self.stream().write("\r\x1b[K" + text)
                self.stream().flush()
            except (OSError, ValueError):
                return
            self.drawn = text
        sla.visible(CONSOLE)

    def wipe(self):
        with self.lock:
            self.on = False
            if not self.drawn:
                return
            try:
                self.stream().write("\r\x1b[K")
                self.stream().flush()
            except (OSError, ValueError):
                pass
            self.drawn = ""

    def _run(self):
        while True:
            time.sleep(self.every)
            with self.lock:
                if not self.on:
                    self.thread = None
                    return
            self.draw()


TICKER = Ticker()
