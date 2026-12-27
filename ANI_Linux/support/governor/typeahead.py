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
"""
import atexit
import codecs
import os
import select
import sys
import unicodedata

import safetext

try:
    import termios
except ImportError:             # not a Unix terminal: nothing here changes anything
    termios = None

_saved = None                   # (fd, settings before hold) while keys are being held
_typed = b""                    # bytes read while held and not yet handed out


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
    global _typed
    if _saved is None:
        return ""
    restore()
    data, _typed = _typed, b""
    return text(data)


def _wide(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def edit(prompt, start=""):
    """Shows prompt and start, lets the person finish the line, returns it without the Enter. EOFError when the
    input ends or Ctrl+D is typed on an empty line, KeyboardInterrupt on Ctrl+C: the same as input()."""
    fd = _fd()
    if fd is None:
        return input(prompt)
    out = sys.stdout
    out.write(prompt + start)
    out.flush()
    buf, dec, esc = list(start), codecs.getincrementaldecoder("utf-8")("ignore"), 0
    old = _quiet(fd)
    try:
        while True:
            data = os.read(fd, 1024)
            if not data:
                raise EOFError
            for ch in dec.decode(data):
                if esc:                             # inside an arrow key or the like: dropped up to its last byte
                    esc = 0 if (esc == 2 and "@" <= ch <= "~") or (esc == 1 and ch not in "[O") else 2
                    continue
                if ch in "\r\n":
                    out.write("\n")
                    out.flush()
                    return "".join(buf)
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
                        raise EOFError
                    continue
                elif ch == "\x1b":
                    esc = 1
                    continue
                elif ch == "\t":
                    ch, cut = " ", None
                elif ch < " " or "\x7f" <= ch <= "\x9f":
                    continue
                else:
                    cut = None
                if cut is None:
                    buf.append(ch)
                    out.write(ch)
                else:
                    for c in cut:
                        buf.pop()
                        out.write("\b \b" * _wide(c))
                out.flush()
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSANOW, old)
        except (termios.error, OSError, ValueError):
            pass


atexit.register(restore)
