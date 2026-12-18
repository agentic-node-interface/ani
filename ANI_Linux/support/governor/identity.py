"""ANI's own identity record, /memory/self.json.age (V1-MEMORY-IAM-PLAN section 3; review item 1).

    {"type": "machine", "given_name": "ANI", "name": "ANI", "chosen_at": "", "pending": false, "born": "..."}

given_name is what the person called ANI; name is the name ANI uses. Both start as "ANI".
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

DEFAULT = {"type": "machine", "given_name": "ANI", "name": "ANI", "chosen_at": "", "pending": False, "born": ""}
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


def first_run():
    """Write the record once, at the first run. True when it was written now."""
    if os.path.exists(path()):
        return False
    rec = dict(DEFAULT, born=memory.stamp())
    save(rec)
    return True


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
