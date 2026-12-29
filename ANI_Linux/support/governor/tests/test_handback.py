#!/usr/bin/env python3
"""The prompt handed back while a slow answer is still on its way (task 6e92c5f1, slice 4; Phil 2026-12-28 20:1x,
GOVERNOR-DESIGN.md "Time limits and the 10 s watcher", test cases 3, 8 and 11). The real chat loop runs on a
pseudo-terminal, as in ANI's window, with a stand-in for the model that waits before its first words. The limits
come from a test sla.json; no wait below holds a number of its own. No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_handback.py
"""
import json
import os
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
LIMITS = {"visible_s": 0.4, "reply_s": 0.5, "alarm_s": 1.0, "dot_s": 0.15, "next_line_s": 1.2, "give_up_s": 30,
          "cause_check_s": 0.2}
FIRST = LIMITS["alarm_s"] + 3 * LIMITS["dot_s"]         # when the first stall line is due
SLOW = FIRST + 2.0                                      # a slow answer's wait before its first words
PIECES = ["Paris", " is the", " capital", " of France."]
ANSWER = "".join(PIECES)


def child():
    """The chat window's side: the real chat loop and terminal code, a stand-in model that is slow when asked to be."""
    t = os.environ["ANI_TEST_DIR"]
    mem = os.path.join(t, "memory")
    os.makedirs(mem, exist_ok=True)
    with open(os.path.join(t, "sla.json"), "w") as f:
        json.dump(LIMITS, f)
    os.environ.update(ANI_MEMORY_DIR=mem, ANI_KEY_FILE=os.path.join(t, "nokey"), ANI_LOG=os.path.join(t, "gov.log"),
                      ANI_EVENTS_FILE=os.path.join(t, "events.jsonl"), ANI_USERS=os.path.join(mem, "users.json"),
                      ANI_SLA=os.path.join(t, "sla.json"), ANI_SLA_LOG=os.path.join(t, "sla.jsonl"))
    sys.path.insert(0, GOV)
    import governor
    import sla
    import status
    sla.cause_check = lambda **want: []

    def slow_ask(messages, show=True, **kw):
        asked = messages[-1]["content"]
        with open(os.path.join(t, "asked"), "a") as f:
            f.write(json.dumps(asked) + "\n")
        said = []
        with status.calling("answer"):
            time.sleep(SLOW * (3 if "very slow" in asked else 1) if "slow" in asked else 0.05)
            for piece in PIECES:
                if show:
                    head = status.shown()
                    sys.stdout.write(head + piece)
                    sys.stdout.flush()
                said.append(piece)
                time.sleep(0.03)
        return "".join(said)

    governor.ask = slow_ask
    g = governor.Governor(manifest={"version": "test"}, caps={n: (False, "off") for n in ("internet", "files", "computer")})

    def gate(line, **kw):
        if "fixed" in line:                         # a slow check by the model, then the governor's own fixed answer
            with status.calling("intent"):
                time.sleep(SLOW)
            return "That is a fixed answer.", "en"
        return None, "en"

    g.gate = gate
    g.tool_result = lambda line, pick=None: ""
    rc = governor.chat(g)
    with open(os.path.join(t, "result"), "w") as f:
        json.dump({"rc": rc}, f)
    os._exit(0)


if len(sys.argv) > 1 and sys.argv[1] == "child":
    child()

import pty  # noqa: E402
import select  # noqa: E402
import termios  # noqa: E402

sys.path.insert(0, GOV)
import sla  # noqa: E402

passed = failed = 0
STALLS = [sla.STILL + "... " + x for x in sla.LINES]


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


