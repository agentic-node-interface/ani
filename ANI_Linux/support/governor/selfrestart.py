#!/usr/bin/env python3
"""ANI restarts itself, into a new version when there is one (Phil, 2026-12-24; task 1aa8882e).

The governor never installs anything. The computer's side (upgrade.sh, started by run_pod.sh) looks for a newer ANI
at the one fixed address, checks its signature, and leaves the version number in a folder this container can only
read. The governor asks the person, and on yes closes with exit code 44. The computer's side then does the upgrade,
checking everything again for itself, and starts ANI again. So the most this container can cause is a restart, or
an upgrade to the newest version ANI's own release job signed.

  ANI_RESTART_IN   (read-only)  offer: "version=1.2.0", "auto=on|off"; checked: the result of a check asked for
  ANI_RESTART_OUT               ready: this version started and can chat; check: please look now; request: "upgrade"
                                or "restart", read by run_pod.sh after exit code 44

The answer is read from what the person typed right after ANI's own question, never from the model or a website.
With automatic upgrades on (ani-permissions allow upgrades, on the computer, never in the chat; Phil 13:30), that
setting is the permission: ANI says so and restarts after ten quiet minutes. Unsaved chat always stops a restart.
"""
import os
import re
import select
import sys
import termios
import time

import gate

RESTART_NOW = 44            # not 43: an ANI from before 12-13 wiped its memory on that code
ASK_AFTER = float(os.environ.get("ANI_RESTART_ASK_AFTER", "60"))        # seconds without typing before ANI asks
AUTO_AFTER = float(os.environ.get("ANI_RESTART_AUTO_AFTER", "600"))     # ... before an automatic restart
POLL = 5.0

_POLITE = r"^\W*(?:(?:please|can you|could you|will you|would you|now|ani|hey ani|ok|okay)[\s,]+)*"
_END = r"(?:[\s,]+(?:please|now|again))*\W*$"
RESTART_CMD = re.compile(_POLITE + r"(?:restart|reboot|relaunch|re-?bootstrap|bootstrap)\s+(?:yourself|ani)" + _END, re.I)
UPDATE_CMD = re.compile(
    _POLITE + r"(?:(?:update|upgrade)\s+(?:yourself|ani)(?:\s+to the (?:new|newest|latest) version)?"
    r"|(?:check|look) for (?:an? )?(?:(?:ani )?(?:updates?|upgrades?)|newe?r? version)(?: of (?:you|yourself|ani))?"
    r"|(?:is there|do you have) an? (?:newe?r? version|update|upgrade) (?:of|for) (?:you|yourself|ani)"
    r"|are you up to date)" + _END, re.I)
AUTO_CMD = re.compile(
    r"\b(?:update|upgrade)s? (?:yourself|ani) automatically\b|\bautomatically (?:update|upgrade) (?:yourself|ani)\b"
    r"|^\W*(?:please )?(?:turn|switch) (?:on|off) (?:ani'?s? |your )?auto(?:matic)?[- ](?:updates?|upgrades?)\W*$", re.I)

NEW = "A new version of me is ready (%s). May I restart now to use it? Your memory is kept. Type yes or no."
AGAIN = "I can restart now. It takes a minute or so, and your memory is kept. Shall I? Type yes or no."
YES = "OK. I am restarting now."
NO = "OK. I will keep running as I am."
NO_NEW = "OK. I will keep running this version, and ask again the next time you open ANI."
UNSAVED = "I can't restart yet: part of this chat is not saved to my memory, and a restart would lose it."
CHECKING = "I am checking for a newer version of me."
NEWEST = "I am the newest version."
UNKNOWN = "I could not check for a newer version just now."
OWNER_ONLY = "Only the owner of this computer can restart or upgrade me."
AUTO_HOW = ("Automatic upgrades are set on this computer, not in our chat. In a terminal: ani-permissions allow "
            "upgrades, or ani-permissions revoke upgrades.")
AUTO_NOW = "A new version of me is ready (%s), and you have automatic upgrades on. I am restarting now to use it."
NOT_HERE = "I can only restart or upgrade from ANI's chat window on the computer I run on."


def _folder(name):
    return os.environ.get(name, "")


def _read(name):
    d = _folder("ANI_RESTART_IN")
    if not d:
        return ""
    try:
        with open(os.path.join(d, name), encoding="utf-8") as f:
            return f.read(500)
    except (OSError, ValueError):
        return ""


def _write(name, text=""):
    """True when written. Whole or not at all, so the computer's side never reads half a word."""
    d = _folder("ANI_RESTART_OUT")
    if not d:
        return False
    try:
        with open(os.path.join(d, name + ".new"), "w", encoding="utf-8") as f:
            f.write(text + "\n")
        os.replace(os.path.join(d, name + ".new"), os.path.join(d, name))
        return True
    except OSError:
        return False


def ready():
    """This version is up and can chat. Until this is said, the version before it is kept ready to come back."""
    _write("ready")


