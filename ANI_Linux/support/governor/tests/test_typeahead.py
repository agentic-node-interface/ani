#!/usr/bin/env python3
"""Keys typed while an answer is coming (Phil's live test 2026-12-27, task 966372da): the answer stays clean, the
typed words arrive whole on the next prompt line, and the terminal is always put back. The chat loop runs on a
pseudo-terminal here, as it does in ANI's window, with a slow stand-in for the model. No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_typeahead.py
"""
import json
import os
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
PIECES = ["A large", " language", " model", " is a", " type", " of AI", " that's", " trained", " on", " a lot",
          " of text", " in many", " languages."]
ANSWER = "".join(PIECES)
STEP = 0.06                     # seconds between two pieces of the stand-in answer


def child():
    """The chat window's side: the real chat loop, the real terminal code, a slow stand-in for the model."""
    import termios
    t = os.environ["ANI_TEST_DIR"]
    mem = os.path.join(t, "memory")
    os.makedirs(mem, exist_ok=True)
    os.environ.update(ANI_MEMORY_DIR=mem, ANI_KEY_FILE=os.path.join(t, "nokey"), ANI_LOG=os.path.join(t, "gov.log"),
                      ANI_EVENTS_FILE=os.path.join(t, "events.jsonl"), ANI_USERS=os.path.join(mem, "users.json"))
    sys.path.insert(0, GOV)
    import governor

    def slow_ask(messages, **kw):
        asked = messages[-1]["content"]
        with open(os.path.join(t, "asked"), "a") as f:
            f.write(json.dumps(asked) + "\n")
        for i, piece in enumerate(PIECES):
            if "crash" in asked and i == 6:
                raise RuntimeError("stand-in crash")
            sys.stdout.write(piece)
            sys.stdout.flush()
            time.sleep(STEP * (4 if "long" in asked else 1))
        return ANSWER

    governor.ask = slow_ask
    g = governor.Governor(manifest={"version": "test"}, caps={n: (False, "off") for n in ("internet", "files", "computer")})
    g.gate = lambda line, **kw: (None, "en")
    g.tool_result = lambda line, pick=None: ""
    pendin = getattr(termios, "PENDIN", 0)          # macOS: the kernel sets it on going back to line mode with keys queued

    def attrs():
        a = termios.tcgetattr(0)
        a[3] &= ~pendin
        return a

    before = attrs()
    try:
        rc = governor.chat(g)
    except RuntimeError:
        rc = "crash"
    with open(os.path.join(t, "result"), "w") as f:
        json.dump({"rc": rc, "restored": attrs() == before}, f)
    os._exit(0)


if len(sys.argv) > 1 and sys.argv[1] == "child":
    child()

import pty  # noqa: E402
import select  # noqa: E402
import termios  # noqa: E402

passed = failed = 0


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

    def __init__(self):
        self.dir = tempfile.mkdtemp()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ["ANI_TEST_DIR"] = self.dir
            os.environ.pop("ANI_RESTART_OUT", None)
            os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), "child"])
        self.seen = ""

    def until(self, mark, wait=10.0):
        """Everything shown up to and including mark (new lines as \\n). What follows it stays for the next call."""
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

    def flags(self):
        return termios.tcgetattr(self.fd)[3]

    def asked(self):
        try:
            with open(os.path.join(self.dir, "asked")) as f:
                return [json.loads(x) for x in f]
        except OSError:
            return []

    def result(self, wait=10.0):
        end = time.time() + wait
        path = os.path.join(self.dir, "result")
        while time.time() < end:
            try:
                with open(path) as f:
                    got = json.load(f)
                os.waitpid(self.pid, 0)
                return got
            except (OSError, ValueError):
                self.until("\x00never", 0.1)        # keep reading, so the window is never blocked on a full pipe
        return None


def echo(flags):
    return bool(flags & termios.ECHO) and bool(flags & termios.ICANON)