class Window:
    """A chat window on a pseudo-terminal: what it shows, and keys typed into it."""

    def __init__(self, **env):
        self.dir = tempfile.mkdtemp()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ["ANI_TEST_DIR"] = self.dir
            os.environ.pop("ANI_RESTART_OUT", None)
            os.environ.pop("ANI_TICKER", None)
            os.environ.update(env)
            os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), "child"])
        self.seen = ""

    def until(self, mark, wait=10.0):
        end = time.time() + wait
        while mark not in self.seen:
            left = end - time.time()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                break
            try:
                got = os.read(self.fd, 4096)
            except OSError:
                break
            if not got:
                break
            self.seen += got.decode("utf-8", "replace").replace("\r\n", "\n")
        cut = self.seen.find(mark)
        cut = len(self.seen) if cut < 0 else cut + len(mark)
        out, self.seen = self.seen[:cut], self.seen[cut:]
        return out

    def keys(self, text, gap=0.02):
        for ch in text:
            os.write(self.fd, ch.encode())
            time.sleep(gap)

    def echo(self):
        return bool(termios.tcgetattr(self.fd)[3] & termios.ECHO)

    def asked(self):
        try:
            with open(os.path.join(self.dir, "asked")) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def misses(self):
        try:
            with open(os.path.join(self.dir, "sla.jsonl")) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def result(self, wait=10.0):
        end = time.time() + wait
        while time.time() < end:
            try:
                with open(os.path.join(self.dir, "result")) as f:
                    got = json.load(f)
                os.waitpid(self.pid, 0)
                return got
            except (OSError, ValueError):
                self.until("\x00never", 0.1)
        return None


def screen(text):
    """What is left on the screen of `text`: each line as it stands after its last erase."""
    rows = []
    for row in text.split("\n"):
        row = row.split("\r")[-1].replace("\x1b[K", "")
        out = []
        for ch in row:
            if ch == "\b":
                del out[-1:]
            else:
                out.append(ch)
        rows.append("".join(out))
    return rows


def stall_in(text):
    return [x for x in screen(text) if x in STALLS]


# 1. A fast answer: no stall line, no handed-back prompt, no "ani> " (test case 4).
w = Window()
w.until("\n> ")
w.keys("quick one\n", 0)
out = w.until("\n> ")
check("1: a fast answer is printed as before, with no stall text and no ani>",
      ANSWER in out and sla.STILL not in out and "ani>" not in out, out)

# 2. A slow answer, nothing typed: stall line, the prompt back, then the answer under its own ani> (test case 3).
t0 = time.time()
w.keys("a slow one\n", 0)
out = w.until("\n> ", FIRST + 3)
at = time.time() - t0
check("2: past the alarm a stall line is printed, on a line of its own", len(stall_in(out)) == 1, screen(out))
check("2: and the prompt is back under it, while the answer is still on its way",
      out.endswith("\n> ") and ANSWER not in out and FIRST <= at < SLOW, (at, out))
check("2: no stall text came before the alarm", at >= LIMITS["alarm_s"], at)
out = w.until("\n\n> ", SLOW + 3)
rows = screen(out)
check("2: the late answer is printed under its own ani>, the handed-back prompt gone",
      "ani> " + ANSWER in rows and rows.count("> ") == 1 and rows[-1] == "> ", rows)
check("2: nothing typed meanwhile: no question quoted", "about" not in out, out)
m = w.misses()
check("2: the miss log has the alarm and its closing line, without the question",
      [x["limit"] for x in m] == ["alarm_s", "alarm_s"] and m[1].get("end") == "answered" and "slow" not in json.dumps(m), m)
check("2: at the new prompt the terminal shows typed keys again", w.echo())

# 3. Typing at the handed-back prompt: the letters are shown, kept, and start the next prompt line.
w.keys("another slow one\n", 0)
w.until("\n> ", FIRST + 3)
w.keys("abcd\x7f")
shown = w.until("abcd\b \b", 3)
check("3: letters typed at the handed-back prompt are shown as typed", shown.endswith("abcd\b \b"), shown)
out = w.until("\n\n> ", SLOW + 3)
rows = screen(out)
check("3: the late answer quotes the question in a few words, and no typed letter is in it",
      'ani> (about "another slow one")' in rows and ANSWER in rows and not any("abc" in x for x in rows), rows)
