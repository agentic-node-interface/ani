"""ANI pairing, version 1: how any program (a "client" or "connector") gets permission to use this ANI's API.

Works like pairing a Bluetooth device (Phil, 2026-12-14 18:00):
  1. The person types /pair in the ANI console. ANI shows a 6-digit code, good for 5 minutes and one use.
  2. The person types that code into the client.
  3. The client sends it once to POST /v1/pair with its own name, and gets back a token.
  4. The client stores the token and sends it on every request: "Authorization: Bearer <token>".
Nothing is pre-paired: a fresh ANI trusts no client until its owner pairs one. ANI keeps only a SHA-256 hash of each
token, never the token. /paired lists clients, /unpair <name> removes one.

Each token belongs to one person (plan item 8, task d7f75b03): `/pair` binds it to the person at the console, `/pair NAME`
to NAME. The person's id is stored next to the token hash; the API answers that token only from that person's memory and
tool list, and never reads a person from the request. Tokens paired before this change have no person: they are the
owner's.

State lives in one folder (/pairing in the pod, a volume shared by the console and the API). Standard library only.
"""
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time

try:
    import fcntl
except ImportError:                 # not on Windows; ANI's pod is Linux
    fcntl = None
_THREADS = threading.Lock()         # flock is per open file: this covers threads of one process on any system

DIR = os.environ.get("ANI_PAIRING_DIR", "/pairing")
CODE_LIFE = 300           # seconds a pairing code stays good
CODE_TRIES = 5            # wrong guesses before the code is thrown away
RATE, RATE_WINDOW = 10, 60    # at most this many POST /v1/pair tries, right or wrong, in this many seconds
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}$")
BUSY = "too many pairing tries: wait a minute, then try again"


def _path(name):
    return os.path.join(DIR, name)


@contextlib.contextmanager
def _locked():
    """One writer at a time across the console and the API (two containers, one shared folder): every read-modify-
    write below runs under this lock, so parallel wrong guesses cannot each read the same try count, and an unpair
    cannot be undone by a pairing that read the list first (task f1018f95)."""
    os.makedirs(DIR, exist_ok=True)
    fd = os.open(_path(".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if fcntl:
            fcntl.flock(fd, fcntl.LOCK_EX)
        with _THREADS:
            yield
    finally:
        os.close(fd)                    # closing the descriptor lets the lock go


def _load(name, default):
    try:
        with open(_path(name)) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) or default is None else default


def _save(name, data):
    os.makedirs(DIR, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=name + ".", suffix=".new", dir=DIR)     # 0600, a name of its own
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, _path(name))
    except BaseException:
        _remove(tmp)
        raise


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _hash(s):
    return hashlib.sha256(s.encode()).hexdigest()


def _event(kind, **fields):
    """One line in ANI's event log (ids and counts only, never a client name or a code). Pairing is the way in to a
    person's memory, so every code, pairing and unpairing leaves a trace (task 273efc3a). Never stops pairing."""
    try:
        import events
        events.record(kind, **fields)
    except Exception:
        pass


OWNER = "owner"


def new_code(now=None, user_id=None, user=None, generation=""):
    """A fresh 6-digit code (replaces any earlier one) for the person `user_id` (or `user`; default the owner).
    Returns the code to show the person. The token the code buys belongs to that person and no one else.
    `generation` is that person's `created` stamp in users.json: the token is good only while the same record is
    there, so a new person who later gets the same name is not reachable with it (task 1b7d38bb).
    Only the console and the host call this: the API has no way to issue a code (review item 4)."""
    code = "%06d" % secrets.randbelow(1_000_000)
    uid = str(user_id or user or OWNER)
    with _locked():
        _save("code.json", {"hash": _hash(code), "expires": (now or time.time()) + CODE_LIFE, "tries": 0,
                            "user_id": uid, "user_gen": str(generation or "")})
    _event("pair_code", person=uid)
    return code