# 1. Phil's case: a question typed while the answer is still coming.
w = Window()
start = w.until("\n> ")
check("1: the chat opens with its prompt", start.endswith("\n> "), start)
first = w.flags()
check("1: at the prompt the terminal shows typed keys", echo(first), first)
w.keys("tell me\n", 0)
w.until(PIECES[0])
check("1: while ANI answers, the terminal shows no typed key", not w.flags() & termios.ECHO, w.flags())
w.keys("what is my name")
out = PIECES[0] + w.until("\n> ")
check("1: the answer has no typed letter in it", out == ANSWER + "\n\n> ", out)
line = w.until("what is my name", 3)
check("1: the typed words are whole on the next prompt line", line == "what is my name", line)
check("1: nothing was sent yet", w.asked() == ["tell me"], w.asked())

# 2. The words on the prompt line can be changed, and Enter sends them.
w.keys("\x7f\x7f\x7f\x7fage\n")
w.until(PIECES[0])
check("2: Backspace and more letters work on that line", w.asked() == ["tell me", "what is my age"], w.asked())

# 3. Enter typed while the answer is coming sends nothing: the words wait on the prompt line.
w.keys("abc\r")
out = PIECES[0] + w.until("\n> ")
check("3: the answer is clean again", out == ANSWER + "\n\n> ", out)
line = w.until("abc", 3)
time.sleep(STEP * len(PIECES) / 2)
check("3: Enter in the middle of an answer sent nothing", line == "abc" and len(w.asked()) == 2, (line, w.asked()))
w.keys("\n")
out = w.until("\n> ")
check("3: one more Enter sends the words", w.asked()[-1] == "abc" and len(w.asked()) == 3 and ANSWER in out,
      (w.asked(), out))
check("3: with nothing typed meanwhile, the terminal is as at the start", w.flags() == first, (w.flags(), first))

# 4. Ctrl+C stops the answer as before, and the terminal is put back.
w.keys("a long one\n", 0)
w.until(PIECES[1])
w.keys("zz\x03")
out = w.until("\n> ")
check("4: Ctrl+C stops the answer and the prompt is back", ANSWER not in out and "z" not in out and out.endswith("\n> "), out)
check("4: after Ctrl+C the terminal shows typed keys again", w.flags() == first, (w.flags(), first))
w.keys("after\n", 0)
w.until(PIECES[-1])
check("4: the next line arrives as typed", w.asked()[-1] == "after", w.asked())
w.until("\n> ")

# 5. A crash in the middle of an answer, with keys typed: the terminal is still put back.
w.keys("crash now\n", 0)
w.until(PIECES[0])
w.keys("q")
got = w.result()
check("5: after a crash the terminal is as it was", got == {"rc": "crash", "restored": True}, got)

# 6. Leaving with /exit, typed while an answer was coming and then sent.
w = Window()
w.until("\n> ")
w.keys("hello\n", 0)
w.until(PIECES[0])
w.keys("/exit")
w.until("\n> /exit")
w.keys("\n")
got = w.result()
check("6: /exit typed during an answer leaves the chat after Enter", got == {"rc": 0, "restored": True}, got)
check("6: it was never sent to the model", w.asked() == ["hello"], w.asked())

# 7. Input that is not a terminal (a pipe, a test's own input): nothing is changed and nothing is held.
sys.path.insert(0, GOV)
import typeahead  # noqa: E402
r, wr = os.pipe()
real = sys.stdin
sys.stdin = os.fdopen(r)
try:
    typeahead.hold()
    check("7: a pipe is left alone", typeahead._saved is None and typeahead.release() == "")
finally:
    sys.stdin.close()
    os.close(wr)
    sys.stdin = real

# 8. What counts as typed text.
for keys, want in ((b"what is my name", "what is my name"), (b"abc\r", "abc"), (b"ab\x7fc", "ac"),
                   (b"\x1b[A\x1b[Dhi\x04", "hi"), (b"wrong\x15yes", "yes"), ("hé ".encode(), "hé "),
                   (b"one\rtwo\r", "one two"), (b"\r\r", "")):
    check("8: %r" % keys, typeahead.text(keys) == want, typeahead.text(keys))

