#!/usr/bin/env python3
"""ANI chat screen and memory. Runs inside the chat container, which has no network.

It starts the chat engine on the container's own loopback address, shows ANI's own screen (never the engine's
start-up text), and keeps ANI's memory in /memory:

  /memory/facts.age             what ANI knows about the person, one line per fact
  /memory/2026-12-13.log.age    one file per day (UTC), one line per thing said, oldest first

Every line reads  2026-12-13T05:40:57Z | YOU | text  (or ANI, or the kind of fact). Times are stored in UTC and
shown in local time. Each file is encrypted with age (https://age-encryption.org) using a key that ANI made for
itself; the key is a Podman secret, kept apart from the memory volume. The readable text exists only in this
program's working memory, never on disk.

Exit codes for the launcher: 0 = closed, 42 = start again. There is no exit code for erasing memory: ANI never
erases all of its memory itself (Phil, 12-13; task c03b3ea8). Uninstalling ANI is the way to delete it.

Brought level with the Linux governor (task 2550de7c), in this one file so the installers copy nothing new:
  - keys typed while an answer is coming are not shown and not lost; they start the next prompt line (Linux
    typeahead.py, 2755e52; task 966372da)
  - a command in the person's own wording is restated by the model as one function call from a fixed menu, and
    this program's own fixed handlers run it (Linux intent.py, af70c9a; task 15bfb51d). Nothing the model writes
    is run.
  - an opt-in transcript: /transcript on | off | delete, off by default; every question and answer of a chat in
    /memory/transcript-YYYYMMDDTHHMMSSZ.chat.age, encrypted like the day files (Linux 7b8341b; task 66d69bc8)
"""
import atexit
import codecs
import datetime
import glob
import json
import os
import re
import select
import subprocess
import sys
import time
import unicodedata
import urllib.request

try:
    import termios
except ImportError:             # not a Unix terminal: the type-ahead part changes nothing
    termios = None

# Model text goes to a real terminal: drop escape sequences (clear screen, clipboard, title) and control bytes.
_ESC = re.compile("\x1b\\][^\x07\x1b]*(?:\x07|\x1b\\\\)|\x1b[PX^_][^\x1b]*\x1b\\\\"
                  "|(?:\x1b\\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b[ -/]*[0-~]")
_CTRL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")

MEM = os.environ.get("ANI_MEMORY_DIR", "/memory")
KEY = os.environ.get("ANI_KEY_FILE", "/run/secrets/ani-memory-key")
AGE = os.environ.get("ANI_AGE", "/models/bin/age")
URL = "http://127.0.0.1:8080"
RESTART = 42

MAX_FACTS = 30          # facts kept
MAX_NAMES = 12          # names kept for the person, oldest going first (task ca36d2f2)
ANI_NAME_KIND = "ani-name"   # facts lines that hold the names ANI was given (intent step), one each, in order
RECENT_ENTRIES = 12     # lines of the most recent day given to the model
ENTRY_CHARS = 220       # each of those lines is cut to this length
HISTORY_CHARS = 5000    # this session's chat given to the model, newest kept

INTRO = ("I am ANI, a chatbot running on your computer. Right now I can't see any of your files or reach the "
         "internet. I can only chat with you here. You can give me permission to do more later.")
# ANI's list of names, in the governor's words (governor.py, Phil 2026-12-28 20:55, v1): the model gets the list and
# does all the wording. A rename only adds a name; for that turn the model is told so.
NAMES = "This is your list of names: %s. Any of them is acceptable."
NAME_ADDED = "OK, %s is on your list of names."
NAME_NOT_ADDED = ("The person asked to call you %s, but it could not be added to your list of names right now, because "
                  "your memory cannot be written here. Tell them so, with that reason.")
LOCKED = "I have memories from before, but I can't open them right now: the key that opens them is not here or does not fit. I can still chat, and I won't touch them."

SYS = (
    NAMES % "ANI" + ' You are a chatbot running on this computer. You cannot see any files on this computer and '
    'you cannot reach the internet. You can only chat with the person here. Answer the question that was asked. '
    'Keep every answer short: one to three sentences, in plain words. Do not use lists, bullet points, headings '
    'or bold text unless the person asks for them. Give a longer answer only when the person asks you for more '
    'detail. Stop as soon as the answer is complete: never add a closing line, a suggestion or a question after '
    'it. Do not introduce yourself unless asked. If asked who you are or what you are, say exactly: "' + INTRO +
    '" Add nothing to that. If asked how to give you permission, or how to let you do more, say: "That is coming '
    'soon. For now I can only chat." If asked your name, say: "I am ANI." If asked what ANI stands for, say: '
    '"Agentic Node Interface." You keep a memory of your chats with this person. It is stored encrypted '
    'on this computer and nowhere else. If the person wants you to forget them, tell them to type: forget '
    'everything'
)


def system_text(names=("ANI",)):
    """SYS with ANI's list of names, in list order (governor Governor.system())."""
    return SYS.replace(NAMES % "ANI", NAMES % ", ".join(names))


# "What are you built on?", "Which model are you?", "Are you Gemma?": the governor's own fixed answer (governor.py
# own_answer, task d99f1eca), so the prompt never names the base model. Same patterns, same words.
MODEL_ANSWER = "I am ANI, built on the Gemma model from Google."
# "Which model of car should I buy?" and "What model is the best iPhone?" are not about ANI (trailblazer, merging
# 8c36070): "which / what model" counts only next to you, ANI or this.
_MODEL_WHO = r"(?:you|u|ani|this (?:chatbot|assistant|ai|program|bot))"
MODEL_Q = re.compile(
    r"\bwhat are you (built|based|running) on\b|"
    r"\b(?:which|what)(?:'s| is)? (?:ai |language )?(?:model|llm)\b,? (?:"
    r"(?:are|r) (?:you|u)\b|is (?:ani|this|it|that)\W*$|is " + _MODEL_WHO + r"\b|"
    r"(?:do|does) " + _MODEL_WHO + r" (?:use|run|run on|use to)\b|"
    r"(?:is )?(?:powers|powering|runs|running|drives|behind|under|inside) " + _MODEL_WHO + r"\b|"
    r"(?:are|is) (?:you|u|ani) (?:built|based|running|made) (?:on|from|with)\b|"
    # "What model am I talking to?", "What model is answering me?" (trailblazer, merging 89c3513)
    r"am i (?:talking|chatting|speaking) (?:to|with)\b|is (?:answering|replying to|talking to|chatting with) me\b)|"
    r"\bwhat(?:'s| is) your (?:ai |language |base |underlying )?(?:model|llm)\W*$", re.I)
