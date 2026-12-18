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
import hashlib
import hmac
import json
import os
import re
import secrets
import time

DIR = os.environ.get("ANI_PAIRING_DIR", "/pairing")
CODE_LIFE = 300           # seconds a pairing code stays good
CODE_TRIES = 5            # wrong guesses before the code is thrown away
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,39}$")


def _path(name):
    return os.path.join(DIR, name)


def _load(name, default):
    try:
        with open(_path(name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(name, data):
    os.makedirs(DIR, exist_ok=True)
    tmp = _path(name + ".new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, _path(name))


def _hash(s):
    return hashlib.sha256(s.encode()).hexdigest()


OWNER = "owner"


def new_code(now=None, user_id=None, user=None):
    """Console /pair: a fresh 6-digit code (replaces any earlier one) for the person `user_id` (or `user`; default the
    owner). Returns the code to show the person. The token the code buys belongs to that person and no one else.
    Only the console and the host call this: the API has no way to issue a code (review item 4)."""
    code = "%06d" % secrets.randbelow(1_000_000)
    _save("code.json", {"hash": _hash(code), "expires": (now or time.time()) + CODE_LIFE, "tries": 0,
                        "user_id": str(user_id or user or OWNER)})
    return code


def pair(code, client, now=None):
    """API POST /v1/pair. Returns (token, None) or (None, reason). The code works once."""
    client = str(client or "").strip()
    if not NAME_OK.match(client):
        return None, "client name: 1-40 letters, digits, spaces, dot, dash or underscore"
    c = _load("code.json", None)
    now = now or time.time()
    if not c or now > c.get("expires", 0):
        return None, "no pairing code is active: type /pair in the ANI console first"
    if not hmac.compare_digest(c["hash"], _hash(str(code or "").strip())):
        c["tries"] = c.get("tries", 0) + 1
        if c["tries"] >= CODE_TRIES:
            os.remove(_path("code.json"))
            return None, "wrong code too many times: type /pair again for a new code"
        _save("code.json", c)
        return None, "wrong code"
    os.remove(_path("code.json"))
    token = secrets.token_urlsafe(32)
    clients = [x for x in _load("clients.json", []) if x["name"] != client]
    clients.append({"name": client, "token_sha256": _hash(token), "paired": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "user_id": c.get("user_id") or OWNER})     # from the code, never from the client's request
    _save("clients.json", clients)
    return token, None


def binding(header):
    """(client name, person id) for an Authorization header, or (None, None). A token with no person (paired before
    tokens were bound) is the owner's."""
    if not header or not header.startswith("Bearer "):
        return None, None
    h = _hash(header[7:].strip())
    for x in _load("clients.json", []):
        if hmac.compare_digest(x["token_sha256"], h):
            return x["name"], x.get("user_id") or x.get("user") or OWNER
    return None, None


def client_for(header):
    """The paired client's name for an Authorization header, or None."""
    return binding(header)[0]


def user_for(header):
    """The person a paired client acts as, or None when the header is not a paired client's. Clients paired before
    codes named a person were paired by the owner at the console, so they act as the owner."""
    return binding(header)[1]


def clients():
    return [{"name": x["name"], "paired": x["paired"], "user_id": x.get("user_id") or x.get("user") or OWNER}
            for x in _load("clients.json", [])]


def unpair(name):
    cl = _load("clients.json", [])
    keep = [x for x in cl if x["name"] != name]
    _save("clients.json", keep)
    return len(keep) != len(cl)
