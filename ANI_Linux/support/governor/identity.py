"""ANI's own identity record, /memory/self.json.age (V1-MEMORY-IAM-PLAN section 3; review item 1).

    {"type": "machine", "given_name": "ANI", "name": "ANI", "chosen_at": "", "pending": false, "born": "...",
     "version": "...", "pod_key_fingerprint": ""}

given_name is what the person called ANI; name is the name ANI uses. Both start as "ANI". version is the ANI version
that made the record; pod_key_fingerprint stays empty until the pod key (DECISIONS 12-15) exists (plan item 6).
  give(rec, word)    the person gives ANI a name ("I'll call you Sol"). Only the person's own typed turn calls it.
                     Opens ONE choice.
  choose(rec, text)  the naming pass's answer. The governor accepts exactly "keep" (use the given name) or one
                     validated word, and only while a choice is open. Anything else, or a second answer, changes
                     nothing: model output can never rewrite the record on its own.
A name is one word: 1-20 letters (any script), with at most one inner hyphen or apostrophe; never a common word.
Encrypted with ANI's key, like the person's memory. Standard library only.
"""
import json
import os
import re

import memory

# ANI's name at the first run (plan open question 2, Phil to decide). ONE setting:
#   "ANI"     ANI is called ANI until the owner gives it a name ("I'll call you Sol").
#   "choose"  at the first run ANI picks its own name once (the same naming pass, nothing else can set it).
FIRST_NAME = "ANI"

DEFAULT = {"type": "machine", "given_name": "ANI", "name": "ANI", "chosen_at": "", "pending": False, "born": "",
           "version": "", "pod_key_fingerprint": ""}
NAME_RE = re.compile(r"[^\W\d_]{1,20}(?:['-][^\W\d_]{1,20})?")
MAX_NAME = 20


def path():
    return os.path.join(memory.MEM, "self.json.age")


def valid_name(word):
    """The word itself when it is one acceptable name, else ""."""
    w = str(word or "").strip()
    if len(w) > MAX_NAME or not NAME_RE.fullmatch(w) or w.lower() in memory.NOT_NAMES:
        return ""
    return w[:1].upper() + w[1:]


def load():
    """The record, or the default when there is none yet. A record that cannot be opened is never overwritten."""
    rec = dict(DEFAULT)
    if os.path.exists(path()):
        got = json.loads(memory.decrypt(path()))           # OSError / ValueError reach the caller: hands off
        rec.update({k: got[k] for k in DEFAULT if k in got})
    return rec


def save(rec):
    os.makedirs(memory.MEM, mode=0o700, exist_ok=True)
    memory.encrypt_to(path(), json.dumps({k: rec[k] for k in DEFAULT}, ensure_ascii=False) + "\n")


def first_run(mode=None, version=""):
    """Write the record once, at the first run. True when it was written now. In "choose" mode (FIRST_NAME) the new
    record has an open choice, so the governor's naming pass lets ANI pick its own name once."""
    if os.path.exists(path()):
        return False
    rec = dict(DEFAULT, born=memory.stamp(), pending=(mode or FIRST_NAME) == "choose",
               version=str(version or ""))
    save(rec)
    return True


def current():
    """The record to use now; the default when there is none or it cannot be opened (never written here)."""
    try:
        return load()
    except (OSError, ValueError):
        return dict(DEFAULT)


# The person gives ANI a name, in their own typed turn: "I'll call you Sol", "your name is Sol", "I name you Sol".
GIVE = re.compile(r"^\s*(?:(?:i(?:'ll| will| am going to|'m going to)|let me|let's|can i|may i|i want to|i'd like to)\s+"
                  r"(?:call|name)\s+you|i\s+(?:call|name)\s+you|your\s+(?:new\s+)?name\s+(?:is|will\s+be)(?:\s+now)?|"
                  r"from\s+now\s+on\s+you(?:'re|\s+are)(?:\s+called)?)\s+([^\W\d_][^\s.,!?]*)\s*[.!?]*\s*$", re.I)
# The person asks ANI's name.
ASK = re.compile(r"^\s*(?:what(?:'s|\s+is)\s+your\s+name|what\s+(?:are\s+you\s+called|should\s+i\s+call\s+you|"
                 r"do\s+i\s+call\s+you|do\s+you\s+call\s+yourself)|do\s+you\s+have\s+a\s+name|who\s+are\s+you\s+called)"
                 r"\s*[?.!]*\s*$", re.I)


def given_word(text):
    """The name in "I'll call you Sol" (the raw word, not yet validated), or ""."""
    t = str(text or "").strip()
    m = GIVE.match(t)
    if not m:
        return ""
    if t.endswith("?") and not re.match(r"(?i)(can|may)\s+i\b", t):   # "your name is Sol?" asks, it does not name
        return ""
    return m.group(1)


def naming_prompt(rec):
    """The one naming pass: the model may answer only "keep" or one name; choose() enforces it."""
    if rec.get("given_name") and rec["given_name"] != rec.get("name"):
        ask = ("The person you work for would like to call you %s. If you are happy with that name, reply with the "
               "single word keep. If you would rather have another name, reply with that one name only."
               % rec["given_name"])
    else:
        ask = ("Choose a name for yourself, the name the person you work for will call you. Reply with one name "
               "only, one word, or with the single word keep to stay %s." % rec.get("name", "ANI"))
    return [{"role": "system", "content": "You are being named. Reply with exactly one word and nothing else."},
            {"role": "user", "content": ask}]


def give(rec, word):
    """The person names ANI. Returns the new record, or None when the word is not one acceptable name."""
    name = valid_name(word)
    if not name:
        return None
    rec = dict(rec, given_name=name, pending=True)
    save(rec)
    return rec


def choose(rec, text):
    """The naming pass's answer. Returns the new record, or None when nothing changed (no open choice, or an answer
    that is not exactly "keep" or one acceptable name)."""
    if not rec.get("pending"):
        return None
    t = str(text or "").strip().rstrip(".!").strip().strip('"\'')
    name = rec["given_name"] if t.lower() == "keep" else valid_name(t)
    if not name:
        return None
    rec = dict(rec, name=name, pending=False, chosen_at=memory.stamp())
    save(rec)
    return rec