line = w.until("abc", 3)
check("3: the typed letters are on the next prompt line", line == "abc", line)
check("3: nothing was sent by itself", w.asked()[-1] == "another slow one", w.asked())
w.keys("\x15")

# 4. A line sent at the handed-back prompt is asked after the slow answer, in order, not mixed in (test case 8).
w.until("\x00never", 0.2)
w.keys("slow again, a long question with more than six words in it\n", 0)
w.until("\n> ", FIRST + 3)
w.keys("quick second\n")
w.until("quick second\n> ", 3)
n = len(w.asked())
out = w.until("\n\n> quick second\n", SLOW + 3)
rows = screen(out)
check("4: the slow answer comes first, whole, with its question quoted in six words",
      'ani> (about "slow again, a long question with...")' in rows and ANSWER in rows, rows)
check("4: the second line was not asked before the first answer was printed", n == len(w.asked()) or ANSWER in out, (n, w.asked()))
out = w.until("\n\n> ", 5)
check("4: then the line sent meanwhile is shown and answered, with no ani> of its own",
      ANSWER in out and "ani>" not in out, out)
check("4: both were asked, in order",
      w.asked()[-2:] == ["slow again, a long question with more than six words in it", "quick second"], w.asked())

# 5. A second stall line while the prompt is open goes above it; the typed letters stay on the prompt line.
w.keys("a very slow one\n", 0)
w.until("\n> ", FIRST + 3)
w.keys("xy")
out = w.until("\n> xy", LIMITS["next_line_s"] + 3)
got = stall_in("> xy" + out)
check("5: the next stall line is printed above the open prompt, which is drawn again with its letters",
      len(got) == 1 and out.endswith("\n> xy"), (got, out))
w.keys("\x03")
out = w.until("\n> ", 5)
check("5: Ctrl+C stops the slow answer: the prompt comes back with no ani> and no answer",
      "ani>" not in out and ANSWER not in out, out)
line = w.until("xy", 3)
check("5: the letters typed before Ctrl+C at the handed-back prompt are on the new prompt line", line == "xy", line)
w.keys("\x15ok\n")
out = w.until("\n\n> ", 5)
check("5: and the next line is asked as typed", w.asked()[-1] == "ok" and ANSWER in out, (w.asked(), out))
check("5: after it the terminal shows typed keys again", w.echo())

# 6. A slow check by the model and then the governor's own fixed answer: it too goes under ani>.
w.until("\x00never", 0.2)
w.keys("fixed please\n", 0)
w.until("\n> ", FIRST + 3)
out = w.until("\n\n> ", SLOW + 3)
check("6: a fixed answer after a slow check is printed under ani>, with no empty ani> line",
      "ani> That is a fixed answer." in screen(out), screen(out))

# 7. Leaving: /exit sent at a handed-back prompt leaves after the slow answer.
w.keys("slow last\n", 0)
w.until("\n> ", FIRST + 3)
w.keys("/exit\n")
got = w.result(SLOW + 5)
check("7: /exit sent at the handed-back prompt leaves the chat after the answer", got == {"rc": 0}, got)
check("7: it was never sent to the model", w.asked()[-1] == "slow last", w.asked())

# 8. ANI_TICKER=0: no stall line, no handed-back prompt; the miss is still logged (test case 11).
w = Window(ANI_TICKER="0")
w.until("\n> ")
w.keys("a slow one\n", 0)
out = w.until("\n\n> ", SLOW + 5)
check("8: ANI_TICKER=0: the answer comes as before, no stall line, no ani>",
      ANSWER in out and sla.STILL not in out and "ani>" not in out, out)
check("8: the alarm is still in the miss log", [x["limit"] for x in w.misses()] == ["alarm_s", "alarm_s"], w.misses())

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