# 9. A key that lands just as the handed-back prompt is withdrawn (gonk's review of a3114dc, task 6e92c5f1): the
# reader has the key in hand and is waiting for the screen. withdraw() must not wait on it, the key must not be shown
# after the prompt is gone (it would land in the answer), and it must start the next line with the others.
import io
import threading
rd, wr = os.pipe()
real_out, sys.stdout = sys.stdout, io.StringIO()
real_lock = typeahead._screen
typeahead._saved, typeahead._typed, typeahead._pre = (rd, None), b"", ""
try:
    opened = typeahead.offer("> ")
    os.write(wr, b"ab")
    end = time.time() + 2
    while "ab" not in sys.stdout.getvalue() and time.time() < end:
        time.sleep(0.01)

    class Gated:
        """The screen lock, with the reader made to stand in front of it, key in hand, until the gate opens."""
        def __init__(self, lock):
            self.lock, self.armed, self.there, self.gate = lock, False, threading.Event(), threading.Event()

        def __enter__(self):
            if self.armed and threading.current_thread().name == "ani-prompt":
                self.there.set()
                self.gate.wait(5)
            return self.lock.__enter__()

        def __exit__(self, *a):
            return self.lock.__exit__(*a)

    typeahead._screen = gated = Gated(real_lock)
    gated.armed = True
    os.write(wr, b"c\r")
    arrived = gated.there.wait(2)                   # the reader has read the key and wants the screen
    threading.Timer(0.1, gated.gate.set).start()    # it gets to the lock just after withdraw() has begun
    t0 = time.time()
    got = typeahead.withdraw()
    took = time.time() - t0
    at = len(sys.stdout.getvalue())
    time.sleep(0.3)
    after = sys.stdout.getvalue()[at:]
    line = typeahead.text(typeahead._pre.encode("utf-8") + typeahead._typed)
finally:
    typeahead._close()
    typeahead._screen = real_lock
    typeahead._saved, typeahead._typed, typeahead._pre = None, b"", ""
    del typeahead._queue[:]
    sys.stdout = real_out
    os.close(rd)
    os.close(wr)
check("9: the prompt was handed back on a pipe", opened is True, opened)
check("9: the reader was holding the key when the prompt was withdrawn", arrived is True, arrived)
check("9: withdraw does not wait out the reader", took < 1.0, took)
check("9: nothing is written after the prompt is gone", after == "", after)
check("9: the late key starts the next line with the others, and its Enter sends nothing", line == "abc", line)
check("9: withdraw says something was typed", got == {"typed": True}, got)

# 10. Ctrl+D on an empty handed-back prompt (gonk's review of a3114dc, point b): not dropped. It waits its turn
# behind any line sent before it, and queued() then raises EOFError, the same as input() at a normal prompt.
rd, wr = os.pipe()
real_out, sys.stdout = sys.stdout, io.StringIO()
typeahead._saved, typeahead._typed, typeahead._pre = (rd, None), b"", ""
try:
    opened = typeahead.offer("> ")
    os.write(wr, b"next one\r\x04")
    end = time.time() + 2
    while len(typeahead._queue) < 2 and time.time() < end:
        time.sleep(0.01)
    typeahead.withdraw()
    first = typeahead.queued()
    try:
        typeahead.queued()
        ended = False
    except EOFError:
        ended = True
    after = typeahead.queued()
finally:
    typeahead._close()
    typeahead._saved, typeahead._typed, typeahead._pre = None, b"", ""
    del typeahead._queue[:]
    sys.stdout = real_out
    os.close(rd)
    os.close(wr)
check("10: the prompt was handed back on a pipe", opened is True, opened)
check("10: the line sent before Ctrl+D is asked first", first == "next one", first)
check("10: Ctrl+D there ends the chat (EOFError), it is not dropped", ended is True, ended)
check("10: nothing is left queued after it", after is None, after)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
