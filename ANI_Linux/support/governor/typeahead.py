"""Keys typed while ANI is answering (Phil's live test 2026-12-27, task 966372da). The terminal used to show each
key in the middle of the answer, and the start of the typed line was lost before the next prompt.

hold() is called when ANI starts working on an answer: from then on the terminal shows no typed key and keeps
every one. release() is called before the next prompt: it puts the terminal back as it was and returns what was
typed. edit() then shows that text after the prompt as the start of the next line: the person can add to it, take
letters away with Backspace, and send it with Enter.

Enter typed while an answer is still coming never sends anything: the person has not seen the whole answer yet, so
the words stay on the prompt line and one more Enter sends them. Ctrl+C is left alone: it stops the answer as before
(and the terminal throws away what was typed before it, as it always did).

Only a real terminal on Linux or a Mac is changed (the governor's console is one, inside its container, on every
system ANI runs on). With anything else as input (a pipe, a test's own input) all three do nothing. restore() puts
the terminal back from any state; it also runs when the program ends, whatever the reason.

The prompt handed back (task 6e92c5f1, slice 4; Phil 2026-12-28 20:1x): when an answer is slow the governor says so
and gives the prompt back while the answer is still on its way. offer() shows the prompt under the stall line and a
thread of its own shows each key as it is typed. A line sent with Enter there waits its turn (queued()): it is asked
when the slow answer has been printed, never mixed into it. above() prints one more line over the open prompt and
draws the prompt and the typed letters again under it. withdraw() takes the prompt off the screen just before the
answer is printed; letters typed and not yet sent start the next prompt line, like any others typed mid-answer.
"""
import atexit
import codecs
import os
import select
import shutil
import sys
import threading
import unicodedata

import safetext

try:
    import termios
except ImportError:             # not a Unix terminal: nothing here changes anything
    termios = None

_saved = None                   # (fd, settings before hold) while keys are being held
_typed = b""                    # bytes read while held and not yet handed out
_open = None                    # the prompt handed back while an answer is on its way: {"prompt", "keys", "stop", "thread"}
_pre = ""                       # letters typed at a handed-back prompt and not sent: the start of the next line
_queue = []                     # lines sent at a handed-back prompt, waiting their turn
EOF = object()                  # Ctrl+D on an empty handed-back prompt: queued like a line, ends the chat in turn
_screen = threading.RLock()     # one writer at a time while a prompt is handed back


def _fd():
    try:
        fd = sys.stdin.fileno()
        return fd if termios and os.isatty(fd) else None
    except (AttributeError, OSError, ValueError):
        return None


def _quiet(fd):
    """Settings with no echo and no line mode, Ctrl+C still working. Returns the settings from before."""
    old = termios.tcgetattr(fd)
    new = termios.tcgetattr(fd)
    new[3] &= ~(termios.ECHO | termios.ECHONL | termios.ICANON)
    new[6][termios.VMIN], new[6][termios.VTIME] = 1, 0
    termios.tcsetattr(fd, termios.TCSANOW, new)     # NOW, not FLUSH: nothing typed is thrown away
    return old


def _waiting(fd):
    got = b""
    while select.select([fd], [], [], 0)[0]:
        more = os.read(fd, 4096)
        if not more:
            break
        got += more
    return got


def hold():
    """From now on typed keys are kept and not shown. Safe to call twice."""
    global _saved, _typed
    fd = _fd()
    if fd is None or _saved is not None:
        return
    try:
        _saved, _typed = (fd, _quiet(fd)), b""
    except (termios.error, OSError, ValueError):
        _saved = None


def restore():
    """The terminal as it was before hold(). Safe at any time, any number of times."""
    global _saved
    if _saved is None:
        return
    _close()
    fd, old = _saved
    try:
        try:
            _keep(_waiting(fd))                     # read first: back in line mode these would be sent as a line
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, old)
    except (termios.error, OSError, ValueError):
        pass
    _saved = None


def _keep(data):
    global _typed
    _typed += data


