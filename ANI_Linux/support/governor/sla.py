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

Slice 3: the stall lines and their rotation (stall_line()), and when one is due (stall_due(), asked by the chat
window's status line): the first at the third dot, another every next_line_s, and at give_up_s one plain line that
the question still has no answer; nothing after that. A stall line is longer than a terminal row, so status.Ticker
prints it as a line of its own. Not yet (slice 4): handing the prompt back under it while the model call goes on.

Slice 5: at the alarm the cause checks (causes.py) run on a thread of their own, cause_check_s at most for all of
them. The causes found go into the question's closing line in the miss log.

Slice 4: the cause checks are told what the question needs (needs(): a web search or a page fetch is under way, so
the internet and the search service are checked too). A cause found by the time the first stall line is due is said
plainly in its place, once for a question (CAUSE_SAID), with Phil's line for it where he gave one; the give-up line
names it too. A model server that answers 503 is still loading, which is said as such.

Model server restart (item 2): when the cause said is "model" and it is not loading, the restart is asked for once
for the question (model_restart, by default modelrestart.request: the computer's side restarts the model's box).
Phil's "unplug myself" line is said only when that request really went out; where no restart can be asked for (the
Mac and Windows launchers, a test run) the plain line stands alone. restarting(turn) tells the governor a restart was
asked for this question, so a model call that dies with the server is asked again once it is healthy. The chat
window hands the prompt back under the first stall line (status.Ticker, typeahead.offer)."""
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
model_restart = None            # asks for a model server restart: () -> id or None; None = modelrestart.request
cause_check = None              # the cause checks to run at the alarm; None = causes.check (the tests put their own)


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


def _miss(turn, limit, waited, stage, q, end=None, causes=None):
    """One line in the miss log. Nothing from the question: only times, the limit and the stage. q is the
    question's random id; end is set on the closing line of an alarmed question."""
    global LOST
    rec = {"t": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "q": q, "limit": limit,
           "limit_s": limits()[limit], "waited_s": round(waited, 2), "stage": stage,
           "where": "window" if turn == CONSOLE else "api", "causes": list(causes or [])}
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
                        "replied": False, "alarmed": False, "q": os.urandom(4).hex(), "causes": [],
                        "lines": 0, "next": None, "gave_up": False, "needs": {}, "found": {},
                        "cause_said": False, "restart": None, "cancelled": False}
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
    return (_miss(turn, "alarm_s", waited, t["stage"], t["q"], end="abandoned", causes=t["causes"])
            if t["alarmed"] else None)


def needs(turn, internet=None, search=None):
    """What this question needs from outside, told by the governor when it starts a web search or opens a page:
    the cause checks at the alarm then look at the internet and the search service too. Once needed, needed for
    the rest of the question."""
    with _lock:
        t = _turns.get(turn)
        if t is not None:
            if internet:
                t["needs"]["need_internet"] = True
            if search:
                t["needs"]["need_search"] = True


def _causes(turn, q):
    """At the alarm, on its own thread: why is this question slow? The names of the causes found go into the
    question's closing line in the miss log; what each check saw is kept only to choose the words said on screen.
    Any error here means no cause found, never a broken answer."""
    with _lock:
        t = _turns.get(turn)
        want = dict(t["needs"]) if t is not None else {}
    try:
        if cause_check is not None:
            found = cause_check(**want)
        else:
            import causes
            found = causes.check(**want)
        names = [str(c["cause"]) for c in found]
        seen = {str(c["cause"]): str(c.get("detail", "")) for c in found}
    except Exception:
        names, seen = [], {}
    with _lock:
        t = _turns.get(turn)
        if t is not None and t["q"] == q:
            t["causes"], t["found"] = names, seen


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
        stage, q, causes = t["stage"], t["q"], t["causes"]
    if alarmed:                         # its alarm line was logged when the alarm went: this one has the real wait
        return _miss(turn, "alarm_s", waited, stage, q, end="answered", causes=causes)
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
        threading.Thread(target=_causes, args=(turn, q), name="ani-causes", daemon=True).start()
    return STILL + "." * min(3, int(over / lim["dot_s"]))


GIVE_UP = "I still have no answer after %d seconds. Your question is still running."
# A cause found by the checks, said plainly (agent wording, Phil has not seen it). The order is the order of blame
# when more than one was found: without the internet the search fails too, and so on.
CAUSE_SAID = (("internet", "The internet is not answering."),
              ("search", "My search service is not answering."),
              ("model", "My model is not answering."),
              ("hardware", "This computer is very busy or short of memory or disk space."))
LOADING = "My model is still loading."


def _cause(t):
    """(cause name, the plain sentence for it) for the first cause found for this question, or (None, "")."""
    for name, words in CAUSE_SAID:
        if name in t["found"]:
            if name == "model" and "HTTP 503" in t["found"][name]:
                return name, LOADING            # 503 from /health: the server is up and reading the model in
            return name, words
    return None, ""