MODEL_MAKER_Q = re.compile(r"\b(?:gemma|google|deepmind)\b[^.!?]{0,40}\b(?:made?|make|created?|built|build|trained?|"
                           r"developed?|wrote) (?:you|u)\W*$|"
                           r"\b(?:you|u)\b[^.!?]{0,20}\b(?:made|created|built|trained|developed|written) by "
                           r"(?:the )?(?:gemma|google|deepmind)\b|"
                           r"\bare (?:you|u) (?:really |actually |just )?(?:(?:a|an|from|by) )?(?:gemma|google)\b", re.I)


def model_question(line):
    return bool(MODEL_Q.search(line) or MODEL_MAKER_Q.search(line))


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
    durable_replace(tmp, path)


def durable_replace(tmp, path):
    """tmp becomes path, crash-safe (task b580251c: a crash must not cost the turns already said): the new file's
    bytes reach the disk before the rename, and the rename is on disk before this returns."""
    fd = os.open(tmp, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    try:
        fd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
    except OSError:                     # Windows cannot open a folder; the rename stands anyway
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def decrypt(path):
    done = subprocess.run([AGE, "-d", "-i", KEY, path], capture_output=True)
    if done.returncode != 0:
        raise OSError("could not decrypt")
    return done.stdout.decode("utf-8", "replace")


# --- memory ----------------------------------------------------------------------------------------------------
NOT_NAMES = {"later", "back", "when", "if", "tomorrow", "maybe", "a", "an", "the", "not", "now", "please",
             "anytime", "sometime", "soon", "again", "on", "at", "in", "so", "very", "just",
             "today", "tonight", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
             "morning", "evening", "afternoon", "i", "thanks", "thank", "hello", "hi", "hey"}
# Lower-case words inside a surname (governor memory.NAME_PARTICLES): they join it only before a capitalised word.
_PARTICLES = "van|von|der|den|de|del|della|degli|di|da|das|dos|do|du|la|le|les|ten|ter|bin|ibn"
NAME_RE = re.compile(r"\b(?:my name is|my name's|my last name is|my surname is|my family name is|my first name is|"
                     r"my middle name is|my full name is|my given name is|my name\u2019s|call me|i'm called|i\u2019m called|i am called)\s+"
                     r"((?:(?:dr|mr|mrs|ms|mx|prof|rev)\.\s+(?=[A-Z]))?"                      # "Dr. Bell"
                     r"(?:(?:%s)\s+(?=(?:(?:%s)\s+)*[^\W\d_])){0,3}"     # a capital after: checked below
                     r"[^\W\d_][\w'\u2019-]{0,30})" % (_PARTICLES, _PARTICLES), re.I)   # "van der Berg"
# "That's not my name" (governor memory.NOT_MY_NAME, English part): the name meant goes, never some other one.
NOT_MY_NAME_RE = re.compile(r"\b(?:that's not my name|that is not my name|not my name|isn't my name|"
                            r"my name isn't|my name is not|wrong name)\b", re.I)
NOT_MY_NAME_THEN = re.compile(r"(?:my name is not|my name isn't)$", re.I)
SUBJECT_RE = re.compile(r"((?:\S+\s+){0,2}\S+)\s+is(?:\s+not)?\s*$", re.I)     # "Bob is" (not my name)
NOT_THESE = ("that", "it", "this", "that's", "it's")
LIKE_RE = re.compile(r"\bi (?:really |also |do not |don't |don\u2019t |dont )?"
                     r"(?:like|love|prefer|enjoy|hate|dislike)\b[^.!?\n]{2,80}", re.I)
KEEP_RE = re.compile(r"\bremember(?: that|:)\s+([^\n]{3,120})", re.I)
# A liking is saved only when the person states it outright (task 9da6060f). "I don't think I like cold weather" was
# saved as "I like cold weather", and so were "it's not that I like ...", "nobody thinks I like ..." and "my wife says
# I like ...". The rule (gonk's review): the liking must open its clause. After the last "but" or ";" of the sentence
# only short openers may stand before it ("honestly", "well", "no,"). Words before an "and" or a comma are let through
# when they carry none of the turning or reporting words below ("my sister is Ann and I like jazz").
LIKE_OPENERS = frozenset("no yes yeah yep nope well oh ok okay and also honestly actually so now personally really "
                         "frankly still plus anyway look listen hey hi hello lol".split())
LIKE_CLAUSE_RE = re.compile(r";|\bbut\b", re.I)
LIKE_JOIN_RE = re.compile(r",|\band\b", re.I)
LIKE_LEAD_NO_RE = re.compile(r"n't\b|\b(?:not|never|nobody|no one|none|hardly|barely|dont|cant|wouldnt|isnt|think|"
                             r"thinks|thought|say|says|said|saying|tell|tells|told|believe|believes|guess|suppose|"
                             r"doubt|wonder|claim|claims|assume|assumes|pretend|wish|false|untrue|if|whether|unless|"
                             r"used to|ask|asks|asked)\b", re.I)
# "I hate it": what "it" was is not in the line, so the saved fact would mean nothing later.
LIKE_BARE_RE = re.compile(r"(?:it|that|this|them|those|these|him|her|you)\W*", re.I)
LIKE_VERB_RE = re.compile(r"\b(?:like|love|prefer|enjoy|hate|dislike)\b\s*", re.I)


def find_like(text):
    """The first liking or dislike the person states outright in `text`, or "". Skipped: one asked as a question,
    one that does not open its clause (turned round or reported by the words before it), and one about a bare "it"."""
    text = text.replace("\u2019", "'")
    for m in LIKE_RE.finditer(text):
        if text[m.end():m.end() + 1] == "?":
            continue
        clause = LIKE_CLAUSE_RE.split(re.split(r"[.!?\n]", text[:m.start()])[-1])[-1]
        parts = LIKE_JOIN_RE.split(clause)
        before, opener = " ".join(parts[:-1]), parts[-1]
        if LIKE_LEAD_NO_RE.search(before) or not set(re.findall(r"[^\W\d_]+", opener.lower())) <= LIKE_OPENERS:
            continue
        said = m.group(0)
        if LIKE_BARE_RE.fullmatch(said[LIKE_VERB_RE.search(said).end():].strip()):
            continue
        return said
    return ""


def rejected_name(text, wrong):
    """What the person said is not their name, as written, or "" when the line names none ("that's not my name").
    Loose on purpose, as governor memory.rejected_name: Memory._learn takes off only a name ON THE LIST that is
    written in it, so "bob is not my name" or "my name is not important" never takes off some other name."""
    if NOT_MY_NAME_THEN.search(text[:wrong.end()]):
        m = re.match(r"\s*((?:[^\s,.!?;:]+\s*){1,3})", text[wrong.end():])
        return m.group(1).strip() if m else ""
    before = text[:wrong.start()] + (" is" if wrong.group().lower().startswith("isn't") else "")
    m = SUBJECT_RE.search(before)
    if not m:
        return ""
    said = re.split(r"[,!?;:]\s*", m.group(1))[-1].strip(" .\"'(")
    return "" if not said or any(w.lower() in NOT_THESE for w in said.split()) else said


def written_in(name, text):
    """Is this name written in the text as whole words, any case?"""
    return bool(name and re.search(r"(?<!\w)%s(?!\w)" % re.escape(name), text, re.I))


# The rest of a name after its first word (governor memory._name_after): up to two more capitalised words, each of
# which may follow lower-case particles ("Phil Bell", "Maria de la Cruz", "Pieter van der Berg Jansen").
MORE_NAME_RE = re.compile(r"[ \t]+((?:(?:%s)[ \t]+){0,3}([^\W\d_][\w'-]{0,30}))" % _PARTICLES)


def whole_name(first, rest):
    """first (what NAME_RE read) and the words of the same name that follow it in rest."""
    name = first
    for _ in range(2):
        m = MORE_NAME_RE.match(rest)
        if not m or not m.group(2)[0].isupper() or m.group(2).lower().strip("'-") in NOT_NAMES:   # any script
            break
        name += " " + m.group(1).strip("'-")
        rest = rest[m.end():]
    return name[:40]


def find_facts(text):
    """Facts in something the person typed: (kind, text) pairs. Plain patterns, no model involved.
    ("not-name", NAME): the person said NAME is not theirs; ("not-name", ""): a name they did not write is not."""
    text = text.replace("\u2019", "'")
    found = []
    wrong = NOT_MY_NAME_RE.search(text)
    if wrong:
        found.append(("not-name", rejected_name(text, wrong)))
    # A name given in the same line ("that's not my name, my name is Rob") is read outside the rejection itself.
    m = (NAME_RE.search(text, wrong.end()) or NAME_RE.search(text[:wrong.start()])) if wrong else NAME_RE.search(text)
    if m and m.group(1).lower() not in NOT_NAMES:
        got, rest = m.group(1), m.string[m.end():]
        words = got.split()
        at = [i for i, w in enumerate(words) if w.lower() in _PARTICLES.split("|")]
        if at and len(words) > at[0] + 1 and not words[-1][0].isupper():
            got, rest = " ".join(words[:at[0] + 1]), ""   # "call me do you": particles join only a capital, any script
        name = whole_name(got.strip("'-"), rest)
        found.append(("name", name[:1].upper() + name[1:]))
    m = KEEP_RE.search(text)
    if m:
        found.append(("note", one_line(m.group(1)).rstrip(".!")))
    elif not text.strip().endswith("?"):
        said = one_line(find_like(text))
        if said:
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
        self.could_save_at_start = self.can_save   # False: the chat window said at the start it cannot remember
        self.held = []             # (you, ani, time) said but not on disk yet; written as soon as memory works
        self.facts_unwritten = False   # facts learned from a held turn, known for this chat, not on disk yet
        self.last_ani = ""         # what ANI said last in this chat, its greeting included (governor Memory.last_ani)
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
            self.can_save = self.could_save_at_start = False

    def path(self, name):
        return os.path.join(MEM, name + ".age")

    def files(self):
        """The memory's own files: facts and days. A kept transcript (transcript-*.chat.age) is not one of them."""
        return sorted(f for f in glob.glob(os.path.join(MEM, "*.age"))
                      if not os.path.basename(f).startswith("transcript-")) if self.on else []

    def day_names(self):
        return sorted(os.path.basename(f)[:-8] for f in self.files() if f.endswith(".log.age"))

    def read_day(self, day):
        if day not in self.days:
            p = self.path(day + ".log")
            self.days[day] = [l for l in decrypt(p).splitlines() if parse(l)] if os.path.exists(p) else []
        return list(self.days[day])

    def name(self):
        """The name to greet the person by: the first one they gave (task ca36d2f2, governor memory.Memory.name)."""
        got = self.person_names()
        return got[0] if got else ""

    def person_names(self):
        """Every name the person gave, oldest first: a later name joins the list, never replaces (Phil 2026-12-28
        23:14, task ca36d2f2; governor memory.Memory.names)."""
        return [parse(l)[2] for l in self.facts if parse(l)[1] == "name"]

    def names(self):
        """ANI's list of names (governor identity.names(), Phil 2026-12-28 20:55, v1): "ANI" first, then each name
        it was given (fact kind "ani-name"), in the order given. A memory from before the list has one such fact,
        so it reads as [ANI, that name]."""
        out = ["ANI"]
        for l in self.facts:
            if parse(l)[1] == ANI_NAME_KIND and parse(l)[2].lower() not in [n.lower() for n in out]:
                out.append(parse(l)[2])
        return out

    def add_name(self, word):
        """A rename request: the name goes on the END of ANI's list, if it is not on it already (any case), as the
        governor's identity.add_name. Returns the name as listed, or "" when the word is not one acceptable name.
        Raises OSError when the list cannot be kept (memory off or locked). Otherwise it is written at once, or held
        like a turn and written as soon as memory works."""
        name = valid_name(word)
        if not name:
            return ""
        have = [n for n in self.names() if n.lower() == name.lower()]
        if have:
            return have[0]
        if not self.on or self.state == "locked":
            raise OSError("ANI's memory cannot be written")
        at = [i for i, l in enumerate(self.facts) if parse(l)[1] == ANI_NAME_KIND]
        self.facts.insert(at[-1] + 1 if at else 0, "%s | %s | %s" % (stamp(), ANI_NAME_KIND, name))
        self.facts_unwritten = True
        self.flush()
        return name

    def told_name(self, name):
        """The person's name from a line the fixed patterns did not read ("I go by Phil"; intent step). The caller
        has checked that the name is written in the person's own line. Kept exactly as "my name is NAME" would be."""
        if not self.on or not name:
            return False
        if self._learn("my name is %s" % name, now_utc()):
            self.facts_unwritten = True
        return self.flush()

    def writable(self):
        """Can this memory be written right NOW? Looked up each time, so a key that turns up in the middle of a chat
        is used. A locked memory is never written (its files are left exactly as they are)."""
        return self.state != "locked" and os.path.isdir(MEM) and os.path.isfile(KEY) and os.path.exists(AGE)

    def save_turn(self, you, ani, learn=True):
        """Adds what was just said to today's file and any new facts to the facts file. Never drops a turn silently
        (Phil, 2026-12-23: "never leave a memory on the table"; same rule as governor/memory.py, tasks 3a525ec4 and
        26cd16b9): a turn that cannot be written now (no key, locked, a failed write) is HELD in this process with
        its own time and written, in order, the next time anything can be saved. Readable text still exists only in
        RAM, never on disk. Facts in a held turn are known for the rest of this chat at once. Returns True when
        everything said so far is on disk, False while something is held. Never raises for a failed write. Memory
        switched off (no memory volume when ANI started) holds nothing. Called for EVERY question and answer, each
        turn (task b580251c); learn=False for ANI being given a name, kept but never read for facts."""
        prev, self.last_ani = self.last_ani, ani or ""
        if not self.on:
            return False
        t = now_utc()
        self.held.append((you, ani, t))
        if learn and self._learn(you, t, prev=prev):
            self.facts_unwritten = True
        return self.flush()

    def flush(self):
        """Writes every held turn, oldest first, then the facts. True when nothing is left to write. A failure
        leaves the unwritten turns held; a turn leaves the held list only after its day file is on disk."""
        if not self.held and not self.facts_unwritten:
            return True
        if not self.writable():
            return False
        try:
            while self.held:
                you, ani, t = self.held[0]
                day = t.strftime("%Y-%m-%d")
                lines = self.read_day(day) + [entry("YOU", you, t), entry("ANI", ani, t)]
                encrypt_to(self.path(day + ".log"), "\n".join(lines) + "\n")
                self.days[day] = lines          # only after the file is written: a retry never doubles a line
                self.held.pop(0)
            if self.facts_unwritten:
                encrypt_to(self.path("facts"), "\n".join(self.facts) + "\n")
                self.facts_unwritten = False
        except OSError:
            return False
        self.can_save = True
        return True

    def _learn(self, you, t, prev=""):
        """New facts in what the person said join the facts in RAM. Returns True when the facts changed."""
        new = find_facts(you)
        if not new:
            return False
        before = list(self.facts)
        for kind, text in new:
            if kind == "not-name":
                # Only the name they mean goes, as governor Memory._learn: the listed name they wrote ("Bob is not
                # my name"), none when it is not on the list. They named none: a listed name written in their line,
                # else the one ANI just called them (prev: "Hi Phil ..."), else the one learned last.
                names = [l for l in self.facts if parse(l)[1] == "name"]
                if text:
                    drop = ([l for l in names if parse(l)[2].lower() == text.lower()]
                            or [l for l in names if written_in(parse(l)[2], text)])
                else:
                    line = you.replace("\u2019", "'")
                    for k, given in new:
                        if k == "name" and given:
                            line = re.sub(re.escape(given), " ", line, flags=re.I)
                    drop = [l for l in names if written_in(parse(l)[2], line)]
                    if not drop:
                        drop = ([l for l in names if written_in(parse(l)[2], prev)] or names)[-1:]
                self.facts = [l for l in self.facts if l not in drop]
                continue
            if kind == "name":          # a later name joins the list, never replaces (task ca36d2f2)
                if any(parse(l)[1] == "name" and parse(l)[2].lower() == text.lower() for l in self.facts):
                    continue
            elif any(parse(l)[2].lower() == text.lower() for l in self.facts):
                continue
            self.facts.append("%s | %s | %s" % (stamp(t), kind, text))
        ani = [l for l in self.facts if parse(l)[1] == ANI_NAME_KIND]
        names = [l for l in self.facts if parse(l)[1] == "name"]
        if len(names) > MAX_NAMES:      # the oldest go first, but never the first: it is the greeting name
            names = names[:1] + names[1 - MAX_NAMES:]
        notes = [l for l in self.facts if parse(l)[1] not in ("name", ANI_NAME_KIND)][-(MAX_FACTS - len(names)):]
        self.facts = ani + names + notes
        return self.facts != before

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
        about = [l for l in self.facts if parse(l)[1] != ANI_NAME_KIND]
        if about:
            out.append("What you know about the person from earlier chats:")
            names = self.person_names()
            if len(names) > 1:      # one line for all of them: they are all this person, none replaces another
                out.append("- Their names are %s and %s. Each of these is them." % (", ".join(names[:-1]), names[-1]))
            for l in about:
                ts, kind, text = parse(l)
                if kind == "name" and len(names) > 1:
                    continue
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


# --- the transcript: every question and answer of a chat, only when the person turned it on (task 66d69bc8) --------
# Off unless the person types /transcript on. Kept in the memory folder, encrypted with the memory's key, one file
# per chat. It never leaves the computer. Unlike the day files it keeps answers whole (their line breaks too) and
# every line the person typed, commands included. The same files and rows as the Linux governor (memory.py).
TRANSCRIPT_FLAG = "transcript.on"
TRANSCRIPT_RE = re.compile(r"transcript-\d{8}T\d{6}Z\.chat\.age")


class Transcript:
    def __init__(self, mem):
        self.mem, self.rows, self.name = mem, [], ""

    def _flag(self):
        return os.path.join(MEM, TRANSCRIPT_FLAG)

    def on(self):
        return bool(self.mem.on) and os.path.exists(self._flag())

    def files(self):
        if not self.mem.on:
            return []
        return sorted(f for f in glob.glob(os.path.join(MEM, "transcript-*.chat.age"))
                      if TRANSCRIPT_RE.fullmatch(os.path.basename(f)))

    def turn_on(self):
        """True when the transcript is on from now. Needs a memory that can be written (the same key locks it)."""
        if not self.mem.on or not self.mem.writable():
            return False
        try:
            with open(self._flag(), "w", encoding="utf-8"):
                pass
            return True
        except OSError:
            return False

    def turn_off(self):
        self.rows, self.name = [], ""
        try:
            os.remove(self._flag())
        except OSError:
            pass
        return not os.path.exists(self._flag())

    def delete(self):
        """Removes every kept transcript, one file at a time. Returns how many were removed."""
        n = 0
        for f in self.files():
            try:
                os.remove(f)
                n += 1
            except OSError:
                pass
        self.rows, self.name = [], ""
        return n

    def add(self, you, ani):
        """One question and what ANI showed for it, added to this chat's file. False when it is off or the write
        failed; never raises."""
        if not self.on() or not self.mem.writable():
            return False
        t = now_utc()
        if not self.name:
            self.name = "transcript-%s.chat" % t.strftime("%Y%m%dT%H%M%SZ")
        self.rows.append(json.dumps({"t": stamp(t), "question": you, "answer": ani}, ensure_ascii=False))
        try:
            encrypt_to(self.mem.path(self.name), "\n".join(self.rows) + "\n")
            return True
        except OSError:
            return False

    def read_all(self):
        """{"transcript-20261227T081500Z": its lines as text}, decrypted. Raises OSError when one cannot be opened."""
        return {os.path.basename(f)[:-len(".chat.age")]: decrypt(f) for f in self.files()}


# --- the engine --------------------------------------------------------------------------------------------------
def start_engine(model, extra):
    proc = subprocess.Popen(["/app/llama", "serve", "-m", "/models/" + model, "-c", "4096", "--host", "127.0.0.1",
                             "--port", "8080", "--log-disable"] + extra,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(1200):
        if proc.poll() is not None:
            return None
        try:
            if urllib.request.urlopen(URL + "/health", timeout=2).status == 200:
                return proc
        except OSError:
            time.sleep(0.5)
    proc.kill()
    return None


def ask(messages, show=True, limit=350, one_line_only=False):
    """Sends the chat to the engine and prints the answer as it arrives. Returns the answer."""
    want = {"messages": messages, "stream": True, "temperature": 0.7, "max_tokens": limit, "cache_prompt": True}
    if one_line_only:
        want["stop"] = ["\n", ". ", "! ", "? "]
    body = json.dumps(want).encode()
    req = urllib.request.Request(URL + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    said, held = [], ""
    with urllib.request.urlopen(req, timeout=600) as r:
        for raw in r:
            if not raw.startswith(b"data: ") or raw.strip() == b"data: [DONE]":
                continue
            try:
                piece = json.loads(raw[6:])["choices"][0]["delta"].get("content")
            except (ValueError, KeyError, IndexError):
                continue
            if piece:
                # Blank space is held back until more text follows, so an answer never ends in empty lines.
                piece = held + piece
                text = piece.rstrip()
                held = piece[len(text):]
                if not said:
                    text = text.lstrip()
                text = _CTRL.sub("", _ESC.sub("", text))   # no terminal control bytes from the model
                if text:
                    said.append(text)
                    if show:
                        sys.stdout.write(text)
                        sys.stdout.flush()
                        if KEEPING[0]:
                            SHOWN.append(text)
    return "".join(said).strip()


def trimmed(history):
    kept, size = [], 0
    for m in reversed(history):
        size += len(m["content"])
        if kept and size > HISTORY_CHARS:
            break
        kept.append(m)
    kept.reverse()
    while kept and kept[0]["role"] != "user":
        kept.pop(0)
    return kept


def plain(text):
    return re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()


# --- keys typed while an answer is coming (the Linux governor's typeahead.py, task 966372da) -------------------
# hold() when ANI starts on an answer: the terminal shows no typed key and keeps every one. release() before the next
# prompt puts the terminal back and returns what was typed; edit() shows it after the prompt, where the person can
# add to it, use Backspace, Ctrl+U or Ctrl+W, and send it with Enter. Enter typed while an answer is still coming
# sends nothing. Ctrl+C still stops an answer. Input that is not a terminal (a pipe, a test) is not changed at all.
_held_tty = None                # (fd, settings before hold) while keys are being held
_typed = b""                    # bytes read while held and not yet handed out


def _tty_fd():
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
    global _held_tty, _typed
    fd = _tty_fd()
    if fd is None or _held_tty is not None:
        return
    try:
        _held_tty, _typed = (fd, _quiet(fd)), b""
    except (termios.error, OSError, ValueError):
        _held_tty = None


def restore():
    """The terminal as it was before hold(). Safe at any time, any number of times."""
    global _held_tty, _typed
    if _held_tty is None:
        return
    fd, old = _held_tty
    try:
        try:
            _typed += _waiting(fd)                  # read first: back in line mode these would be sent as a line
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, old)
    except (termios.error, OSError, ValueError):
        pass
    _held_tty = None


def typed_text(data):
    """What the person meant to type, from the bytes of their keys: Backspace takes a letter away, Ctrl+U the lot,
    Enter and Tab become a space (nothing is sent for them), arrow keys and other control keys are dropped."""
    s = _ESC.sub("", data.decode("utf-8", "ignore").replace("\r", "\n"))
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
    if _held_tty is None:
        return ""
    restore()
    data, _typed = _typed, b""
    return typed_text(data)


def _wide(ch):
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def edit(prompt, start=""):
    """Shows prompt and start, lets the person finish the line, returns it without the Enter. EOFError when the
    input ends or Ctrl+D is typed on an empty line, KeyboardInterrupt on Ctrl+C: the same as input()."""
    fd = _tty_fd()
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


# --- the person's line as ONE function call (the Linux governor's intent.py, task 15bfb51d) ----------------------
# A line that may be a command to ANI (worth_asking) is restated by the model as one line of pseudocode from this
# menu. The reply is read as text (read_call), checked against the person's own words (accept_call), and a known
# function runs this program's own fixed handler (intent_reply). Nothing the model writes is run, and the model
# cannot refuse a rename. A function not on the menu goes on the wanted list (name and time only). The rules and
# wordings are the governor's, so both chat programs read the same line the same way.
INTENT_FUNCTIONS = ("rename", "quit", "stop", "version", "internet")
INTENT_MENU = ('rename(target="agent", name="...")   give the assistant itself a new name\n'
               'rename(target="user", name="...")    the person tells their own name or what to call them\n'
               'quit()        the person wants to leave, close or exit this chat program, or asks how to\n'
               'stop()        the person wants to stop or shut down this assistant program, or asks how to\n'
               'version()     the person asks which version the assistant is, or whether it is up to date\n'
               'internet("on") / internet("off")    turn the assistant\'s internet access on or off\n'
               'none()        anything else: a question, a chat, a request for information or advice')
INTENT_SYSTEM = ("You turn what a person says to their assistant program into one line of pseudocode. "
                 "Use only these functions:\n" + INTENT_MENU + "\nWrite the one line and nothing else.")
INTENT_USER = '%sThe person says: "%s"\nHow would you write this as a single line of pseudocode?'
INTENT_PREV = 'The assistant just said: "%s"\n'
INTENT_MAX_LINE = 120
_SUBJECT = re.compile(
    r"\b(?:name[ds]?|rename|call(?:ed)?|go(?:es)? by|address(?:ed|ing)? (?:me|you|as)|refer(?:ring)? to (?:me|you)|quit|exit|leave|close|get out|log ?out|log ?off|stop|shut|"
    r"version|up to date|update[ds]?|latest|newest|internet|online|offline)\b", re.I)
_YOU = re.compile(r"\b(?:you|your|yours|yourself|u|ur)\b", re.I)
_ME = re.compile(r"\b(?:i|i'm|im|i'd|me|my|mine|myself)\b", re.I)
_NET = re.compile(r"\b(?:internet|online|offline)\b", re.I)
_CAP_WORD = re.compile(r"(?<=\s)[A-Z][^\W\d_]+")
# ... or by saying how to name it ("To give me a name, type: I'll call you NAME."): the next short line is the name
# just as much ("How about Bob?", governor 24c9495, task be2442f1).
_NAME_ASKED = re.compile(r"\bname\b[^?]*\?\s*$|\bto give me a name\b[^?\n]*$", re.I)
_HINT = re.compile(r"\bto give me a name\b[^?\n]*$", re.I)
_CALL = re.compile(r"([A-Za-z][A-Za-z0-9 _-]{0,40}?)\s*\((.*?)\)", re.S)
_ONE_NAME = re.compile(r"[^\W\d_]{1,20}(?:['-][^\W\d_]{1,20})?")
WANTED = os.environ.get("ANI_WANTED_FILE", os.path.join(MEM, "wanted-functions.jsonl"))

STOP_ME = ("To quit, type /exit and press Enter, or just close this window. That stops all of me on this computer, "
           "and you can do it at any time. Your saved memory is kept.")
VERSION_REPLY = ("I can't check whether I am the latest version: I have no internet here. To update me, download ANI "
                 "again and run its installer. Your saved memory is kept.")
INTERNET_ON = "I can't reach the internet here, and that can't be switched on yet. For now I can only chat."
INTERNET_OFF = "I am already offline: I can't reach the internet on this computer."
NAME_SAVED = "Okay, %s, I'll remember your name."   # short (Phil 12-29 15:46)


def valid_name(word):
    """The word itself when it is one acceptable name (one word, letters, up to 20), else "". As identity.py."""
    w = str(word or "").strip()
    if len(w) > 20 or not _ONE_NAME.fullmatch(w) or w.lower() in NOT_NAMES:
        return ""
    return w[:1].upper() + w[1:]


def person_name(name):
    """The name as the person's own name would be kept ("Phil", "Dr. Bell"): this program's own rule for
    "my name is NAME" must read exactly this name, else ""."""
    got = dict(find_facts("my name is %s" % name)).get("name", "") if name else ""
    return got if got.lower() == (name or "").lower() else ""


def asked_name(prev):
    """True when ANI's last answer ended by asking for a name ("What name would you like me to use?")."""
    return bool(_NAME_ASKED.search((prev or "")[-200:]))


def worth_asking(line, prev=""):
    """True when the line may be a command to ANI itself, so the model is asked to restate it."""
    line = (line or "").strip()
    if not line or len(line) > INTENT_MAX_LINE or "\n" in line or "://" in line:
        return False
    if asked_name(prev) and len(line.split()) <= 4:
        return True
    if _SUBJECT.search(line):
        return True
    return bool(_YOU.search(line) and _CAP_WORD.search(line))       # "can you be Bob", "from now on you are Bob"


def intent_messages(line, prev=""):
    prev = " ".join((prev or "").split())[-200:].replace('"', "'")
    ctx = INTENT_PREV % prev if asked_name(prev) else ""
    return [{"role": "system", "content": INTENT_SYSTEM},
            {"role": "user", "content": INTENT_USER % (ctx, " ".join(line.split()).replace('"', "'"))}]


def read_call(text):
    """The model's reply as (function, args), read loosely. ("", {}) when nothing can be read. Nothing is run."""
    text = (text or "").strip().strip("`").strip()
    if re.search(r"\bnone\s*\(", text):          # a reply that also says none() is no command
        return "none", {}
    m = _CALL.match(text)
    if not m:
        word = re.sub(r"[\s-]+", "_", text.lower().strip(" .;"))
        return (word, {}) if re.fullmatch(r"[a-z][a-z0-9_]{0,40}", word) else ("", {})
    fn = re.sub(r"[\s-]+", "_", m.group(1).strip().lower())
    raw, args = m.group(2), {}
    for t in ("agent", "user"):
        if fn in ("rename_" + t, t + "_rename"):
            fn, args["target"] = "rename", t
    if fn == "rename":
        t = re.search(r"target\s*=\s*[\"']?(\w+)", raw) or re.search(r"--(agent|user)\b", raw)
        if t and "target" not in args:
            args["target"] = t.group(1).lower()
        n = re.search(r"name\s*=\s*[\"']([^\"']*)[\"']", raw)
        quoted = [q for q in re.findall(r"[\"']([^\"']+)[\"']", raw) if q.lower() not in ("agent", "user")]
        args["name"] = (n.group(1) if n else quoted[0] if quoted else "").strip()
    elif fn == "internet":
        s = re.search(r"\b(on|off)\b", raw.lower())
        args["state"] = s.group(1) if s else ""
    return fn, args


def _written(name, line):
    """The name as the person wrote it in their own line (a whole word), else ""."""
    m = re.search(r"(?<![^\W\d_])%s(?![^\W\d_])" % re.escape(name), line, re.I) if name else None
    return m.group(0) if m else ""


def accept_call(fn, args, line, prev=""):
    """The call to act on, or None ("answer as usual"). The same checks as the governor's intent.accept()."""
    if fn not in INTENT_FUNCTIONS:
        return None
    if fn == "rename":
        target, written = args.get("target"), _written(args.get("name", ""), line)
        if target not in ("agent", "user"):
            return None
        name = valid_name(written)
        if not name and target == "user":
            name = person_name(written)         # "Dr. Bell": a person's name may carry a title
        if not name:
            return None
        answering = asked_name(prev) and len(line.split()) <= 4
        # Right after ANI said how to give it a name, a short line that says nothing about the person names ANI,
        # whichever target the model wrote (governor 24c9495, task be2442f1).
        if target == "user" and answering and _HINT.search((prev or "")[-200:]) and not _ME.search(line):
            target = "agent"
        if target == "agent" and not (_YOU.search(line) or answering):
            return None
        if target == "user" and not _ME.search(line):
            return None
        if line.rstrip().endswith("?") and not answering and not re.match(r"(?i)\s*(can|may|could|will|would)\b", line):
            return None                         # "your name is Sol?" asks, it does not name
        return fn, {"target": target, "name": name}
    if fn == "version":
        return (fn, {}) if _YOU.search(line) else None
    if fn == "internet":
        return (fn, {"state": args["state"]}) if args.get("state") in ("on", "off") and _NET.search(line) else None
    return fn, {}                               # quit, stop


def want(fn, when):
    """A function the model proposed that this program does not have: its name goes on the wanted list. Only the
    name and the time, never what the person typed. Never raises."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", fn or "") or not os.path.isdir(os.path.dirname(WANTED) or "."):
        return False
    try:
        with open(WANTED, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": when, "function": fn}) + "\n")
        return True
    except OSError:
        return False


def restated(line, prev=""):
    """The line restated by the model as one function call. Text only, nothing in it is run. "" when none."""
    body = json.dumps({"messages": intent_messages(line, prev), "temperature": 0, "max_tokens": 24,
                       "stream": False}).encode()
    req = urllib.request.Request(URL + "/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return str(json.loads(r.read())["choices"][0]["message"]["content"])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return ""


def name_given(mem, word):
    """A rename request: the name goes on the end of ANI's list (Memory.add_name), and for this turn the model is
    told so (mem.name_note, read by the system message). No fixed reply: the model answers the line as usual. A list
    that cannot be kept gets a note with the reason. As the governor's Governor.name_given."""
    try:
        name = mem.add_name(word)
    except OSError:
        name, mem.name_note = "", NAME_NOT_ADDED % valid_name(word)
    if name:
        mem.name_note = NAME_ADDED % name
    return name


def intent_reply(mem, line, prev=""):
    """(reply, "fixed") for a line the model restates as a call this program has and that fits the person's words,
    else None for "answer as usual". A rename of ANI adds the name to its list (name_given) and is answered as usual.
    An order that names nobody ("go by Bob") is not acted on (Phil 2026-12-28 20:55: no yes/no question)."""
    fn, args = read_call(restated(line, prev))
    if not fn:
        return None
    if fn not in INTENT_FUNCTIONS and fn != "none":
        want(fn, stamp())
        return None
    call = accept_call(fn, args, line, prev)
    if call is None:
        return None
    fn, args = call
    if fn == "rename" and args["target"] == "agent":
        name_given(mem, args["name"])
        return None
    if fn == "rename":
        if not mem.on or mem.state == "locked":
            return None
        mem.told_name(args["name"])
        given = args["name"].lower()           # thanked by the name just given, not the first on their list
        return NAME_SAVED % next((n for n in mem.person_names() if n.lower() == given), args["name"]), "fixed"
    if fn in ("quit", "stop"):
        return STOP_ME, "fixed"
    if fn == "version":
        return VERSION_REPLY, "fixed"
    return (INTERNET_ON if args["state"] == "on" else INTERNET_OFF), "fixed"


# --- the transcript in the chat (task 66d69bc8): off unless the person typed /transcript on ------------------------
# While it is on, what this program prints for a turn is also kept here, and written with the person's line when the
# next prompt comes (or the chat ends). The screen is never read back; nothing is kept while it is off.
SHOWN = []
KEEPING = [False]
_print = print


def print(*args, **kw):                                         # noqa: A001 (this module's own print, on purpose)
    if KEEPING[0] and kw.get("file") is None:
        SHOWN.append(kw.get("sep", " ").join(str(a) for a in args) + kw.get("end", "\n"))
    _print(*args, **kw)


# This chat program has no ani-memory export (Mac and Windows, and Linux without the governor), so the
# reply does not point to one (agent choice, task 65eee17d).
TRANSCRIPT_ON = ("The transcript is on. From now on every question and answer of our chats is written to a file on "
                 "this computer, locked with the same key as my memory. /transcript off stops it; /transcript delete "
                 "removes what was kept. There is no reader for it in this chat program yet: it stays locked on "
                 "this computer.")
TRANSCRIPT_OFF = "The transcript is off. Nothing more is written. What was kept stays until you type /transcript delete."
TRANSCRIPT_CANNOT = "I can't keep a transcript right now: my memory cannot be written."
TRANSCRIPT_NOTE = "Note: this chat is being written to your transcript. /transcript off stops it."


def transcript_of(mem):
    tr = getattr(mem, "tr", None)
    if tr is None:
        tr = mem.tr = Transcript(mem)
    return tr


def transcript_cmd(mem, arg):
    """/transcript, /transcript on | off | delete: the fixed reply."""
    tr = transcript_of(mem)
    if arg == "on":
        KEEPING[0] = tr.turn_on()               # this very line and its reply are the transcript's first row
        return TRANSCRIPT_ON if KEEPING[0] else TRANSCRIPT_CANNOT
    if arg == "off":
        tr.turn_off()
        return TRANSCRIPT_OFF
    if arg == "delete":
        n = tr.delete()
        return "Removed %d kept transcript%s. The transcript is %s." % (n, "" if n == 1 else "s", "on" if tr.on() else "off")
    n = len(tr.files())
    return "The transcript is %s. %d chat%s kept. Type /transcript on, /transcript off or /transcript delete." % (
        "on" if tr.on() else "off", n, " is" if n == 1 else "s are")


def transcript_turn(mem):
    """Called before each prompt and when the chat ends: the last line the person typed and all that was shown for
    it go to the transcript when it is on. Never raises; nothing is kept in RAM past this call."""
    line, mem.tr_line = getattr(mem, "tr_line", None), None
    shown = "".join(SHOWN).strip()
    del SHOWN[:]
    try:
        tr = transcript_of(mem)
        KEEPING[0] = tr.on()
        if line and KEEPING[0]:
            tr.add(line, shown)
    except Exception:
        KEEPING[0] = False


def show_memory(mem, arg):
    if mem.state == "locked":
        print("\n" + LOCKED)
        return
    if arg:
        if arg not in mem.day_names():
            print("\nI have no chat saved for %s. Type /memory to see the days I have." % arg)
            return
        lines = mem.read_day(arg)
        print("\nOur chat saved under %s (times are your local time):" % arg)
        for l in lines:
            ts, who, text = parse(l)
            print("  %s  %s: %s" % (local(ts), "You" if who == "YOU" else "ANI", text))
        mem.asked.append((arg, lines))
        return
    if len(mem.names()) > 1:
        print("\nMy names: %s." % ", ".join(mem.names()))
    about = [l for l in mem.facts if parse(l)[1] != ANI_NAME_KIND]
    print("\nWhat I remember about you:")
    if not about:
        print("  Nothing yet.")
    for l in about:
        ts, kind, text = parse(l)
        print("  %s (learned %s)" % ("Your name is " + text if kind == "name" else text, local(ts, "%d %b %Y")))
    days = mem.day_names()
    print("Days we chatted: %s" % (", ".join(days) if days else "none yet"))
    print('Type /memory and a day, such as /memory %s, to see it.'
          % (days[-1] if days else stamp()[:10]))


def heading(first):
    # One line only (Phil 2026-12-24): name plus how to quit.
    print("\n  ANI - Agentic Node Interface.\n", flush=True)   # no hints (Phil 12-29 15:45)


def main():
    if len(sys.argv) < 2:
        sys.exit("model file name needed")
    mem = Memory()
    heading(mem.state == "first")
    engine = start_engine(sys.argv[1], sys.argv[2:])
    if engine is None:
        print("\nANI could not start its chat engine. Close this window and start ANI again.")
        return 1
    try:
        return chat(mem)
    finally:
        engine.kill()


HELD_NOTE = ("Note: I could not save this to my memory yet. I am holding this chat and will save it as soon as my "
             "memory works. If ANI closes before then, this chat will not be remembered.")
SAVED_NOTE = "Note: my memory works again. This chat is saved."


def save_note(mem, saved):
    """What to tell the person after a turn: once when turns start being held, once when they are all on disk
    again, nothing otherwise. A memory that said at the start it cannot remember (locked, or never set up) has told
    the person already, so it says nothing more unless it starts working."""
    was = getattr(mem, "told_held", not mem.could_save_at_start)
    mem.told_held = bool(mem.held)
    if mem.held and not was:
        return HELD_NOTE
    if saved and was and mem.on:
        return SAVED_NOTE
    return ""


def keep_turn(mem, line, answer, learn=True):
    """Every question and answer goes to the day file the moment it is shown (task b580251c, Phil 12-27: after a
    crash ANI remembered one thing). learn=False: a line that gave ANI a name, not a fact about the person."""
    note = save_note(mem, mem.save_turn(line, answer, learn=learn))
    if note:
        print("\n" + note)


ENGINE_STOPPED = "(ANI's chat engine stopped before this was answered.)"


def chat(mem):
    try:
        return _chat(mem)
    finally:
        restore()                           # however the chat ends, the terminal shows typed keys again
        transcript_turn(mem)                # the last turn of the chat goes to the transcript when it is on
        KEEPING[0] = False


def _chat(mem):
    history = []
    mem.name_note = ""                      # "OK, Bob is on your list of names.": for one line only
    system = lambda: {"role": "system", "content": system_text(mem.names()) + mem.for_model() +
                      ("\n" + mem.name_note if mem.name_note else "")}
    if mem.state == "first" and mem.on and not mem.can_save:
        print("\nNote: ANI's memory could not be set up, so this chat will not be remembered.")
    elif mem.state == "locked":
        print("\n" + LOCKED)
        print("This chat will not be remembered. If you want me to begin a new memory, type: start fresh")
    elif mem.state == "known":
        name = mem.name()
        mem.last_ani = "Hi %s, good to see you again." % name if name else ""
        sys.stdout.write("\nHi %s, good to see you again. " % name if name else "\nHi, good to see you again. ")
        sys.stdout.flush()
        if mem.recent:
            hold()                          # keys typed during this greeting start the first prompt line
            try:
                said = ask([system(), {"role": "user", "content":
                     'I have just come back. In one short sentence that starts with "Last time we chatted about", '
                     'say what our most recent earlier chat was about. Say only that one sentence.'}], limit=40, one_line_only=True)
                if said and said[-1] not in ".!?":
                    sys.stdout.write(".")
            except (OSError, KeyboardInterrupt):
                pass
    transcript_turn(mem)
    if KEEPING[0]:
        print("\n" + TRANSCRIPT_NOTE)
        del SHOWN[:]
    while True:
        transcript_turn(mem)
        try:
            # Keys typed while the last answer was coming: not shown then, not lost; they start this line, and the
            # person finishes it and presses Enter. Nothing typed mid-answer is sent by itself.
            typed = release()
            line = (edit("\n> ", typed) if typed else input("\n> ")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        mem.name_note = ""
        if not line:
            continue
        mem.tr_line = line
        p = plain(line)
        if p in ("exit", "quit") and line.startswith("/"):
            return 0
        if p.split()[:1] == ["transcript"] and line.startswith("/"):
            print("\n" + transcript_cmd(mem, " ".join(p.split()[1:])))
            continue
        if p.startswith("memory") and line.startswith("/"):
            try:
                show_memory(mem, line[7:].strip())
            except OSError:
                print("\nI could not open that part of my memory.")
            continue
        if "forget everything" in p or (p == "forget" and line.startswith("/")):
            # Never a wipe: people say this while talking about something else (task c03b3ea8).
            print("\nI can't erase my memory myself. To delete it, uninstall ANI and remove its memory too.")
            continue
        if mem.state == "locked" and p == "start fresh":
            print("\nI will begin a new memory. The memories I can't open are kept, set aside, not deleted.")
            try:
                sure = input("Type yes to start fresh, or anything else to leave things as they are: ")
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            if plain(sure) == "yes":
                mem.set_aside()
                mem.state = "first"             # nothing of the old memory is in the way now: what was said in
                mem.flush()                     # this chat while it was locked starts the new memory
                print("\nStarting again with a new memory...")
                return RESTART
            print("\nNothing was changed.")
            continue
        hold()                              # from here to the next prompt typed keys are kept, not shown
        prev = history[-1]["content"] if history else ""
        got = None
        if p not in ("who are you", "what are you") and model_question(line):
            got = MODEL_ANSWER, "fixed"     # what ANI is built on: the governor's fixed line, never the prompt's
        elif p not in ("who are you", "what are you") and worth_asking(line, prev):
            # No fixed rule took it, and it may be a command to ANI in the person's own wording (task 15bfb51d).
            try:
                got = intent_reply(mem, line, prev)
            except KeyboardInterrupt:       # Ctrl+C while the model restates: stops this turn, as for an answer
                print()
                continue
        if got:
            answer = got[0]
            print("\n" + answer)
        elif p in ("who are you", "what are you"):
            answer = INTRO                  # the approved wording, word for word
            print("\n" + answer)
        else:
            print()
            try:
                answer = ask([system()] + trimmed(history + [{"role": "user", "content": line}]))
            except KeyboardInterrupt:
                print()
                continue
            except OSError:
                print("ANI's chat engine stopped. Close this window and start ANI again.")
                mem.save_turn(line, ENGINE_STOPPED)     # the question is kept even though no answer came
                return 1
            print()
        history += [{"role": "user", "content": line}, {"role": "assistant", "content": answer}]
        keep_turn(mem, line, answer, learn=not mem.name_note)   # a line naming ANI is not a fact about the person


if __name__ == "__main__":
    sys.exit(main())