def text(data):
    """What the person meant to type, from the bytes of their keys: Backspace takes a letter away, Ctrl+U the lot,
    Enter and Tab become a space (nothing is sent for them), arrow keys and other control keys are dropped."""
    s = safetext._SEQ.sub("", data.decode("utf-8", "ignore").replace("\r", "\n"))
    out = []
    for ch in s:
        if ch in "\x7f\x08":
            del out[-1:]
        elif ch == "\x15":
            del out[:]
        elif ch in "\n\t":
            out.append(" ")
        elif ch >= " " and not "\x7f" <= ch <= "\x9f":
            out.append(ch)
    s = "".join(out).lstrip(" ")
    return s.rstrip(" ") if s.endswith(" ") and data.rstrip(b" ")[-1:] in (b"\r", b"\n") else s


def release():
    """Ends hold(). Returns what was typed meanwhile, as the start of the next line ("" when nothing was)."""
    global _typed, _pre
    if _saved is None:
        return ""
    restore()
    data, _typed = _typed, b""
    pre, _pre = _pre, ""
    return text(pre.encode("utf-8") + data)


def _wide(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


class _Keys:
    """One line as it is typed: the letters so far, and what each key does to them. feed() takes the bytes of the
    keys and gives back what happened, in order: ("put", letter), ("cut", letters taken away), ("enter", the line)
    or ("eof",) for Ctrl+D on an empty line."""

    def __init__(self, start=""):
        self.buf, self.dec, self.esc = list(start), codecs.getincrementaldecoder("utf-8")("ignore"), 0

    def feed(self, data):
        for ch in self.dec.decode(data):
            buf = self.buf
            if self.esc:                            # inside an arrow key or the like: dropped up to its last byte
                self.esc = 0 if (self.esc == 2 and "@" <= ch <= "~") or (self.esc == 1 and ch not in "[O") else 2
                continue
            if ch in "\r\n":
                line, self.buf = "".join(buf), []
                yield ("enter", line)
                continue
            if ch in "\x7f\x08":                # Backspace
                cut = buf[-1:]
            elif ch == "\x15":                  # Ctrl+U: the whole line
                cut = buf[:]
            elif ch == "\x17":                  # Ctrl+W: the last word
                n = len("".join(buf).rstrip(" "))
                n = "".join(buf).rfind(" ", 0, n) + 1
                cut = buf[n:]
            elif ch == "\x04":                  # Ctrl+D
                if not buf:
                    yield ("eof",)
                continue
            elif ch == "\x1b":
                self.esc = 1
                continue
            elif ch == "\t":
                ch, cut = " ", None
            elif ch < " " or "\x7f" <= ch <= "\x9f":
                continue
            else:
                cut = None
            if cut is None:
                buf.append(ch)
                yield ("put", ch)
            else:
                del buf[len(buf) - len(cut):]
                yield ("cut", cut)


def _show(out, event):
    if event[0] == "put":
        out.write(event[1])
    elif event[0] == "cut":
        for c in reversed(event[1]):
            out.write("\b \b" * _wide(c))


def edit(prompt, start=""):
    """Shows prompt and start, lets the person finish the line, returns it without the Enter. EOFError when the
    input ends or Ctrl+D is typed on an empty line, KeyboardInterrupt on Ctrl+C: the same as input()."""
    fd = _fd()
    if fd is None:
        return input(prompt)
    out = sys.stdout
    out.write(prompt + start)
    out.flush()
    keys = _Keys(start)
    old = _quiet(fd)
    try:
        while True:
            data = os.read(fd, 1024)
            if not data:
                raise EOFError
            for event in keys.feed(data):
                if event[0] == "enter":
                    out.write("\n")
                    out.flush()
                    return event[1]
                if event[0] == "eof":
                    raise EOFError
                _show(out, event)
            out.flush()
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSANOW, old)
        except (termios.error, OSError, ValueError):
            pass


# --- the prompt handed back while an answer is still on its way (task 6e92c5f1, slice 4) ----------------------------
def _erase(out, shown):
    """Takes the open prompt line off the screen, however many rows it has wrapped onto."""
    try:
        cols = shutil.get_terminal_size().columns
    except (OSError, ValueError):
        cols = 0
    rows = (sum(_wide(c) for c in shown) - 1) // cols if cols > 0 and shown else 0
    out.write(("\x1b[%dA\r\x1b[J" % rows) if rows > 0 else "\r\x1b[K")


