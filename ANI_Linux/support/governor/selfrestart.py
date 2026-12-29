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
The computer's side looks as soon as ANI starts, so a newer version is offered in the chat at the start (after a few
quiet seconds, before the person has typed), not hours in (task cc1a268c).
With automatic upgrades on, that setting is the permission: ANI says so and restarts after ten quiet minutes. Unsaved
chat always stops a restart.

From the chat (Phil, 2026-12-27; task aeb897b0). "Are you the latest version?" is answered here in fixed words, never
by the model: the installed version, and whether a newer one is there. Looking is done by the computer's side at ANI's
one fixed address and needs no permission; when it cannot look, ANI says its version and that it cannot check now.
When a newer signed version is there ANI asks: update now, always keep me updated, or not now. "Always" is the same
setting as `ani-permissions allow upgrades`: the governor leaves the one word "on" (or "off", for "stop automatic
updates") in ANI_RESTART_OUT/auto and the computer's side sets it. So the most this container gains is still an upgrade
to a version ANI's own release job signed, now without a question.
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
ASK_FIRST = float(os.environ.get("ANI_RESTART_ASK_FIRST", "8"))         # ... at the start, before anything is typed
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
# Asked about the version, not asked to update: the same fixed answer (and the same question when there is a newer one).
_ME = r"(?:you|yourself|ani|this|it)"
_NEWEST = r"(?:latest|newest|most recent|most up[- ]to[- ]date|current|last)"
VERSION_Q = re.compile(
    _POLITE + r"(?:(?:are|is) " + _ME + r" (?:(?:running|on|using|at) )?(?:the |your )?" + _NEWEST
    + r"(?: version| release)(?: of (?:you|yourself|ani))?"
    r"|are you (?:fully )?(?:up[- ]to[- ]date|updated)"
    r"|(?:do you have|have you got) (?:the |your )" + _NEWEST + r" (?:version|release|update)(?: of (?:you|yourself|ani))?"
    r"|(?:what|which) version (?:are you|is ani)(?: (?:running|on|using))?"
    r"|(?:what|which) version of (?:you|yourself|ani) (?:is this|are you|am i (?:using|running|talking to))"
    r"|what(?: is|'s) your version(?: number)?"
    r"|(?:what|which) is your (?:current )?version(?: number)?"
    r"|do you need (?:an? |to )?(?:update|upgrade)(?:d|ing)?"
    r"|(?:is there|are there) (?:an? |any )?(?:new |newer )?(?:updates?|upgrades?) for (?:you|yourself|ani))" + _END, re.I)
# Asked for the version number itself ("what version are you?", "which version", "your version number"): the only
# questions whose answer says the number. Every other update or "latest" reply leaves it out (Phil, 2026-12-29:
# "I don't think we need to divulge version numbers, unless the user asks for them."; task 9ef29dbb).
VERSION_ASK = re.compile(r"\b(?:what|which)(?:'s| is)?\b[^.?!]*\bversion\b|\bversion number\b", re.I)
AUTO_CMD = re.compile(
    r"\b(?:update|upgrade)s? (?:yourself|ani) automatically\b|\bautomatically (?:update|upgrade) (?:yourself|ani)\b"
    r"|^\W*(?:please )?(?:stop|quit) (?:updating|upgrading) (?:yourself|ani)(?: automatically)?\W*$"
    r"|^\W*(?:please )?(?:always )?keep (?:yourself|ani) (?:updated|up[- ]to[- ]date)(?: always)?\W*$"
    r"|^\W*(?:please )?(?:turn|switch|stop) (?:on |off )?(?:ani'?s? |your )?auto(?:matic)?[- ](?:updates?|upgrades?)"
    r"(?: on| off)?\W*$", re.I)
_AUTO_OFF = re.compile(r"\b(?:off|stop|quit|don'?t|do not|never|no longer)\b", re.I)
_ALWAYS = re.compile(r"\bkeep (?:me|you|yourself|ani|it) (?:updated|up[- ]to[- ]date)\b|\bautomatic(?:ally)?\b", re.I)
_NOW = re.compile(r"^\W*(?:(?:yes|ok|okay|please)[\s,]+)?(?:(?:restart|upgrade|update)"
                  r"(?: (?:now|it|yourself|ani|once|this time))*|(?:right )?now)(?:[\s,]+please)?\W*$", re.I)

HAVE = "I am version %s."
HAVE_NONE = "I can't read my own version number: my release file is missing or unreadable."
# The same shape as the internet question: this once, standing, or no. "Always" is offered for signed versions only.
NEW = ("A newer signed version of me is ready. Shall I update now, always keep myself updated, or not now? "
       "Your memory is kept.")
NEW_BUILT = ("A newer version of me is ready. It is not a signed one. Shall I update now, or not now? Your "
             "memory is kept.")
NEW_NOT_OWNER = "A newer version of me is ready. Only the owner of this computer can update me."
AGAIN = "I can restart now. It takes a minute or so, and your memory is kept. Shall I? Type yes or no."
YES = "OK. I am restarting now."
NO = "OK. I will keep running as I am."
NO_NEW = "OK. I will keep running this version, and ask again the next time you open ANI."
UNSAVED = "I can't restart yet: part of this chat is not saved to my memory, and a restart would lose it."
CHECKING = "I am checking for a newer version of me."
NEWEST = "I'm up to date."
UNKNOWN = "I can't check for a newer version right now: the check got no answer. Try again in a few minutes."
ALWAYS = ("OK. I will keep myself updated from now on, with signed versions only. To stop that, say: stop automatic "
          "updates.")
ALWAYS_OFF = "OK. I will ask you before every update."
ALWAYS_SIGNED_ONLY = "I can only keep myself updated with signed versions, so I will ask again for the next one."
NOT_SET = "I could not change that setting just now. Nothing was changed."
CHAT_ONLY = "I can only check for a newer version from ANI's chat window on the computer I run on."
OWNER_ONLY = "Only the owner of this computer can restart or upgrade me."
AUTO_NOW = "A new version of me is ready, and you have automatic upgrades on. I am restarting now to use it."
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
    """(version, automatic, signed) of a newer ANI the computer's side found and checked, or None. A side from before
    "signed=" says nothing about it: then it counts as not signed, so "always" is not offered."""
    got = dict(ln.split("=", 1) for ln in _read("offer").splitlines() if "=" in ln)
    v = got.get("version", "")
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", v):
        return None
    return v, got.get("auto") == "on", got.get("signed") == "yes"


def wanted(text):
    """"restart", "update" or "auto" when the person asks ANI for one, else "". A question about ANI's version is
    "update": the answer is the same fixed one."""
    if AUTO_CMD.search(text):
        return "auto"
    if RESTART_CMD.match(text):
        return "restart"
    return "update" if UPDATE_CMD.match(text) or VERSION_Q.match(text) else ""


def auto_word(text):
    """"on" or "off" for a line that wanted() calls "auto"."""
    return "off" if _AUTO_OFF.search(text) else "on"


def asks_version(text):
    """True when the person asks for the version number itself, not only whether ANI is up to date."""
    return bool(VERSION_ASK.search(text or ""))


def have(version):
    v = str(version or "")
    return HAVE % v if re.fullmatch(r"[0-9]+(\.[0-9]+)*", v) else HAVE_NONE


def away_answer(text, version):
    """The fixed reply for a caller with no chat window (a phone, another program): the version, nothing changed."""
    if wanted(text) == "update":
        return (have(version) + " " if asks_version(text) else "") + CHAT_ONLY
    return NOT_HERE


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

    def __init__(self, is_owner, can_restart, busy=lambda: False, log=lambda _m: None, version=""):
        self.is_owner, self.can_restart, self.busy, self.log = is_owner, can_restart, busy, log
        self.version = version      # the installed version, from the governor's own manifest
        self.pending = ""           # "upgrade" / "restart": ANI asked, the very next line is read as the answer
        self.signed = False         # the version asked about is a signed one: "always" may be answered
        self.asked = set()          # versions already offered in this chat: each is offered once
        self.spoken = False         # the person has typed a line in this chat: after that ANI waits for a pause

    def ask(self, version="", signed=False):
        self.pending, self.signed = ("upgrade" if version else "restart"), bool(version and signed)
        if version:
            self.asked.add(version)
        self.log("restart question (%s)" % (version or "same version"))
        return (NEW if signed else NEW_BUILT) if version else AGAIN

    def keep_updated(self, word):
        """Leave "on" or "off" for the computer's side, which sets automatic upgrades itself. True when left."""
        ok = word in ("on", "off") and _write("auto", word)
        self.log("automatic upgrades from the chat: %s%s" % (word, "" if ok else " (could not be left)"))
        return ok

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
        if got is None and re.match(r"^\W*(?:maybe )?(later|not yet)\W*$", line, re.I):
            got = "no"
        elif got != "no" and kind == "upgrade" and _ALWAYS.search(line) and not _AUTO_OFF.search(line):
            got = "standing"            # "always keep me updated", "keep yourself updated"
        elif got is None and _NOW.match(line):
            got = "once"                # "update now", "restart"
        if got is None:
            return None, False
        if got == "no":
            return (NO_NEW if kind == "upgrade" else NO), False
        if not self.is_owner():
            return OWNER_ONLY, False
        note = ""
        if got == "standing" and kind == "upgrade":         # for a plain restart "always" is only a yes
            note = (ALWAYS if self.keep_updated("on") else NOT_SET) if self.signed else ALWAYS_SIGNED_ONLY
        said, now = (YES, True) if self.go(kind) else (UNSAVED, False)
        return " ".join(x for x in (note, said) if x), now

    def command(self, line, say=print, wait=60):
        """The reply when the person asks for a restart or an update, or None when the line is something else."""
        what = wanted(line)
        if not what:
            return None
        me = have(self.version) + " " if asks_version(line) else ""    # the number only when asked for it
        if not _folder("ANI_RESTART_OUT"):      # no computer's side to look or restart (a test run, a server)
            return me + UNKNOWN if what == "update" else None
        owner = self.is_owner()
        if what == "update":                    # the version is no secret: anyone is told; only the owner is asked
            found = offer()
            if not found:
                found, word = self.look(say, wait)
                if not found:
                    return me + (NEWEST if word == "newest" else UNKNOWN)
            if not owner:
                return me + NEW_NOT_OWNER
            return me + self.ask(found[0], found[2])
        if not owner:
            return OWNER_ONLY
        if what == "auto":
            word = auto_word(line)
            if not self.keep_updated(word):
                return NOT_SET
            return ALWAYS if word == "on" else ALWAYS_OFF
        found = offer()
        return self.ask(found[0], found[2]) if found else self.ask()

    def look(self, say=print, wait=60):
        """Ask the computer's side to look now. (offer or None, "newer" / "newest" / "unknown")."""
        say("\n" + CHECKING)
        before = _read("checked")
        if not _write("check"):
            return None, "unknown"
        end = time.monotonic() + wait
        while time.monotonic() < end:
            now = _read("checked")
            if now and now != before:           # "<time> <pid> newer|newest|unknown"
                found = offer()
                return found, "newer" if found else "newest" if now.split()[-1:] == ["newest"] else "unknown"
            time.sleep(0.5)
        return None, "unknown"

    def quiet(self, seconds):
        """Called while ANI waits and nobody types. Returns "" (nothing), "asked" or "restart"."""
        if self.pending or self.busy() or not self.is_owner():
            return ""                   # after a restart ANI talks to the owner, so never in someone else's chat
        found = offer()
        if not found:
            return ""
        version, auto, signed = found
        if seconds < (AUTO_AFTER if auto else ASK_AFTER if self.spoken else ASK_FIRST) or (not auto and version in self.asked) or half_typed():
            return ""
        if auto:
            if not self.go("upgrade"):
                return ""
            print("\n\n" + AUTO_NOW)
            return "restart"
        print("\n\n" + self.ask(version, signed))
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
        self.spoken = True
        return line("")
