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
"""
import datetime
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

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
RECENT_ENTRIES = 12     # lines of the most recent day given to the model
ENTRY_CHARS = 220       # each of those lines is cut to this length
HISTORY_CHARS = 5000    # this session's chat given to the model, newest kept

INTRO = ("I am ANI, a chatbot running on your computer. Right now I can't see any of your files or reach the "
         "internet. I can only chat with you here. You can give me permission to do more later.")
LOCKED = "I have memories from before, but I can't open them right now. I can still chat, and I won't touch them."

SYS = (
    'Your name is ANI. You are a chatbot running on this computer. You cannot see any files on this computer and '
    'you cannot reach the internet. You can only chat with the person here. Answer the question that was asked. '
    'Keep every answer short: one to three sentences, in plain words. Do not use lists, bullet points, headings '
    'or bold text unless the person asks for them. Give a longer answer only when the person asks you for more '
    'detail. Stop as soon as the answer is complete: never add a closing line, a suggestion or a question after '
    'it. Do not introduce yourself unless asked. If asked who you are or what you are, say exactly: "' + INTRO +
    '" Add nothing to that. If asked how to give you permission, or how to let you do more, say: "That is coming '
    'soon. For now I can only chat." If asked your name, say: "I am ANI." If asked what ANI stands for, say: '
    '"Agentic Node Interface." Only if the person asks what you are built on, which model you are, or who made '
    'the model, say: "I am ANI, built on the Gemma model from Google." Otherwise never mention Gemma or Google. '
    'Never say that your name is Gemma. You keep a memory of your chats with this person. It is stored encrypted '
    'on this computer and nowhere else. If the person wants you to forget them, tell them to type: forget '
    'everything'
)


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
        self.could_save_at_start = self.can_save   # False: the chat window said at the start it cannot remember
        self.held = []             # (you, ani, time) said but not on disk yet; written as soon as memory works
        self.facts_unwritten = False   # facts learned from a held turn, known for this chat, not on disk yet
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

    def writable(self):
        """Can this memory be written right NOW? Looked up each time, so a key that turns up in the middle of a chat
        is used. A locked memory is never written (its files are left exactly as they are)."""
        return self.state != "locked" and os.path.isdir(MEM) and os.path.isfile(KEY) and os.path.exists(AGE)

    def save_turn(self, you, ani):
        """Adds what was just said to today's file and any new facts to the facts file. Never drops a turn silently
        (Phil, 2026-12-23: "never leave a memory on the table"; same rule as governor/memory.py, tasks 3a525ec4 and
        26cd16b9): a turn that cannot be written now (no key, locked, a failed write) is HELD in this process with
        its own time and written, in order, the next time anything can be saved. Readable text still exists only in
        RAM, never on disk. Facts in a held turn are known for the rest of this chat at once. Returns True when
        everything said so far is on disk, False while something is held. Never raises for a failed write. Memory
        switched off (no memory volume when ANI started) holds nothing."""
        if not self.on:
            return False
        t = now_utc()
        self.held.append((you, ani, t))
        if self._learn(you, t):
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

    def _learn(self, you, t):
        """New facts in what the person said join the facts in RAM. Returns True when the facts changed."""
        new = find_facts(you)
        if not new:
            return False
        before = list(self.facts)
        for kind, text in new:
            if kind == "name":
                self.facts = [l for l in self.facts if parse(l)[1] != "name"]
            elif any(parse(l)[2].lower() == text.lower() for l in self.facts):
                continue
            self.facts.append("%s | %s | %s" % (stamp(t), kind, text))
        names = [l for l in self.facts if parse(l)[1] == "name"]
        notes = [l for l in self.facts if parse(l)[1] != "name"][-(MAX_FACTS - 1):]
        self.facts = names + notes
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
    print("\nWhat I remember about you:")
    if not mem.facts:
        print("  Nothing yet.")
    for l in mem.facts:
        ts, kind, text = parse(l)
        print("  %s (learned %s)" % ("Your name is " + text if kind == "name" else text, local(ts, "%d %b %Y")))
    days = mem.day_names()
    print("Days we chatted: %s" % (", ".join(days) if days else "none yet"))
    print('Type /memory and a day, such as /memory %s, to see it.'
          % (days[-1] if days else stamp()[:10]))


def heading(first):
    print("\n  ANI - Agentic Node Interface\n")
    if first:
        print("  ANI is a chatbot running on your computer.")
        print("  Right now it can't see any of your files or reach the internet. It can only chat with you here.")
        print("  You can give it permission to do more later.")
        print('  It remembers your chats, kept encrypted on this computer.')
        print("  Type a question and press Enter. Type /exit to quit.\n")
    print("  Starting, one moment...", flush=True)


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


def chat(mem):
    history = []
    system = lambda: {"role": "system", "content": SYS + mem.for_model()}
    if mem.state == "first" and mem.on and not mem.can_save:
        print("\nNote: ANI's memory could not be set up, so this chat will not be remembered.")
    elif mem.state == "locked":
        print("\n" + LOCKED)
        print("This chat will not be remembered. If you want me to begin a new memory, type: start fresh")
    elif mem.state == "known":
        name = mem.name()
        sys.stdout.write("\nHi %s, good to see you again. " % name if name else "\nHi, good to see you again. ")
        sys.stdout.flush()
        if mem.recent:
            try:
                said = ask([system(), {"role": "user", "content":
                     'I have just come back. In one short sentence that starts with "Last time we chatted about", '
                     'say what our most recent earlier chat was about. Say only that one sentence.'}], limit=40, one_line_only=True)
                if said and said[-1] not in ".!?":
                    sys.stdout.write(".")
            except (OSError, KeyboardInterrupt):
                pass
        print('\n  Type a question and press Enter. Type /exit to quit.')
    while True:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        p = plain(line)
        if p in ("exit", "quit") and line.startswith("/"):
            return 0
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
        if p in ("who are you", "what are you"):
            answer = INTRO          # the approved wording, word for word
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
                return 1
            print()
        history += [{"role": "user", "content": line}, {"role": "assistant", "content": answer}]
        note = save_note(mem, mem.save_turn(line, answer))
        if note:
            print("\n" + note)


if __name__ == "__main__":
    sys.exit(main())