def offer(prompt="> "):
    """Hands the prompt back while keys are held: it is shown now, with anything typed so far after it, and from
    here every key is shown as it is typed. False (and nothing done) when keys are not being held, so on anything
    but a real terminal, or when a prompt is already open."""
    global _open, _typed, _pre
    if _saved is None or _open is not None:
        return False
    fd = _saved[0]
    try:
        _keep(_waiting(fd))
    except (OSError, ValueError):
        pass
    start, _typed, _pre = text(_pre.encode("utf-8") + _typed), b"", ""
    o = {"prompt": prompt, "keys": _Keys(start), "stop": threading.Event(), "fd": fd}
    with _screen:
        try:
            sys.stdout.write(prompt + start)
            sys.stdout.flush()
        except (OSError, ValueError):
            return False
        _open = o
    o["thread"] = threading.Thread(target=_read, args=(o,), name="ani-prompt", daemon=True)
    o["thread"].start()
    return True


def _read(o):
    """The open prompt's own thread: shows each key, keeps the line, and queues it at Enter."""
    while not o["stop"].is_set():
        try:
            if not select.select([o["fd"]], [], [], 0.05)[0]:
                continue
            data = os.read(o["fd"], 1024)
        except (OSError, ValueError):
            return
        if not data:
            return
        with _screen:
            if o["stop"].is_set() or _open is not o:    # the prompt was withdrawn while these keys waited for the
                _keep(data)                             # screen: not shown, they start the next line like any others
                return                                  # typed mid-answer (gonk's review of a3114dc)
            out = sys.stdout
            try:
                for event in o["keys"].feed(data):
                    if event[0] == "eof":               # Ctrl+D on an empty line: the chat ends once the answer
                        _queue.append(EOF)              # is shown, as at a normal prompt (gonk's review, point b)
                        out.flush()
                        return
                    if event[0] == "enter":
                        if event[1].strip():            # an empty Enter sends nothing
                            _queue.append(event[1].strip())
                            out.write("\n" + o["prompt"])
                        else:
                            o["keys"].buf = list(event[1])
                    else:
                        _show(out, event)
                out.flush()
            except (OSError, ValueError):
                return


def _close():
    """Stops the open prompt's thread. Returns what was on its line, or None when no prompt was open. Never call it
    with _screen held: the thread may be waiting for the screen with a key in hand, and the join would wait it out."""
    global _open, _pre
    o = _open
    if o is None:
        return None
    o["stop"].set()
    if o.get("thread") is not None and o["thread"] is not threading.current_thread():
        o["thread"].join(2.0)
    with _screen:
        _open = None
        line = "".join(o["keys"].buf)
        _pre = line
    return o["prompt"] + line


def withdraw():
    """Takes the handed-back prompt off the screen: the answer is about to be printed. None when no prompt was open.
    Else {"typed": whether the person typed or sent anything at it}. Letters typed and not sent are kept: they start
    the next prompt line (release())."""
    shown = _close()                                # first, and outside _screen: see _close()
    if shown is None:
        return None
    with _screen:
        try:
            _erase(sys.stdout, shown)
            sys.stdout.flush()
        except (OSError, ValueError):
            pass
        return {"typed": bool(_pre.strip() or _queue)}


def above(line):
    """Prints one line over the open prompt and draws the prompt, with its typed letters, again under it. False (and
    nothing printed) when no prompt is open."""
    with _screen:
        o = _open
        if o is None:
            return False
        shown = o["prompt"] + "".join(o["keys"].buf)
        try:
            _erase(sys.stdout, shown)
            sys.stdout.write(line + "\n" + shown)
            sys.stdout.flush()
        except (OSError, ValueError):
            pass
        return True


def is_open():
    return _open is not None


def queued():
    """The next line sent at a handed-back prompt, or None. Each is handed out once, in the order it was sent.
    EOFError when Ctrl+D was typed there on an empty line: the same as input()."""
    with _screen:
        line = _queue.pop(0) if _queue else None
    if line is EOF:
        raise EOFError
    return line


atexit.register(restore)
