"""The person's line as ONE function call (Phil 2026-12-27 00:28 to 00:37, task 15bfb51d).

"I want your name to be Bob" and "How about Bob?" matched no fixed rename wording, went to the model, and the model
refused or only played along. Phil: do not hand-write a pattern for every wording. "We have the model as a fixed
machine": when a line matches no fixed rule, the governor asks the model to restate it as one line of pseudocode,
chosen from the governor's own menu, each function naming what it acts on:

    rename(target="agent", name="Bob")   rename(target="user", name="Phillip")
    quit()   stop()   version()   internet("on")   internet("off")   none()

The model only restates. Nothing it writes is ever run: the governor reads the reply as text, loosely (case, spacing,
rename / rename-agent / rename_agent), looks the function up in REGISTRY, and a known one runs the governor's OWN
fixed handler (the same ones the fixed wordings reach). An unknown function goes to the normal answer path and its
name is written to the wanted-functions list. The model never decides and never refuses a rename itself.

Measured 2026-12-27 with ANI's own model (Gemma 3n E2B Q4_K_M, temperature 0, 30 command wordings and 32 ordinary
questions; workshop projects/ani/live-runs/intent-call-20261227): Phil's pseudocode wording was the best of three:
27 of 30 commands exact, but 3 of 32 ordinary questions fired a function ("what is the latest version of Ubuntu" ->
version()) and each call cost 1.6 s on 4 cores. So the model is NOT asked on every line. Two plain checks stand
around it:

  worth_asking()  before: only a short line that touches one of the menu's subjects (a name, leaving, stopping, the
                  version, the internet), or a short answer right after ANI asked for a name.
  accept()        after: the call must fit the person's own words. A name must be written in their line; a rename
                  of ANI needs "you" in the line (or ANI's own name question before it), a rename of the person
                  needs "I / me / my"; version() needs "you"; internet() needs the word internet, online or offline.
                  An order that names nobody ("go by Bob") is not acted on (Phil 2026-12-28 20:55: no OFFER question).

A call that fails a check is treated as none(): a missed command goes to the model as before, which is the lesser
fault (a quit(), stop() or rename() fired on an ordinary question is worse than a missed one).
"""
import json
import os
import re

import identity
import memory

# The governor's menu. handler: the fixed governor code that runs it (governor.Governor.intent_reply reads this).
# specialist: for later (DECISIONS 2026-12-27 00:35): the name of a specialist that takes the call instead of
# governor code. None everywhere today; nothing reads a value other than None yet, and no specialist is built.
REGISTRY = {
    "rename":   {"handler": "rename",   "specialist": None, "acts_on": ("agent", "user")},
    "quit":     {"handler": "quit",     "specialist": None, "acts_on": ("chat",)},
    "stop":     {"handler": "stop",     "specialist": None, "acts_on": ("agent",)},
    "version":  {"handler": "version",  "specialist": None, "acts_on": ("agent",)},
    "internet": {"handler": "internet", "specialist": None, "acts_on": ("agent",)},
    "none":     {"handler": None,       "specialist": None, "acts_on": ()},
}

MENU = ('rename(target="agent", name="...")   give the assistant itself a new name\n'
        'rename(target="user", name="...")    the person tells their own name or what to call them\n'
        'quit()        the person wants to leave, close or exit this chat program, or asks how to\n'
        'stop()        the person wants to stop or shut down this assistant program, or asks how to\n'
        'version()     the person asks which version the assistant is, or whether it is up to date\n'
        'internet("on") / internet("off")    turn the assistant\'s internet access on or off\n'
        'none()        anything else: a question, a chat, a request for information or advice')
SYSTEM = ("You turn what a person says to their assistant program into one line of pseudocode. "
          "Use only these functions:\n" + MENU + "\nWrite the one line and nothing else.")
USER = '%sThe person says: "%s"\nHow would you write this as a single line of pseudocode?'
PREV = 'The assistant just said: "%s"\n'

MAX_LINE = 120
_SUBJECT = re.compile(
    r"\b(?:name[ds]?|rename|call(?:ed)?|go(?:es)? by|address(?:ed|ing)? (?:me|you|as)|refer(?:ring)? to (?:me|you)|quit|exit|leave|close|get out|log ?out|log ?off|stop|shut|"
    r"version|up to date|update[ds]?|latest|newest|internet|online|offline)\b", re.I)
