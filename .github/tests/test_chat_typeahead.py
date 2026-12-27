#!/usr/bin/env python3
"""The Mac and Windows chat program (ani_chat.py) and keys typed while an answer is coming (task 2550de7c; the same
rule as the Linux governor's typeahead.py, task 966372da): the answer stays clean, the typed words arrive whole on
the next prompt line, and the terminal is always put back. The real chat loop runs on a pseudo-terminal, as it does
inside the chat container, with a slow stand-in for the model. No model, no Podman, no memory.
The chat program runs inside a Linux container on every system, so this needs a Unix terminal: on Windows itself
only the text checks (8) run.
    python3 .github/tests/test_chat_typeahead.py
"""
import json
import os
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SUPPORT = os.path.join(ROOT, "ANI_Mac", "support")
PIECES = ["A large", " language", " model", " is a", " type", " of AI", " that's", " trained", " on", " a lot",
          " of text", " in many", " languages."]
ANSWER = "".join(PIECES)
STEP = 0.06                     # seconds between two pieces of the stand-in answer


def child():
    """The chat window's side: the real chat loop, the real terminal code, a slow stand-in for the model."""
    import termios
    t = os.environ["ANI_TEST_DIR"]
    os.environ.update(ANI_MEMORY_DIR=os.path.join(t, "no-memory"), ANI_KEY_FILE=os.path.join(t, "nokey"),
                      ANI_WANTED_FILE=os.path.join(t, "wanted.jsonl"))
    sys.path.insert(0, SUPPORT)
    import ani_chat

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

    ani_chat.ask = slow_ask
    ani_chat.restated = lambda line, prev="": "none()"
    def attrs():
        # macOS/BSD set PENDIN (a kernel status bit, not a setting) when ICANON is
        # switched back on with typed input still queued; the restore is still right.
        a = termios.tcgetattr(0)
        a[3] &= ~getattr(termios, "PENDIN", 0)
        return a

    before = attrs()
    try:
        rc = ani_chat.chat(ani_chat.Memory())
    except RuntimeError:
        rc = "crash"
    with open(os.path.join(t, "result"), "w") as f:
        json.dump({"rc": rc, "restored": attrs() == before}, f)
    os._exit(0)


if len(sys.argv) > 1 and sys.argv[1] == "child":
    child()

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


# 8. What counts as typed text (any system).
sys.path.insert(0, SUPPORT)
os.environ.setdefault("ANI_MEMORY_DIR", os.path.join(tempfile.mkdtemp(), "no-memory"))
import ani_chat as c  # noqa: E402

for keys, want in ((b"what is my name", "what is my name"), (b"abc\r", "abc"), (b"ab\x7fc", "ac"),
                   (b"\x1b[A\x1b[Dhi\x04", "hi"), (b"wrong\x15yes", "yes"), ("hé ".encode(), "hé "),
                   (b"one\rtwo\r", "one two"), (b"\r\r", "")):
    check("8: %r" % keys, c.typed_text(keys) == want, c.typed_text(keys))

# The three copies of the chat program stay the same file.
copies = [open(os.path.join(ROOT, d, "support", "ani_chat.py"), "rb").read().replace(b"\r\n", b"\n")
          for d in ("ANI_Mac", "ANI_Windows", "ANI_Linux")]
check("the Mac, Windows and Linux copies of ani_chat.py are the same", copies[0] == copies[1] == copies[2])

try:
    import pty
    import select
    import termios
except ImportError:
    pty = None

if pty is None:
    print("(no Unix terminal here: the pseudo-terminal checks 1 to 7 run on Linux and macOS)")
    print("\n%d passed, %d failed" % (passed, failed))
    sys.exit(1 if failed else 0)


class Window:
    """A chat window on a pseudo-terminal: what it shows, and keys typed into it."""

    def __init__(self):
        self.dir = tempfile.mkdtemp()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ["ANI_TEST_DIR"] = self.dir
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
r, wr = os.pipe()
real = sys.stdin
sys.stdin = os.fdopen(r)
try:
    c.hold()
    check("7: a pipe is left alone", c._held_tty is None and c.release() == "")
finally:
    sys.stdin.close()
    os.close(wr)
    sys.stdin = real

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
