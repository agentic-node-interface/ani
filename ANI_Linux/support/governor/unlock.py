"""Server mode: the memory key stays with the person (Phil 2026-12-24 14:25, task 763be999).

On a server the person does not sit at, the key to ANI's memory is never kept on the server's disk. The server
holds only the encrypted memory files. After every start the person's own paired device (the owner's) sends the
key over the encrypted way in (Tailscale or an ssh tunnel), and the API keeps it in a RAM-only folder (tmpfs, made
by run_pod.sh, mounted at the folder of memory.KEY) until ANI stops. Until then ANI answers without memory and
holds each turn in its own process (api._Held), writing them once memory is open.

  state()        "open" (the key is here), "locked" (memory exists, no key yet) or "new" (no memory and no key)
  unlock(text)   take the key the device sent: checked against the memory before it is kept
  new_key()      a server with no memory yet: make a key, keep it in RAM, give it to the device once to keep

ANI_KEY_MODE=person turns this on (run_pod.sh sets it in server mode). Anything else: the key is on this computer
(the desktop keyring, or Podman's store), as before, and nothing here is used.
"""
import os
import re
import subprocess
import threading
import time

import memory

KEY_RE = re.compile(r"AGE-SECRET-KEY-1[0-9A-Z]{58}")
KEYGEN = os.environ.get("ANI_AGE_KEYGEN", "/usr/bin/age-keygen")
TRIES_PER_MINUTE = 10           # the owner's token is already needed; this only slows a stolen one down

_lock = threading.Lock()
_tries = []


def person_mode():
    return os.environ.get("ANI_KEY_MODE", "") == "person"


def memory_files():
    """Every encrypted memory file, sorted: the owner's, other people's folders and the unresolved store."""
    out = []
    for d, _dirs, files in os.walk(memory.MEM):
        out += [os.path.join(d, f) for f in files if f.endswith(".age")]
    return sorted(out)


def state():
    if os.path.isfile(memory.KEY):
        return "open"
    return "locked" if memory_files() else "new"


def _busy():
    now = time.monotonic()
    _tries[:] = [t for t in _tries if now - t < 60]
    if len(_tries) >= TRIES_PER_MINUTE:
        return True
    _tries.append(now)
    return False


def _write(path, key):
    """The key, owner-only, in the RAM folder. O_EXCL on a fresh name: never through a link someone left there."""
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key + "\n")


def _opens(key_file, sample):
    done = subprocess.run([memory.AGE, "-d", "-i", key_file, sample], capture_output=True)
    return done.returncode == 0


def unlock(text):
    """(True, "") when memory is open with this key now; (False, why) otherwise. Never raises for a bad key."""
    if not person_mode():
        return False, "this ANI keeps its memory key on its own computer; there is nothing to unlock"
    m = KEY_RE.search(str(text or ""))
    if not m:
        return False, "that is not an ANI memory key (it starts with AGE-SECRET-KEY-1)"
    key = m.group(0)
    with _lock:
        if os.path.isfile(memory.KEY):
            try:
                with open(memory.KEY) as f:
                    same = KEY_RE.search(f.read())
            except OSError:
                same = None
            if same and same.group(0) == key:
                return True, ""
            return False, "memory is already open with another key"
        if _busy():
            return False, "too many tries; wait a minute"
        files = memory_files()
        trial = memory.KEY + ".try"
        try:
            _write(trial, key)
            if files and not _opens(trial, files[0]):
                return False, "that key does not open this memory"
            os.replace(trial, memory.KEY)
        except OSError as exc:
            return False, "the key could not be kept in memory here (%s)" % type(exc).__name__
        finally:
            try:
                os.remove(trial)
            except OSError:
                pass
    return True, ""


def new_key():
    """(key, "") for a server with no memory and no key yet: made here, kept in RAM, and given to the person's
    device once, to keep. (None, why) otherwise: a key is never made over memory that already exists."""
    if not person_mode():
        return None, "this ANI keeps its memory key on its own computer"
    with _lock:
        if state() != "new":
            return None, "this ANI already has memory or a key; send its key instead"
        try:
            done = subprocess.run([KEYGEN], capture_output=True)
        except OSError as exc:
            return None, "no key could be made (%s)" % type(exc).__name__
        m = KEY_RE.search(done.stdout.decode("ascii", "replace")) if done.returncode == 0 else None
        if not m:
            return None, "no key could be made"
        try:
            _write(memory.KEY, m.group(0))
        except OSError as exc:
            return None, "the key could not be kept in memory here (%s)" % type(exc).__name__
        return m.group(0), ""