def _restart():
    """Ask for a model server restart. The id asked with, or None (nowhere to ask, or it failed): never raises."""
    try:
        if model_restart is not None:
            return model_restart()
        import modelrestart
        return modelrestart.request()
    except Exception:
        return None


def restarting(turn):
    """The id of the model server restart asked for this question, or None. While it is set and no word of the
    answer has been shown, a model call that failed may be asked again once the server is healthy."""
    with _lock:
        t = _turns.get(turn)
        return t["restart"] if t is not None and t["restart"] and not t["replied"] else None


def restart_now(turn):
    """The model call failed outright before any word was shown (live run 12-30: the model's box had stopped, nothing
    listened, and the chat ended with "close this window and start ANI again" though a restart could be asked for).
    Ask for the restart now, without waiting for the alarm: once a question, as at the alarm. The id, or None."""
    with _lock:
        t = _turns.get(turn)
        if t is None or t["replied"] or t["restart"] is not None:
            return None
        t["restart"] = False                    # asked once for a question, whatever the answer
    rid = _restart()
    with _lock:
        t = _turns.get(turn)
        if t is not None and rid:
            t["restart"] = rid
    return rid


def restart_asked(turn):
    """Was a restart asked for this question (shown or not)? For the governor's plain line when words were cut."""
    with _lock:
        t = _turns.get(turn)
        return bool(t and t["restart"])


def said(turn):
    """Has a stall line been printed for this question? After the first one the status line stays empty."""
    with _lock:
        t = _turns.get(turn)
        return bool(t and t["lines"])


def stall_due(turn, pick=None):
    """Is a line of its own due for this question now? None if not, else the text, handed out once: the first
    stall line at the third dot, another every next_line_s, and at give_up_s the plain give-up line, after which
    nothing more is said. Asked by the chat window's status line each time it redraws."""
    lim = limits()
    with _lock:
        t = _turns.get(turn)
        if t is None or t["replied"] or not t["calls"] or not t["alarmed"] or t["gave_up"]:
            return None
        now = time.monotonic()
        waited = now - t["t0"]
        if waited >= lim["give_up_s"]:
            t["gave_up"] = True
            t["lines"] += 1
            head, tail = (GIVE_UP % int(waited)).split(". ", 1)
            return ". ".join(x for x in (head, _cause(t)[1].rstrip("."), tail) if x)
        due = t["next"] if t["next"] is not None else t["t0"] + lim["alarm_s"] + 3 * lim["dot_s"]
        if now < due:
            return None
        t["next"] = now + lim["next_line_s"]
        t["lines"] += 1
        cause, words = (None, "") if t["cause_said"] else _cause(t)
        if cause:
            t["cause_said"] = True              # the cause is said once for a question; after it the lines rotate
        early = bool(t["restart"])              # already asked before the alarm (restart_now): said, not asked again
        restart = cause == "model" and words != LOADING and t["restart"] is None
        if restart:
            t["restart"] = False                # asked once for a question, whatever the answer
    if restart:
        rid = _restart()
        with _lock:
            t = _turns.get(turn)
            if t is not None and rid:
                t["restart"] = rid
        restart = bool(rid)
    if cause:
        extra = CAUSE_LINES.get(cause) if cause != "model" or restart or (early and words != LOADING) else ""
        return " ".join(x for x in (STILL + "...", words, extra) if x)
    return stall_line(pick=pick)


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


def cancel(turn):
    """The person stopped this question (Ctrl+C) before its first words came: it gets no reply time, and if its
    alarm had gone its closing miss line says "cancelled" (gonk's review of a3114dc, point a)."""
    with _lock:
        t = _turns.get(turn)
        if t is not None and not t["replied"]:
            t["cancelled"] = True


def end(turn):
    """The question is over. In the chat window, one that reached the model and never showed its first words as they
    came (the answer was checked first and printed whole, or a fixed line replaced it) is timed to its last model
    call's return. A phone's or program's question is timed to now: the API sends the whole answer in one piece
    when it is done, so that is when the person first sees a word (gonk's review of 50698c5)."""
    with _lock:
        t = _turns.get(turn)
        if t is not None and t["cancelled"]:
            _turns.pop(turn, None)
            if t["alarmed"]:
                return _miss(turn, "alarm_s", time.monotonic() - t["t0"], t["stage"], t["q"], end="cancelled",
                             causes=t["causes"])
            return None
        at = None if t is None else t["quiet"] if turn == CONSOLE else time.monotonic()
    rec = reply(turn, at=at) if at is not None else None
    with _lock:
        t = _turns.pop(turn, None)
    if rec is None and t is not None and t["alarmed"] and not t["replied"]:
        rec = _miss(turn, "alarm_s", time.monotonic() - t["t0"], t["stage"], t["q"], end="no words",
                    causes=t["causes"])
    return rec
