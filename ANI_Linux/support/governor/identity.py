"""ANI's own identity record, /memory/self.json.age (V1-MEMORY-IAM-PLAN section 3; review item 1).

    {"type": "machine", "names": [["ANI", 0]], "born": "...", "version": "...", "pod_key_fingerprint": ""}

names is ANI's list of names (Phil 2026-12-28 20:55, v1): [name, usage] pairs, in the order they were given. The
first is the name ANI uses for itself; any of them is acceptable to be called by. A rename request only ADDS a name
to the end (add_name). The usage column is kept for later: nothing counts, sorts or weights it in v1.
version is the ANI version that made the record; pod_key_fingerprint stays empty until the pod key (DECISIONS 12-15)
exists (plan item 6). A record from before the list (given_name / name / pending / chosen_at) is read once into it.
A name is one word: 1-20 letters (any script), with at most one inner hyphen or apostrophe; never a common word.
Encrypted with ANI's key, like the person's memory. Standard library only.
"""
import contextlib
import json
import os
import re
import threading

import memory

try:
    import fcntl
except ImportError:                 # not on Windows; ANI's pod is Linux
    fcntl = None
_THREADS = threading.Lock()         # one process's threads (the window and the API thread)

DEFAULT = {"type": "machine", "names": [["ANI", 0]], "born": "", "version": "", "pod_key_fingerprint": ""}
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
    rec = dict(DEFAULT, names=[["ANI", 0]])
    if os.path.exists(path()):
        got = json.loads(memory.decrypt(path()))           # OSError / ValueError reach the caller: hands off
        rec.update({k: got[k] for k in DEFAULT if k in got})
        if "names" not in got:      # before the list: the name ANI used, then the one the person gave if it differs
            old = [got.get("name") or "ANI", valid_name(got.get("given_name"))]
            rec["names"] = [[n, 0] for n in dict.fromkeys(n for n in old if n)]
    return rec


@contextlib.contextmanager
def _locked():
    """One writer at a time for the load-modify-save in add_name: a rename from the phone (API thread) and one from
    the window at the same moment must both land (trailblazer review 3, task a4c685e2). flock covers the console
    and API containers that share /memory; the thread lock covers one process."""
    os.makedirs(memory.MEM, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(memory.MEM, ".self.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if fcntl:
            fcntl.flock(fd, fcntl.LOCK_EX)
        with _THREADS:
            yield
    finally:
        os.close(fd)


def save(rec):
    os.makedirs(memory.MEM, mode=0o700, exist_ok=True)
    memory.encrypt_to(path(), json.dumps({k: rec[k] for k in DEFAULT}, ensure_ascii=False) + "\n")


def first_run(version=""):
    """Write the record once, at the first run. True when it was written now."""
    if os.path.exists(path()):
        return False
    save(dict(DEFAULT, born=memory.stamp(), version=str(version or "")))
    return True


def current():
    """The record to use now; the default when there is none or it cannot be opened (never written here)."""
    try:
        return load()
    except (OSError, ValueError):
        return dict(DEFAULT)


def names():
    """ANI's names, in list order; the first is the one it uses."""
    return [str(n[0]) for n in current().get("names") or [] if n] or ["ANI"]


def add_name(word):
    """A rename request: the name goes on the END of the list, if it is not on it already (any case). Returns the
    name as listed, or "" when the word is not one acceptable name. A record that cannot be read or written raises (OSError,
    ValueError), so the caller can say why."""
    name = valid_name(word)
    if not name:
        return ""
    with _locked():
        rec = load()
        have = [str(n[0]) for n in rec["names"] if str(n[0]).lower() == name.lower()]
        if not have:
            rec["names"] = rec["names"] + [[name, 0]]
            save(rec)
    return have[0] if have else name


# The person gives ANI a name, in their own typed turn: "I'll call you Sol", "your name is Sol", "I name you Sol".
GIVE = re.compile(r"^\s*(?:(?:i(?:'ll| will| am going to|'m going to)|let me|let's|can i|may i|i want to|i'd like to)\s+"
                  r"(?:call|name)\s+you|i\s+(?:call|name)\s+you|your\s+(?:new\s+)?name\s+(?:is|will\s+be|should\s+be)(?:\s+now)?|"
                  r"i(?:\s+want|'d\s+like|\s+would\s+like)\s+your\s+(?:new\s+)?name\s+to\s+be|"   # Phil 12-27, unsaved (12-29)
                  r"from\s+now\s+on\s+you(?:'re|\s+are)(?:\s+called)?)\s+([^\W\d_][^\s.,!?]*)\s*[.!?]*\s*$", re.I)


def given_word(text):
    """The name in "I'll call you Sol" (the raw word, not yet validated), or ""."""
    t = str(text or "").strip()
    m = GIVE.match(t)
    if not m:
        return ""
    if t.endswith("?") and not re.match(r"(?i)(can|may)\s+i\b", t):   # "your name is Sol?" asks, it does not name
        return ""
    return m.group(1)