_YOU = re.compile(r"\b(?:you|your|yours|yourself|u|ur)\b", re.I)
_ME = re.compile(r"\b(?:i|i'm|im|i'd|me|my|mine|myself)\b", re.I)
_NET = re.compile(r"\b(?:internet|online|offline)\b", re.I)
_CAP_WORD = re.compile(r"(?<=\s)[A-Z][^\W\d_]+")
# ... or by saying how to name it ("To give me a name, type: I'll call you NAME."): the next short line is the name
# just as much ("How about Bob?", task be2442f1: the model said "Okay, Bob" and nothing was renamed).
# "What would you like to call me?" asks for a name as much as "What name ...?", and "You can name me whatever you
# like." invites one with no question at all (replay 12-30 row 5, 3 runs, task 898da257).
# "call me" only: "What should I call you?" is ANI asking the PERSON's name, and the next line ("Phil") must not
# rename ANI (gonk 0.3.7 re-check 7b2aa896; also "Would you like me to call you a taxi?" -> "Yes, Sam").
_NAME_ASKED = re.compile(r"\b(?:name|call me)\b[^?]*\?\s*$|\bto give me a name\b[^?\n]*$|"
                         # not "You can call me ANI.": that tells its name, it does not ask for one (trailblazer 12-30)
                         r"\b(?:you can|you may|feel free to) (?:re)?name me\b|"
                         r"\bcall me (?:whatever|anything|what(?:ever)? you)\b|"
                         # anywhere in the answer, not only its last sentence: "Please let me know what you would like
                         # to call me. I will try my best ..." (trailblazer replay 12-30 run3 row 5)
                         r"\bwhat (?:name )?you(?:'d| would) like to (?:call|name) me\b", re.I)
# The person's own previous line asked to name ANI ("can I name you something else?", "what should I call you?"):
# the next short line is the name, whatever ANI's answer said (trailblazer 12-30 run3 row 5: the answer had no
# question and "How about Bob?" was taken as the person's name). Keyed on the person's words, not ANI's wording.
_ASKS_TO_NAME = re.compile(
    # Not a bare "what should I call you?" / "can I call you?": those mostly ASK ANI's name (or offer a phone call),
    # and "Phil" / "Thanks, Sam" after ANI's "You can call me ANI." renamed ANI (gonk 0.3.8 re-check 5cc0f888).
    r"\b(?:can|could|may|should|shall) i (?:"
    r"rename you(?: (?:something|anything)(?: else)?| (?:by )?(?:a |another |a different |a new )?name)?|"
    r"(?:name|call) you (?:(?:something|anything)(?: else)?|(?:by )?(?:a |another |a different |a new )?name))"
    r"\s*\?\s*$", re.I)
# ANI's answer ends by asking the PERSON's name back ("I'm ANI. What's your name?", "And you?"): the next short line
# is the person's name, never ANI's, even when the person's own line was "What should I call you?" (which mostly
# asks ANI's name, not to rename it; trailblazer review of f3b72d7, 12-30).
_ASKS_BACK = re.compile(r"\b(?:your (?:own )?name|call you|and you|about you|and yours|who are you|who you are)\b[^?]*\?\s*$", re.I)
# Lines the governor adds after the model's answer (verify.py's "Let me verify that." question, the internet-off
# reason): the model's own last line is the one that asked for a name, not these (replay 12-30 row 6, task 898da257).
# Only the paragraphs the governor appends, from the end: a model answer that itself says "My internet is off right
# now, so ... What would you like to call me?" keeps its question (gonk 7b2aa896).
_GOV_PARA = re.compile(r"(?:Let me verify that\.|My internet is (?:off|turned off)\b)")


def _own(prev):
    """ANI's answer without the governor's trailing paragraphs."""
    paras = (prev or "").rstrip().split("\n\n")
    while len(paras) > 1 and _GOV_PARA.match(paras[-1].strip()):
        paras.pop()
    return "\n\n".join(paras)
_HINT = re.compile(r"\bto give me a name\b[^?\n]*$", re.I)
_CALL = re.compile(r"([A-Za-z][A-Za-z0-9 _-]{0,40}?)\s*\((.*?)\)", re.S)

