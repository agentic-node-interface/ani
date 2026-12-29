#!/usr/bin/env python3
"""ANI's time limits and the miss log (task 6e92c5f1, slice 1; Phil 2026-12-28: 1 s something visible, 5 s the reply
starts, 10 s alarm, all config values that the tests read). The limits come from sla.json; a question that waits past
one gets one line in sla.jsonl, never with what the person typed. Past alarm_s the status line says "Still thinking"
and adds a dot each dot_s (slice 2); the stall lines after the dots are a later slice. No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_sla.py
"""
import io
import json
import os
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
T = tempfile.mkdtemp()
CONF, MISSES = os.path.join(T, "sla.json"), os.path.join(T, "sla.jsonl")
# Short limits so the suite is fast, wide enough apart for a slow test machine (macOS runners). Every wait below is worked out from these; no test holds a number of its own.
with open(CONF, "w") as f:
    json.dump({"visible_s": 0.4, "reply_s": 0.8, "alarm_s": 1.6, "dot_s": 0.15, "next_line_s": 1, "give_up_s": 4}, f)
MEM = os.path.join(T, "memory")
os.makedirs(MEM)
with open(os.path.join(T, "key"), "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
os.environ.update(ANI_SLA=CONF, ANI_SLA_LOG=MISSES, ANI_LOG=os.path.join(T, "gov.log"), ANI_MEMORY_DIR=MEM,
                  ANI_KEY_FILE=os.path.join(T, "key"), ANI_USERS=os.path.join(MEM, "users.json"),
                  ANI_REGISTRY=os.path.join(T, "registry.json"), ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"),
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_PERMISSIONS="internet=off")
os.environ.pop("ANI_TICKER", None)
sys.path.insert(0, GOV)
import sla  # noqa: E402
import status  # noqa: E402
FOUND = []                                      # what the cause checks "find" (no model, network or Podman here)
WANTED = []                                     # what each run of the cause checks was told the question needs


def fake_causes(**want):
    WANTED.append(want)
    return [{"cause": c.split("=")[0], "detail": c.split("=")[-1]} for c in FOUND]


sla.cause_check = fake_causes

passed = failed = 0


def check(name, ok, got=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL: %s %s" % (name, ("-> %r" % (got,)) if got != "" else ""))


def misses():
    try:
        with open(MISSES) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


def pair(m, end="answered"):
    """An alarmed question's two lines: the alarm when it went, then the close with the real wait; one id."""
    return (len(m) == 2 and [x["limit"] for x in m] == ["alarm_s", "alarm_s"] and m[0]["q"] == m[1]["q"]
            and "end" not in m[0] and m[1].get("end") == end and m[1]["waited_s"] >= m[0]["waited_s"])


def wait_for(cond, until):
    """Poll until cond() is true or the clock passes until: a slow machine's sleeps overrun (threepio's macOS adds
    0.06 to 0.15 s to each), so a test waits for the thing itself and not for a moment just after it is due."""
    while not cond() and time.monotonic() < until:
        time.sleep(0.01)
    return cond()


def sleep_until(t):
    time.sleep(max(0, t - time.monotonic()))


def clear():
    if os.path.exists(MISSES):
        os.remove(MISSES)


class Tty(io.StringIO):
    def isatty(self):
        return True


def question(delay, turn=status.CONSOLE, show=True, stage="answer", tty=True):
    """One question whose model call takes `delay` seconds before its first words."""
    status.TICKER.out = Tty() if tty else io.StringIO()
    status.begin(turn)
    with status.calling(stage):
        time.sleep(delay)
        if show:
            status.token()
            status.shown()
    status.end(turn)
    return status.TICKER.out.getvalue()


L = sla.load()
SECRET = "what is my bank password zebra"

# --- the shipped file ------------------------------------------------------------------------------------------------
with open(os.path.join(GOV, "sla.json")) as f:
    shipped = json.load(f)
check("the shipped limits are Phil's: 1 s visible, 5 s reply, 10 s alarm",
      (shipped["visible_s"], shipped["reply_s"], shipped["alarm_s"]) == (1, 5, 10), shipped)
check("the shipped file and the built-in defaults agree, key for key", shipped == sla.DEFAULTS, shipped)
check("the cause checks' limit is 2 s in both the shipped file and the defaults (slice 5)",
      shipped.get("cause_check_s") == sla.DEFAULTS.get("cause_check_s") == 2, shipped)
with open(os.path.join(GOV, "Containerfile")) as f:
    cf = f.read()
check("sla.py and sla.json are in the image", " sla.py " in cf and " sla.json " in cf)
check("the test limits were read from the file ANI_SLA names", L["reply_s"] == 0.8 and L["alarm_s"] == 1.6, L)

# --- 1. a fast reply: status line within visible_s, nothing logged ---------------------------------------------------
clear()
out = question(L["reply_s"] * 0.5)
check("fast reply: the status line was drawn", "Answering..." in out, out)
check("fast reply: nothing in the miss log", misses() == [], misses())

# --- 2. between reply_s and alarm_s: one reply_s miss ------------------------------------------------------------------
clear()
question((L["reply_s"] + L["alarm_s"]) / 2)
m = misses()
check("slow reply: one miss, for reply_s", len(m) == 1 and m[0]["limit"] == "reply_s", m)
check("slow reply: the line carries the limit, the wait, the stage and where",
      m and m[0]["limit_s"] == L["reply_s"] and L["reply_s"] < m[0]["waited_s"] < L["alarm_s"]
      and m[0]["stage"] == "answer" and m[0]["where"] == "window" and m[0]["causes"] == [], m)

# --- 3. past the alarm: one alarm_s miss, not two lines ----------------------------------------------------------------
clear()
status.begin(status.CONSOLE)
status._turns[status.CONSOLE]["question"] = SECRET       # even if a later change kept the text on the record
with status.calling("answer"):
    time.sleep(L["alarm_s"] * 1.2)
    status.shown()
status.end(status.CONSOLE)
m = misses()
check("past the alarm: the alarm_s line, then its closing line with the real wait", pair(m), m)
with open(MISSES) as f:
    text = f.read()
check("the miss log never holds the question", "zebra" not in text and "password" not in text, text)
check("a miss line has only the known keys",
      set(m[0]) == {"t", "q", "limit", "limit_s", "waited_s", "stage", "where", "causes"}
      and set(m[1]) == set(m[0]) | {"end"}, (sorted(m[0]), sorted(m[1])))

# --- 4. the watcher: nothing before alarm_s; then "Still thinking" and a dot each dot_s, three at most ----------------
status.TICKER.every = L["dot_s"] / 5            # the line is redrawn often enough to see each dot
clear()
out = question(L["alarm_s"] * 0.8)
check("no stall text before alarm_s", sla.STILL not in out and "Answering..." in out, out)
clear()
status.TICKER.out = Tty()
t0 = time.monotonic()
status.begin(status.CONSOLE)
with status.calling("answer"):
    sleep_until(t0 + L["alarm_s"])
    wait_for(lambda: misses() and sla.STILL in status.TICKER.out.getvalue(), t0 + L["alarm_s"] + L["dot_s"] * 5)
    at_alarm, logged_at_alarm = status.TICKER.out.getvalue(), misses()
    time.sleep(L["dot_s"] * 6)
    waiting = status.TICKER.out.getvalue()
    status.token()
    status.shown()
status.end(status.CONSOLE)
frames = [x.replace("\x1b[K", "") for x in waiting.split("\r") if x.replace("\x1b[K", "")]
said = [x[:-1] for x in frames if x.endswith("\n")]          # lines of their own: the stall lines
frames = [x for x in frames if not x.endswith("\n")]
stall = [x for x in frames if x.startswith(sla.STILL)]
check("at the third dot one stall line is printed, on a line of its own, where the dots were",
      len(said) == 1 and said[0] in [sla.STILL + "... " + x for x in sla.LINES]
      and waiting.count("\n") == 1 and waiting.endswith("\n"), (said, waiting[-90:]))
check("at alarm_s the elapsed time gives way to 'Still thinking'",
      at_alarm.replace("\x1b[K", "").split("\r")[-1].startswith(sla.STILL), at_alarm[-60:])
check("the alarm_s miss is logged when the alarm goes, while the question still waits",
      [x["limit"] for x in logged_at_alarm] == ["alarm_s"], logged_at_alarm)
# a busy test machine may miss one redraw, so the order and the end are checked, not every frame
check("then dots are added, never taken away, three at most",
      stall and stall == sorted(stall, key=len) and set(stall) <= {sla.STILL + "." * n for n in range(4)}
      and len(set(stall)) >= 2 and said and said[0].startswith(sla.STILL + "... "), (stall, said))   # the third dot comes with the line
check("the elapsed time came first and is not drawn again after the alarm",
      frames[0].startswith("Answering...") and not any(x.startswith("Answering") for x in frames[frames.index(stall[0]):]),
      frames)
check("nothing is left on the status line before the first words",
      status.TICKER.out.getvalue().endswith(("\r\x1b[K", "\n")) and status.TICKER.drawn == "")
m = misses()
check("when the answer comes the question gets its closing line, with the whole wait",
      pair(m) and m[1]["waited_s"] > L["alarm_s"] + L["dot_s"] * 5, m)
clear()
out = question(L["alarm_s"] + L["dot_s"] * 1.5)
check("answered between the alarm and the third dot: the dots are wiped, no stall line",
      sla.STILL in out and "\n" not in out and out.endswith("\r\x1b[K"), out[-60:])
check("the miss was timed at the alarm, not at the late answer", m and m[0]["waited_s"] < L["alarm_s"] + L["dot_s"] * 5, m)
# 3 (rest). later lines every next_line_s, never the same twice in a row; the give-up line at give_up_s, then silence
clear()
FOUND[:] = ["hardware"]
status.TICKER.out = Tty()
t0 = time.monotonic()
status.begin(status.CONSOLE)
with status.calling("answer"):
    first_due = t0 + L["alarm_s"] + 3 * L["dot_s"]
    wait_for(lambda: status.TICKER.out.getvalue().count("\n") >= 2, first_due + L["next_line_s"] * 1.5)
    two, at_two = status.TICKER.out.getvalue(), time.monotonic() - t0
    wait_for(lambda: sla.GIVE_UP[:20] in status.TICKER.out.getvalue(), t0 + L["give_up_s"] * 1.3)
    gave, at_gave = status.TICKER.out.getvalue(), time.monotonic() - t0
    time.sleep(L["next_line_s"] * 1.5)
    after = status.TICKER.out.getvalue()
    status.shown()
status.end(status.CONSOLE)
lines = [x.split("\r")[-1].replace("\x1b[K", "") for x in after.split("\n")[:-1]]
check("a second stall line comes next_line_s after the first, and differs from it",
      two.count("\n") == 2 and lines[0] != lines[1] and at_two >= L["alarm_s"] + 3 * L["dot_s"] + L["next_line_s"]
      and lines[1] in [sla.STILL + "... " + y for y in sla.LINES], (at_two, lines))
check("a cause found at the alarm is said plainly in place of the first stall line, once (slice 4)",
      lines[0] == sla.STILL + "... " + dict(sla.CAUSE_SAID)["hardware"]
      and sum(dict(sla.CAUSE_SAID)["hardware"] in x for x in lines[:-1]) == 1, lines)
check("the give-up line names the cause too",
      lines[-1] == (sla.GIVE_UP % int(L["give_up_s"])).replace(". ", ". " + dict(sla.CAUSE_SAID)["hardware"] + " ", 1)
      or dict(sla.CAUSE_SAID)["hardware"] in lines[-1], lines[-1])
check("at give_up_s the plain give-up line is printed, once",
      at_gave >= L["give_up_s"] and after.count(sla.GIVE_UP[:20]) == 1 and lines[-1].startswith(sla.GIVE_UP[:20]),
      (at_gave, lines))
check("nothing more is said after the give-up line", after == gave, after[len(gave):])
check("no two stall lines in a row are the same", all(a != b for a, b in zip(lines, lines[1:])), lines)
check("the status line stays empty under a stall line: no elapsed time, no dots again",
      not any(x.startswith(("Answering", sla.STILL + ".")) and not x.startswith(sla.STILL + "... ")
              for x in after.split("\n", 1)[1].replace("\x1b[K", "").replace("\n", "\r").split("\r")), after)
m = misses()
check("the causes found at the alarm are named in the question's closing line, and only there",
      pair(m) and m[0]["causes"] == [] and m[1]["causes"] == ["hardware"], m)
FOUND[:] = []
clear()
sla.cause_check = lambda **want: 1 / 0
question(L["alarm_s"] * 1.2)
check("cause checks that break do not break the question: its closing line has no causes",
      pair(misses()) and misses()[1]["causes"] == [], misses())
sla.cause_check = fake_causes
# --- slice 4: which cause is said, and what the checks are told the question needs ----------------------------------
def first_line(found, internet=False, search=False):
    """The first stall line of a question for which the cause checks found `found`."""
    FOUND[:] = found
    del WANTED[:]
    clear()
    status.TICKER.out = Tty()
    status.begin(status.CONSOLE)
    if internet or search:
        status.needs(internet=internet, search=search)
    with status.calling("answer"):
        wait_for(lambda: "\n" in status.TICKER.out.getvalue(), time.monotonic() + L["alarm_s"] + 3 * L["dot_s"] + 2)
        status.shown()
    status.end(status.CONSOLE)
    FOUND[:] = []
    return status.TICKER.out.getvalue().split("\n")[0].split("\r")[-1].replace("\x1b[K", "")


SAID = dict(sla.CAUSE_SAID)
got = first_line(["internet=no route"], internet=True, search=True)
check("6: the internet is down during a search: the line names the internet and has Phil's Wi-Fi line, no joke",
      got == "%s... %s %s" % (sla.STILL, SAID["internet"], sla.CAUSE_LINES["internet"]), got)
check("6: the cause checks were told the question needs the internet and the search service",
      WANTED == [{"need_internet": True, "need_search": True}], WANTED)
got = first_line([])
check("a question that needs nothing from outside: the checks are told so, and the line is one of Phil's",
      WANTED == [{}] and got in [sla.STILL + "... " + y for y in sla.LINES], (WANTED, got))
got = first_line(["model=model server: TimeoutError"])
check("the model server gives no answer and no restart can be asked for here: said plainly, no unplug line",
      got == "%s... %s" % (sla.STILL, SAID["model"]) and sla.CAUSE_LINES["model"] not in got, got)
got = first_line(["model=model server: HTTP 503"])
check("the model server answers 503: it is still loading, said as such",
      got == "%s... %s" % (sla.STILL, sla.LOADING), got)
# 7: the model server is not answering and a restart can be asked for: the unplug line, the restart asked once.
RESTARTS = []
sla.model_restart = lambda: RESTARTS.append(1) or "0123456789abcdef"
got = first_line(["model=model server: ConnectionRefusedError"])
check("7: the model server is down: the plain line and Phil's unplug line",
      got == "%s... %s %s" % (sla.STILL, SAID["model"], sla.CAUSE_LINES["model"]), got)
check("7: the restart was asked for exactly once", len(RESTARTS) == 1, RESTARTS)
got = first_line(["model=model server: HTTP 503"])
check("7: a 503 (still loading) never asks for a restart", len(RESTARTS) == 1 and sla.CAUSE_LINES["model"] not in got,
      (RESTARTS, got))
first_line(["model=model server: TimeoutError"])
check("7: the next question may ask again, once", len(RESTARTS) == 2, RESTARTS)
sla.model_restart = lambda: RESTARTS.append(1) and None
got = first_line(["model=model server: TimeoutError"])
check("7: the request did not go out: no unplug line", sla.CAUSE_LINES["model"] not in got and len(RESTARTS) == 3,
      (RESTARTS, got))
sla.model_restart = lambda: 1 / 0
got = first_line(["model=model server: TimeoutError"])
check("7: a request that raises is no restart, never a broken line", got == "%s... %s" % (sla.STILL, SAID["model"]), got)
sla.model_restart = None
got = first_line(["model=x", "internet=y", "search=z", "hardware=w"], internet=True, search=True)
check("several causes: the internet is blamed first", SAID["internet"] in got, got)
check("the miss log names every cause found, never what a check saw",
      pair(misses()) and misses()[1]["causes"] == ["model", "internet", "search", "hardware"]
      and "x" not in json.dumps([m.get("causes") for m in misses()]), misses())

# --- slice 4: "Still thinking" is drawn for the whole question, not only while a model call may draw ----------------
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
with status.calling("intent"):
    pass
gap_from = len(status.TICKER.out.getvalue())
wait_for(lambda: sla.STILL + "." in status.TICKER.out.getvalue(), time.monotonic() + L["alarm_s"] + 2 * L["dot_s"] + 1)
gap = status.TICKER.out.getvalue()[gap_from:]
check("between two model calls, past the alarm: Still thinking is drawn", sla.STILL in gap, gap)
check("the line the first call left free is drawn on, no empty line added", "\n" not in gap, gap)
with status.calling("answer"):
    status.shown()
check("the first words take it away", status.TICKER.out.getvalue().endswith("\r\x1b[K") and status.TICKER.drawn == "",
      status.TICKER.out.getvalue()[-30:])
status.end(status.CONSOLE)
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
with status.counted("intent"):
    wait_for(lambda: sla.STILL in status.TICKER.out.getvalue(), time.monotonic() + L["alarm_s"] + 1)
    under = status.TICKER.out.getvalue()
    status.output()
    after_print = status.TICKER.out.getvalue()[len(under):]
    time.sleep(L["dot_s"] * 3)
    quiet_after = status.TICKER.out.getvalue()[len(under) + len(after_print):]
status.end(status.CONSOLE)
check("under a call that draws no elapsed time, past the alarm: Still thinking, on a line of its own",
      under.startswith("\n" + sla.STILL) and "Checking" not in under, under)
check("before the governor prints, the line is wiped", after_print == "\r\x1b[K", after_print)
check("and nothing is drawn again until the next model call starts", quiet_after == "", quiet_after)
out = question(L["reply_s"] * 0.5)
check("before the alarm nothing but the elapsed time is ever drawn (4)", sla.STILL not in out and "\n" not in out, out)

os.environ["ANI_TICKER"] = "0"
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
with status.calling("answer"):
    time.sleep(L["alarm_s"] + L["dot_s"] * 5)
status.end(status.CONSOLE)
check("ANI_TICKER=0: no stall line is printed", status.TICKER.out.getvalue() == "", status.TICKER.out.getvalue())
os.environ.pop("ANI_TICKER")
# 5 (part). the next question starts clean: its own clock, the elapsed time again
clear()
out = question(L["reply_s"] * 0.5)
check("the next question shows the elapsed time, no stall text, no miss", sla.STILL not in out and misses() == [], (out, misses()))
# 11. no status line (ANI_TICKER=0, or not a terminal): no stall text on screen, the miss is still logged
os.environ["ANI_TICKER"] = "0"
clear()
out = question(L["alarm_s"] * 1.2)
check("ANI_TICKER=0 past the alarm: nothing drawn, the alarm_s miss and its closing line logged",
      out == "" and pair(misses()), (out, misses()))
os.environ.pop("ANI_TICKER")
clear()
out = question(L["alarm_s"] * 1.2, tty=False)
check("not a terminal past the alarm: nothing drawn, the alarm_s miss logged",
      out == "" and pair(misses()), (out, misses()))
# the alarm goes with no status line too, and between model calls (gonk's review of 69dc6bc)
os.environ["ANI_TICKER"] = "0"
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
with status.calling("intent"):
    pass
time.sleep(L["alarm_s"] + L["dot_s"] * 6)       # stuck after the intent check, in a web fetch: no model call running
check("no status line and no model call running: the alarm_s miss is still logged when the alarm goes",
      [x["limit"] for x in misses()] == ["alarm_s"] and status.TICKER.out.getvalue() == "", misses())
status.end(status.CONSOLE)
check("and its end adds only the closing line, timed to the end and not to the early call's return",
      pair(misses()) and misses()[1]["waited_s"] > L["alarm_s"], misses())
os.environ.pop("ANI_TICKER")
clear()
status.begin("phone-9", owner="u1")
with status.calling("answer"):
    time.sleep(L["alarm_s"] + L["dot_s"] * 6)
    check("a phone's question past the alarm is logged while it still waits",
          [(x["limit"], x["where"]) for x in misses()] == [("alarm_s", "api")], misses())
status.end()
check("and its end adds only the closing line", pair(misses()), misses())
time.sleep(1)
check("the alarm thread stops when no question is open", sla._watcher[0] is None, sla._watcher)
# 10 (part). a model call that never shows words: the alarm is in the log before the question ends
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
with status.calling("answer"):
    time.sleep(L["alarm_s"] + L["dot_s"])
    check("a question that has not answered yet is already in the miss log", [x["limit"] for x in misses()] == ["alarm_s"], misses())
status.end(status.CONSOLE)
check("and the end adds only the closing line", pair(misses()), misses())
# an alarmed question that ends with no answer, and one that never ends (gonk's review of 5afa81f)
clear()
sla.begin(sla.CONSOLE)
sla.call(sla.CONSOLE, "answer")
time.sleep(L["alarm_s"] + L["dot_s"] * 2)
sla.end(sla.CONSOLE)                            # the model call never returned
check("an alarmed question that ends with no answer: its closing line says so", pair(misses(), "no words"), misses())
clear()
sla.begin("fast-no-end")
sla.end("fast-no-end")
check("a question that never reached the model and ends: nothing logged", misses() == [], misses())
keep, sla.DROP_AFTER = sla.DROP_AFTER, L["alarm_s"] * 1.3 / L["give_up_s"]
sla.begin("never-ended")
sla.call("never-ended", "answer")
time.sleep(L["alarm_s"] * 1.3 + L["dot_s"] * 4)
check("a question that never gets its end is dropped, with a closing line",
      pair(misses(), "abandoned") and "never-ended" not in sla._turns, (misses(), sla._turns))
sla.DROP_AFTER = keep

# --- 9. the limit is the file's: move alarm_s and the same wait is judged differently ---------------------------------
clear()
wait = L["alarm_s"] * 1.2
with open(CONF, "w") as f:
    json.dump(dict(L, alarm_s=wait * 3), f)
sla.load()
question(wait)
m = misses()
check("alarm_s raised in sla.json: the same wait is a reply_s miss", len(m) == 1 and m[0]["limit"] == "reply_s", m)
with open(CONF, "w") as f:
    json.dump(dict(L, reply_s=wait * 2, alarm_s=wait * 3), f)
sla.load()
clear()
question(wait)
check("reply_s raised too: no miss", misses() == [], misses())
with open(CONF, "w") as f:
    json.dump(L, f)
L = sla.load()

# --- what is not a miss ------------------------------------------------------------------------------------------------
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)                    # a fixed answer: no model call, however long the turn stays open
time.sleep(L["reply_s"] * 1.5)
status.end(status.CONSOLE)
check("a question that never reached the model is not timed", misses() == [], misses())
clear()
status.begin(status.CONSOLE)                    # the person sits at the prompt after a fast answer
with status.calling("answer"):
    status.shown()
time.sleep(L["reply_s"] * 1.5)
status.end(status.CONSOLE)
check("time after the first words is not counted", misses() == [], misses())

# --- an answer checked first and printed whole: timed to the model call's return ---------------------------------------
clear()
question((L["reply_s"] + L["alarm_s"]) / 2, show=False, stage="intent")
m = misses()
check("no words shown as they came: timed to the last model call's return",
      len(m) == 1 and m[0]["limit"] == "reply_s" and m[0]["stage"] == "intent", m)

# --- visible_s ---------------------------------------------------------------------------------------------------------
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
time.sleep((L["visible_s"] + L["reply_s"]) / 2)  # something slow before the first model call
with status.calling("intent"):
    status.shown()
status.end(status.CONSOLE)
m = misses()
check("the status line first drawn late: one visible_s miss", [x["limit"] for x in m] == ["visible_s"], m)
clear()
question(L["reply_s"] * 0.5, tty=False)
check("not a terminal: no status line, so visible_s is not judged", misses() == [], misses())
os.environ["ANI_TICKER"] = "0"
clear()
out = question((L["reply_s"] + L["alarm_s"]) / 2)
check("ANI_TICKER=0: nothing drawn, the reply miss is still logged",
      out == "" and [x["limit"] for x in misses()] == ["reply_s"], (out, misses()))
os.environ.pop("ANI_TICKER")

# --- a phone's or program's question: the whole answer is sent at the end, so that is when it is timed ---------------
clear()
status.begin("phone-1", owner="u1")
with status.calling("answer"):
    time.sleep(L["reply_s"] * 0.2)
    status.token()                              # the model's first piece comes early; the phone sees nothing yet
    time.sleep((L["reply_s"] + L["alarm_s"]) / 2 - L["reply_s"] * 0.2)  # the whole wait ends midway between the two limits
    status.token()
status.end()
m = misses()
check("a phone's question is timed to when the answer is sent, not to the model's first piece",
      len(m) == 1 and m[0]["limit"] == "reply_s" and m[0]["where"] == "api", m)
clear()
status.begin("phone-2", owner="u1")
with status.calling("answer"):
    status.token()
status.end()
check("a fast phone answer: no miss", misses() == [], misses())
# two requests at once with no turn id: each has its own clock (gonk's review of 50698c5)
import threading  # noqa: E402
clear()
go = threading.Event()


def request(wait):
    t0 = time.monotonic()
    status.begin(None, owner="u1")
    with status.calling("answer"):
        go.wait()
        sleep_until(t0 + wait)                  # to a deadline from its own start: sleep overruns do not add up
    status.end()


GAP = L["dot_s"]
slow = threading.Thread(target=request, args=((L["reply_s"] + L["alarm_s"]) / 2,))
fast = threading.Thread(target=request, args=(0,))
slow.start()
time.sleep(GAP)
fast.start()                                    # begins second: with a shared clock it would wipe the slow one's
time.sleep(GAP)
go.set()
slow.join()
fast.join()
m = misses()
check("two requests with no turn id do not share a clock: the slow one is logged, once",
      m and len({x["q"] for x in m}) == 1 and ([x["limit"] for x in m] in (["reply_s"], ["alarm_s"]) or pair(m))
      and sla._turns == {}, (m, sla._turns))     # one question logged; a slow machine may push it past the alarm
# a model call that must not draw the status line is still on the clock
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
with status.counted("intent"):
    time.sleep((L["reply_s"] + L["alarm_s"]) / 2)
out = status.TICKER.out.getvalue()
status.end(status.CONSOLE)
m = misses()
check("status.counted: nothing drawn, and the call's time is counted",
      out == "" and [x["limit"] for x in m] == ["reply_s"] and m[0]["stage"] == "intent", (out, m))
import governor  # noqa: E402,F401
import inspect  # noqa: E402
src = inspect.getsource(governor)
check("every model call in the governor is on the clock (status.calling or status.counted)",
      src.count("post(") - 1 == src.count("status.calling(") + src.count("status.counted("),
      (src.count("post("), src.count("status.calling("), src.count("status.counted(")))

# --- 5. stall lines: Phil's words, the cue first, never the same line twice in a row --------------------------------
check("six lines in the rotation, each used as written", len(sla.LINES) == 6 and len(set(sla.LINES)) == 6)
seen = [sla.stall_line() for _ in range(200)]
check("every stall line starts with the cue", all(x.startswith(sla.STILL + "... ") for x in seen))
check("never the same line twice in a row", all(a != b for a, b in zip(seen, seen[1:])))
check("all six come up", {x[len(sla.STILL) + 4:] for x in seen} == set(sla.LINES))
first = lambda rest: rest[0]  # noqa: E731
a, b, c = sla.stall_line(pick=first), sla.stall_line(pick=first), sla.stall_line(pick=first)
check("the last line is remembered from one question to the next", a != b and b != c, (a, b, c))
check("the cause lines are not in the rotation", not set(sla.CAUSE_LINES.values()) & set(sla.LINES))
before = sla._last_line[0]
got = sla.stall_line(cause="internet")
check("internet down: the Wi-Fi bill line, and the rotation is left where it was",
      got == sla.STILL + "... Have you paid your Wi-Fi bill lately?" and sla._last_line[0] == before, got)
check("model server stuck: the unplug line", "unplug myself" in sla.stall_line(cause="model"))
check("a cause with no line of its own gets a line from the rotation",
      sla.stall_line(cause="hardware")[len(sla.STILL) + 4:] in sla.LINES)

# Ctrl+C on a question (gonk's review of a3114dc, point a): stopped, not answered, so no reply time is counted.
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
with status.calling("answer"):
    time.sleep(L["reply_s"] + L["dot_s"] * 0.2)
status.cancel()
status.output(head=False)                       # the governor's empty print after Ctrl+C
status.end(status.CONSOLE)
check("Ctrl+C before the alarm: nothing in the miss log, not a reply_s miss", misses() == [], misses())
clear()
status.TICKER.out = Tty()
status.begin(status.CONSOLE)
with status.calling("answer"):
    time.sleep(L["alarm_s"] + L["dot_s"])
status.cancel()
status.output(head=False)
status.end(status.CONSOLE)
check("Ctrl+C after the alarm: its closing line says cancelled", pair(misses(), "cancelled"), misses())
clear()
sla.begin(sla.CONSOLE)
sla.call(sla.CONSOLE, "answer")
sla.reply(sla.CONSOLE)
sla.cancel(sla.CONSOLE)                         # too late: the words were already shown
check("a cancel after the first words changes nothing", not sla._turns[sla.CONSOLE]["cancelled"])
sla.end(sla.CONSOLE)

# --- a bad config file never stops ANI ---------------------------------------------------------------------------------
for bad in ("{not json", '{"reply_s": "soon", "alarm_s": -3, "visible_s": true}', "[1, 2]"):
    with open(CONF, "w") as f:
        f.write(bad)
    got = sla.load()
    check("a broken sla.json falls back to the defaults: %s" % bad[:20], got == sla.DEFAULTS, got)
os.remove(CONF)
check("a missing sla.json falls back to the defaults", sla.load() == sla.DEFAULTS)
os.environ["ANI_SLA_LOG"] = os.path.join(T, "no-such-dir", "sla.jsonl")
with open(CONF, "w") as f:
    json.dump({"reply_s": 0.01, "alarm_s": 5}, f)
sla.load()
question(0.2)
check("a miss log that cannot be written does not stop the answer", sla.LOST == 1, sla.LOST)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