def pair(code, client, now=None):
    """API POST /v1/pair. Returns (token, None) or (None, reason). The code works once."""
    client = str(client or "").strip()
    if not NAME_OK.match(client):
        return None, "client name: 1-40 letters, digits, spaces, dot, dash or underscore"
    now = now or time.time()
    with _locked():
        recent = [t for t in _load("tries.json", []) if isinstance(t, (int, float)) and 0 <= now - t < RATE_WINDOW]
        if len(recent) >= RATE:
            return None, BUSY
        _save("tries.json", recent + [now])
        c = _load("code.json", None)
        if not isinstance(c, dict) or not isinstance(c.get("hash"), str) or now > c.get("expires", 0):
            return None, "no pairing code is active: type /pair in the ANI console first"
        if not hmac.compare_digest(c["hash"], _hash(str(code or "").strip())):
            c["tries"] = c.get("tries", 0) + 1
            if c["tries"] >= CODE_TRIES:
                _remove(_path("code.json"))
                _event("pair_refused", n=c["tries"])
                return None, "wrong code too many times: type /pair again for a new code"
            _save("code.json", c)
            return None, "wrong code"
        clients = [x for x in _load("clients.json", []) if isinstance(x, dict)]
        if any(x.get("name", "").lower() == client.lower() for x in clients):
            # The code stays good: the program can try again under another name. A second program must never
            # take over a paired one's name without a trace.
            return None, "a program called %s is already paired: pick another name, or /unpair it first" % client
        _remove(_path("code.json"))
        token = secrets.token_urlsafe(32)
        uid = c.get("user_id") or OWNER                     # from the code, never from the client's request
        clients.append({"name": client, "token_sha256": _hash(token), "paired": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "user_id": uid, "user_gen": c.get("user_gen") or ""})
        _save("clients.json", clients)
    _event("paired", person=uid)
    return token, None


def _find(header):
    if not header or not header.startswith("Bearer "):
        return None
    h = _hash(header[7:].strip())
    for x in _load("clients.json", []):
        if isinstance(x, dict) and hmac.compare_digest(str(x.get("token_sha256", "")), h):
            return x
    return None


def generation(header):
    """The `created` stamp the token's person had when the code was made ("" for the owner and for tokens paired
    before stamps), or None when the header is not a paired client's."""
    x = _find(header)
    return None if x is None else str(x.get("user_gen") or "")


def binding(header):
    """(client name, person id) for an Authorization header, or (None, None). A token with no person (paired before
    tokens were bound) is the owner's."""
    x = _find(header)
    if x is None:
        return None, None
    return x["name"], x.get("user_id") or x.get("user") or OWNER


def client_for(header):
    """The paired client's name for an Authorization header, or None."""
    return binding(header)[0]


def user_for(header):
    """The person a paired client acts as, or None when the header is not a paired client's. Clients paired before
    codes named a person were paired by the owner at the console, so they act as the owner."""
    return binding(header)[1]


def clients(user_id=None):
    """Paired programs; with `user_id`, only that person's."""
    out = [{"name": x["name"], "paired": x["paired"], "user_id": x.get("user_id") or x.get("user") or OWNER}
           for x in _load("clients.json", []) if isinstance(x, dict)]
    return [c for c in out if user_id is None or c["user_id"] == user_id]


def unpair(name, user_id=None):
    """Remove the paired program called `name`. With `user_id`, only when it is that person's. True when removed."""
    with _locked():
        cl = [x for x in _load("clients.json", []) if isinstance(x, dict)]
        gone = [x for x in cl if x["name"] == name
                and (user_id is None or (x.get("user_id") or x.get("user") or OWNER) == user_id)]
        if gone:
            _save("clients.json", [x for x in cl if x not in gone])
    for x in gone:
        _event("unpaired", person=x.get("user_id") or x.get("user") or OWNER)
    return bool(gone)


def remove_person(user_id):
    """ani-users remove: every program paired as this person stops working, and a code waiting for them is thrown
    away. Returns how many programs were removed. Nothing here if the pairing folder is not there."""
    if not os.path.isdir(DIR):
        return 0
    with _locked():
        cl = [x for x in _load("clients.json", []) if isinstance(x, dict)]
        keep = [x for x in cl if (x.get("user_id") or x.get("user") or OWNER) != user_id]
        if len(keep) != len(cl):
            _save("clients.json", keep)
        c = _load("code.json", None)
        if isinstance(c, dict) and (c.get("user_id") or OWNER) == user_id:
            _remove(_path("code.json"))
    for _ in range(len(cl) - len(keep)):
        _event("unpaired", person=user_id)
    return len(cl) - len(keep)