def offer():
    """(version, automatic) of a newer ANI the computer's side found and checked, or None."""
    got = dict(ln.split("=", 1) for ln in _read("offer").splitlines() if "=" in ln)
    v = got.get("version", "")
    return (v, got.get("auto") == "on") if re.fullmatch(r"[0-9]+(\.[0-9]+)*", v) else None


def wanted(text):
    """"restart", "update" or "auto" when the person asks ANI for one, else ""."""
    if AUTO_CMD.search(text):
        return "auto"
    return "restart" if RESTART_CMD.match(text) else "update" if UPDATE_CMD.match(text) else ""


def half_typed():
    """True when the person has typed part of a line and not pressed Enter. A terminal keeps such a line to itself;
    leaving line mode for a moment shows whether there is one (Linux then hands it over with the rest of the line)."""
    fd = sys.stdin.fileno()
    try:
        old = termios.tcgetattr(fd)
        raw = termios.tcgetattr(fd)
        raw[3] &= ~termios.ICANON
        termios.tcsetattr(fd, termios.TCSANOW, raw)
        try:
            return bool(select.select([fd], [], [], 0)[0])
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, old)
    except (termios.error, OSError, ValueError):
        return True         # cannot tell: never restart over it


class Restarter:
    """One chat's side of it. can_restart() is asked right before every restart: True when nothing said is unsaved
    (it tries to save first). is_owner() is asked each time, because /user can change who is speaking."""

    def __init__(self, is_owner, can_restart, busy=lambda: False, log=lambda _m: None):
        self.is_owner, self.can_restart, self.busy, self.log = is_owner, can_restart, busy, log
        self.pending = ""           # "upgrade" / "restart": ANI asked, the very next line is read as the answer
        self.asked = set()          # versions already offered in this chat: each is offered once

    def ask(self, version=""):
        self.pending = "upgrade" if version else "restart"
        if version:
            self.asked.add(version)
        self.log("restart question (%s)" % (version or "same version"))
        return NEW % version if version else AGAIN

    def go(self, kind):
        """True when ANI may close now for the restart."""
        if not self.can_restart():
            self.log("restart put off: unsaved chat")
            return False
        if not _write("request", kind):
            return False
        self.log("restart: " + kind)
        return True

    def answer(self, line):
        """(what to say, restart now?) for the line typed after ANI's question; (None, False): not an answer."""
        kind, self.pending = self.pending, ""
        if not kind or len(line.split()) > 6:
            return None, False
        got = gate.grant_answer(line)
        if got is None and re.match(r"^\W*(later|not yet|restart|upgrade|update)\W*$", line, re.I):
            got = "no" if re.search("later|yet", line, re.I) else "once"
        if got is None:
            return None, False
        if got == "no":
            return (NO_NEW if kind == "upgrade" else NO), False
        if not self.is_owner():
            return OWNER_ONLY, False
        return (YES, True) if self.go(kind) else (UNSAVED, False)

    def command(self, line, say=print, wait=60):
        """The reply when the person asks for a restart or an update, or None when the line is something else."""
        what = wanted(line)
        if not what or not _folder("ANI_RESTART_OUT"):
            return None
        if not self.is_owner():
            return OWNER_ONLY
        if what == "auto":
            return AUTO_HOW
        found = offer()
        if what == "restart" or found:
            return self.ask(found[0] if found else "")
        say("\n" + CHECKING)
        before = _read("checked")
        if not _write("check"):
            return UNKNOWN
        end = time.monotonic() + wait
        while time.monotonic() < end:
            now = _read("checked")
            if now and now != before:           # "<time> newer|newest|unknown"
                found = offer()
                return self.ask(found[0]) if found else NEWEST if now.split()[-1:] == ["newest"] else UNKNOWN
            time.sleep(0.5)
        return UNKNOWN

    def quiet(self, seconds):
        """Called while ANI waits and nobody types. Returns "" (nothing), "asked" or "restart"."""
        if self.pending or self.busy() or not self.is_owner():
            return ""                   # after a restart ANI talks to the owner, so never in someone else's chat
        found = offer()
        if not found:
            return ""
        version, auto = found
        if seconds < (AUTO_AFTER if auto else ASK_AFTER) or (not auto and version in self.asked) or half_typed():
            return ""
        if auto:
            if not self.go("upgrade"):
                return ""
            print("\n\n" + AUTO_NOW % version)
            return "restart"
        print("\n\n" + self.ask(version))
        return "asked"

    def read(self, prompt, line=input):
        """The next line the person types, or None when ANI should restart now."""
        if not (_folder("ANI_RESTART_OUT") and sys.stdin.isatty()):
            return line(prompt)
        print(prompt, end="", flush=True)
        start = time.monotonic()
        while not select.select([sys.stdin.fileno()], [], [], POLL)[0]:
            got = self.quiet(time.monotonic() - start)
            if got == "restart":
                return None
            if got == "asked":
                print(prompt, end="", flush=True)
        return line("")
