"""ANI memory, owned by the governor. Moved from ani_chat.py (build 53a122f) with one change: the full wipe
("forget everything") is gone. The pod never erases all memory; to delete it, the person removes the pod AND the
memory volume with the uninstaller (Phil, 2026-12-13).

  /memory/facts.age             what ANI knows about the person, one line per fact
  /memory/2026-12-13.log.age    one file per day (UTC), one line per thing said, oldest first

Each file is encrypted with age using ANI's own key (a Podman secret). Readable text exists only in memory.
"""
import datetime
import glob
import os
import re
import subprocess

MEM = os.environ.get("ANI_MEMORY_DIR", "/memory")
KEY = os.environ.get("ANI_KEY_FILE", "/run/secrets/ani-memory-key")
AGE = os.environ.get("ANI_AGE", "/usr/bin/age")

MAX_FACTS = 30          # facts kept
RECENT_ENTRIES = 12     # lines of the most recent day given to the model
ENTRY_CHARS = 220       # each of those lines is cut to this length

LOCKED = "I have memories from before, but I can't open them right now. I can still chat, and I won't touch them."


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def stamp(t=None):
    return (t or now_utc()).strftime("%Y-%m-%dT%H:%M:%SZ")


def local(ts, fmt="%d %b %Y %H:%M"):
    """A stored UTC time, shown in the person's local time."""
    try:
        return datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc).astimezone().strftime(fmt)
    except ValueError:
        return ts


def one_line(text):
    return " ".join(text.split())


def entry(speaker, text, t=None):
    return "%s | %s | %s" % (stamp(t), speaker, one_line(text))


def parse(line):
    parts = line.split(" | ", 2)
    return parts if len(parts) == 3 else None


# --- encryption: age does all of it ----------------------------------------------------------------------------
def encrypt_to(path, text):
    tmp = path + ".tmp"
    done = subprocess.run([AGE, "-e", "-i", KEY, "-o", tmp], input=text.encode(), capture_output=True)
    if done.returncode != 0:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise OSError("could not encrypt")
    os.replace(tmp, path)


def decrypt(path):
    done = subprocess.run([AGE, "-d", "-i", KEY, path], capture_output=True)
    if done.returncode != 0:
        raise OSError("could not decrypt")
    return done.stdout.decode("utf-8", "replace")


# --- memory ----------------------------------------------------------------------------------------------------
NOT_NAMES = {"later", "back", "when", "if", "tomorrow", "maybe", "a", "an", "the", "not", "now", "please",
             "anytime", "sometime", "soon", "again", "on", "at", "in", "so", "very", "just"}
NAME_RE = re.compile(r"\b(?:my name is|my name's|my name\u2019s|call me|i'm called|i\u2019m called|i am called)\s+"
                     r"([^\W\d_][\w'\u2019-]{0,30})", re.I)
LIKE_RE = re.compile(r"\bi (?:really |also |do not |don't |don\u2019t |dont )?"
                     r"(?:like|love|prefer|enjoy|hate|dislike)\b[^.!?\n]{2,80}", re.I)
KEEP_RE = re.compile(r"\bremember(?: that|:)\s+([^\n]{3,120})", re.I)


def find_facts(text):
    """Facts in something the person typed: (kind, text) pairs. Plain patterns, no model involved."""
    found = []
    m = NAME_RE.search(text)
    if m and m.group(1).lower() not in NOT_NAMES:
        name = m.group(1).strip("'\u2019-")
        found.append(("name", name[:1].upper() + name[1:]))
    m = KEEP_RE.search(text)
    if m:
        found.append(("note", one_line(m.group(1)).rstrip(".!")))
    elif not text.strip().endswith("?"):
        m = LIKE_RE.search(text)
        if m:
            said = one_line(m.group(0))
            found.append(("note", said[:1].upper() + said[1:]))
    return found


