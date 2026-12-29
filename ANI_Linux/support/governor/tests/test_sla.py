#!/usr/bin/env python3
"""ANI's time limits and the miss log (task 6e92c5f1, slice 1; Phil 2026-12-28: 1 s something visible, 5 s the reply
starts, 10 s alarm, all config values that the tests read). The limits come from sla.json; a question that waits past
one gets one line in sla.jsonl, never with what the person typed. Measured only: no stall lines yet. No model, no Podman.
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
# Short limits so the suite is fast. Every wait below is worked out from these; no test holds a number of its own.
with open(CONF, "w") as f:
    json.dump({"visible_s": 0.15, "reply_s": 0.3, "alarm_s": 0.6, "dot_s": 0.05, "next_line_s": 0.5, "give_up_s": 2}, f)
os.environ.update(ANI_SLA=CONF, ANI_SLA_LOG=MISSES, ANI_LOG=os.path.join(T, "gov.log"))
os.environ.pop("ANI_TICKER", None)
sys.path.insert(0, GOV)
import sla  # noqa: E402
import status  # noqa: E402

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
with open(os.path.join(GOV, "Containerfile")) as f:
    cf = f.read()
check("sla.py and sla.json are in the image", " sla.py " in cf and " sla.json " in cf)
check("the test limits were read from the file ANI_SLA names", L["reply_s"] == 0.3 and L["alarm_s"] == 0.6, L)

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
check("past the alarm: one miss, for alarm_s", len(m) == 1 and m[0]["limit"] == "alarm_s", m)
with open(MISSES) as f:
    text = f.read()
check("the miss log never holds the question", "zebra" not in text and "password" not in text, text)
check("a miss line has only the known keys",
      set(m[0]) == {"t", "limit", "limit_s", "waited_s", "stage", "where", "causes"}, sorted(m[0]))

# --- 4. no stall text of any kind in this slice ------------------------------------------------------------------------
clear()
out = question(L["alarm_s"] * 1.2)
check("nothing but the elapsed-time line is drawn", "Still thinking" not in out and "Answering..." in out, out)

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
time.sleep(L["visible_s"] * 1.5)                # something slow before the first model call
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

# --- a phone's question ------------------------------------------------------------------------------------------------
clear()
status.begin("phone-1", owner="u1")
with status.calling("answer"):
    time.sleep((L["reply_s"] + L["alarm_s"]) / 2)
    status.token()
    time.sleep(L["alarm_s"])                    # the rest of the answer streams for a long time
    status.token()
status.end("phone-1")
m = misses()
check("a phone's question is timed to the answer's first piece",
      len(m) == 1 and m[0]["limit"] == "reply_s" and m[0]["where"] == "api", m)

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
question(0.05)
check("a miss log that cannot be written does not stop the answer", sla.LOST == 1, sla.LOST)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
