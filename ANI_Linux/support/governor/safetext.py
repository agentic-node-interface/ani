"""Text that is safe to write to a terminal. The model's answers, and anything saved from them or typed by a
person, can carry terminal control bytes: ESC [ 2 J clears the screen, ESC ] 52 writes the clipboard, ESC ] 0
sets the window title. The console is a real tty (podman -it), so those bytes would act on the person's
terminal. clean() removes whole escape sequences, then every remaining control byte except newline and tab.
A sequence split across two streamed pieces loses its ESC and is left as harmless visible text."""
import re

_SEQ = re.compile(
    "\x1b\\][^\x07\x1b]*(?:\x07|\x1b\\\\)"      # OSC ... BEL or ST
    "|\x9d[^\x07\x9c]*(?:\x07|\x9c)"            # 8-bit OSC
    "|\x1b[PX^_][^\x1b]*\x1b\\\\"               # DCS, SOS, PM, APC ... ST
    "|(?:\x1b\\[|\x9b)[0-?]*[ -/]*[@-~]"        # CSI
    "|\x1b[ -/]*[0-~]")                         # two-byte and other short escapes
_CTRL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def clean(text):
    """text with escape sequences and control bytes removed; newline and tab are kept."""
    if not text:
        return text
    return _CTRL.sub("", _SEQ.sub("", text))