WANTED = os.environ.get("ANI_WANTED_FILE", os.path.join(memory.MEM, "wanted-functions.jsonl"))


def asked_name(prev, asked=""):
    """True when ANI's last answer ended by asking for a name ("What name would you like me to use?") or by saying
    how to give it one, or when the person's own previous line (asked) asked to name ANI."""
    own = _own(prev)[-200:]
    if _ASKS_BACK.search(own):
        return False
    return bool(_NAME_ASKED.search(own) or _ASKS_TO_NAME.search(" ".join((asked or "").split())))


def worth_asking(line, prev="", asked=""):
    """True when the line may be a command to ANI itself, so the model is asked to restate it. Plain subject words,
    not wordings: which wording it is stays the model's work."""
    line = (line or "").strip()
    if not line or len(line) > MAX_LINE or "\n" in line or "://" in line:
        return False
    if asked_name(prev, asked) and len(line.split()) <= 4:
        return True
    if _SUBJECT.search(line):
        return True
    return bool(_YOU.search(line) and _CAP_WORD.search(line))       # "can you be Bob", "from now on you are Bob"


def messages(line, prev="", asked=""):
    named = asked_name(prev, asked)
    prev = " ".join(_own(prev).split())[-200:].replace('"', "'")
    ctx = PREV % prev if named else ""
    return [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": USER % (ctx, " ".join(line.split()).replace('"', "'"))}]


def read(text):
    """The model's reply as (function, args): the name(...) it opens with, read loosely. The name is lower-cased and
    "-" and spaces become "_"; rename_agent / rename-user carry the target in the name. A bare word ("quit") is
    taken as that function. ("", {}) when nothing can be read. Nothing here is run."""
    text = (text or "").strip().strip("`").strip()
    if re.search(r"\bnone\s*\(", text):          # 'internet("on") and none() "is Dr. Bell online"': a reply that also
        return "none", {}                       # says none() is no command, whatever it opens with
    m = _CALL.match(text)                       # the call opens the reply; text that only holds one further in is not read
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


def person_name(name):
    """The name as the person's own name would be kept ("Phil", "Sam Smith", "Dr. Bell"): memory's own rule for
    "my name is NAME" must read exactly this name, else ""."""
    got = memory.find_name("my name is %s" % name) if name else None
    return got[0] if got and got[0].lower() == name.lower() else ""


def _written(name, line):
    """The name as the person wrote it in their own line (a whole word), else ""."""
    m = re.search(r"(?<![^\W\d_])%s(?![^\W\d_])" % re.escape(name), line, re.I) if name else None
    return m.group(0) if m else ""


def accept(fn, args, line, prev="", asked=""):
    """The call the governor will act on, or None. (function, args) with the name checked against the person's own
    words. See the module text for the rules; every refusal here means "answer as usual"."""
    if fn not in REGISTRY or REGISTRY[fn]["handler"] is None:
        return None
    if fn == "rename":
        target, written = args.get("target"), _written(args.get("name", ""), line)
        if target not in REGISTRY["rename"]["acts_on"]:
            return None
        name = identity.valid_name(written)     # one word: every name ANI can take, most names of people
        if not name and target == "user":
            name = person_name(written)         # "Dr. Bell", "Sam Smith": a person's name may be more than one word
        if not name:
            return None
        answering = asked_name(prev, asked) and len(line.split()) <= 4
        # Right after ANI said how to give it a name, or the person asked to name ANI, a short line that says
        # nothing about the person names ANI, whichever target the model wrote (the hint's "I'll call you NAME" made
        # it write "user", task be2442f1; "How about Bob?" after "can I name you something else?", 12-30 run3).
        if (target == "user" and answering and not _ME.search(line)
                and (_HINT.search((prev or "")[-200:]) or _ASKS_TO_NAME.search(" ".join((asked or "").split())))):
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
    """A function the model proposed that the governor does not have: its name goes on the wanted list (a backlog
    for people to read, Phil 00:33). Only the name and the time, never what the person typed. Never raises."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,40}", fn or ""):
        return False
    try:
        with open(WANTED, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": when, "function": fn}) + "\n")
        return True
    except OSError:
        return False