class Memory:
    """state is 'first' (nothing remembered yet), 'known' (memory opened) or 'locked' (memory there, cannot open)."""

    def __init__(self):
        self.on = os.path.isdir(MEM)
        self.can_save = self.on and os.path.isfile(KEY) and os.path.exists(AGE)
        self.facts = []            # lines of facts.age
        self.days = {}             # day -> lines, for days opened in this session
        self.recent_day = None     # most recent day found at start
        self.recent = []           # its lines, as they were at start
        self.asked = []            # (day, lines) of older days the person asked to see
        files = self.files()
        if not files:
            self.state = "first"
            return
        try:
            if not self.can_save:
                raise OSError("no key")
            if os.path.exists(self.path("facts")):
                self.facts = [l for l in decrypt(self.path("facts")).splitlines() if parse(l)]
            days = self.day_names()
            if days:
                self.recent_day = days[-1]
                self.recent = self.read_day(days[-1])
            self.state = "known"
        except OSError:
            self.state = "locked"
            self.can_save = False

    def path(self, name):
        return os.path.join(MEM, name + ".age")

    def files(self):
        return sorted(glob.glob(os.path.join(MEM, "*.age"))) if self.on else []

    def day_names(self):
        return sorted(os.path.basename(f)[:-8] for f in self.files() if f.endswith(".log.age"))

    def read_day(self, day):
        if day not in self.days:
            p = self.path(day + ".log")
            self.days[day] = [l for l in decrypt(p).splitlines() if parse(l)] if os.path.exists(p) else []
        return list(self.days[day])

    def name(self):
        names = [parse(l)[2] for l in self.facts if parse(l)[1] == "name"]
        return names[-1] if names else ""

    def save_turn(self, you, ani):
        """Adds what was just said to today's file and any new facts to the facts file."""
        if not self.can_save:
            return
        t = now_utc()
        day = t.strftime("%Y-%m-%d")
        lines = self.read_day(day) + [entry("YOU", you, t), entry("ANI", ani, t)]
        self.days[day] = lines
        encrypt_to(self.path(day + ".log"), "\n".join(lines) + "\n")
        new = find_facts(you)
        if new:
            for kind, text in new:
                if kind == "name":
                    self.facts = [l for l in self.facts if parse(l)[1] != "name"]
                elif any(parse(l)[2].lower() == text.lower() for l in self.facts):
                    continue
                self.facts.append("%s | %s | %s" % (stamp(t), kind, text))
            names = [l for l in self.facts if parse(l)[1] == "name"]
            notes = [l for l in self.facts if parse(l)[1] != "name"][-(MAX_FACTS - 1):]
            self.facts = names + notes
            encrypt_to(self.path("facts"), "\n".join(self.facts) + "\n")

    def set_aside(self):
        """Start fresh: the files that cannot be opened are moved into a folder of their own, never deleted."""
        aside = os.path.join(MEM, "unopened-" + now_utc().strftime("%Y%m%dT%H%M%SZ"))
        os.makedirs(aside, exist_ok=True)
        for f in self.files():
            os.replace(f, os.path.join(aside, os.path.basename(f)))

    def for_model(self):
        """The part of memory the model is given: facts first, then the most recent day. Kept small."""
        if self.state == "locked":
            return ("\n\nYou have memories from earlier chats with this person, but you cannot open them right "
                    "now. If the person asks about anything from earlier chats, including their name, say that you "
                    "have memories from before but cannot open them right now. This chat will not be remembered.")
        out = []
        if self.facts:
            out.append("What you know about the person from earlier chats:")
            for l in self.facts:
                ts, kind, text = parse(l)
                out.append("- Their name is %s." % text if kind == "name" else
                           "- They told you: %s (%s)" % (text, local(ts, "%d %b %Y")))
        shown = [(self.recent_day, self.recent[-RECENT_ENTRIES:], "Your most recent earlier chat with them")]
        shown += [(d, ls[-RECENT_ENTRIES:], "An older chat they asked about") for d, ls in self.asked[-1:]]
        for day, lines, title in shown:
            if lines:
                out.append("%s, on %s:" % (title, local(parse(lines[0])[0], "%d %b %Y")))
                for l in lines:
                    ts, who, text = parse(l)
                    out.append("%s: %s" % ("Person" if who == "YOU" else "ANI", text[:ENTRY_CHARS]))
        if not out:
            return ""
        return ("\n\n" + "\n".join(out) + "\n\nUse what you remember only when it helps the answer. "
                "Do not recite it. If you know the person's name, you may use it.")
