"""ANI's registry: one plain list of typed records of what is there (Phil, 2026-12-14: "some sort of" registry,
NOT a CMDB, "too much overhead"; "we need a struct list, like a struct").

The base model (any Gemma-class model) knows nothing about ANI and has no abilities of its own. Every ability is
tacked on by the governor as one Capability record with a verify tool, and the model learns what it can do only
from this list. Nodes are the same: one Node record each. Stored as one JSON file next to the memory, rebuilt by the
governor at start and when a tool refreshes it. No database, no service.
"""
import dataclasses
import enum
import datetime
import json
import os
import sys
import tempfile


class State(enum.IntEnum):
    """Phil, 2026-12-14, ordered; he may add more. The model may only USE a tool in TESTED."""
    ABSENT = 1        # not there: this version has no such tool
    PRESENT = 2       # there, but not enabled
    ENABLED = 3       # there and enabled, not (yet) passing its verify tool
    TESTED = 4        # there, enabled, and its verify tool passed just now
    USED = 5          # tested AND used for real at least once (last_used, use_count)


@dataclasses.dataclass
class Capability:
    name: str
    kind: str = "tool"            # tool | handoff | link | builtin
    enabled: bool = False         # the person allows it (permissions), or it is built in
    live: bool = False            # its verify tool passed just now
    verify_tool: str = ""         # what checks it; "" = no verify tool in this version
    reason: str = ""              # plain words from the verify tool
    last_checked: str = ""
    state: int = State.ABSENT
    last_used: str = ""
    use_count: int = 0
    meaning: str = ""             # what this tool actually means, in plain words
    config: dict = dataclasses.field(default_factory=dict)   # what it may do; its verify tool tests against this

    def set_state(self, absent=False):
        tested = self.enabled and self.live
        self.state = int(State.ABSENT if absent else State.USED if tested and self.use_count
                         else State.TESTED if tested else State.ENABLED if self.enabled else State.PRESENT)


@dataclasses.dataclass
class Node:
    name: str
    tailnet_name: str = ""
    has_ani_pod: bool = False
    reachable: bool = False
    last_seen: str = ""


# The capability list (Phil 14:11-14:14). Kinds and verify tools only; on/off and live come from the checks.
KNOWN = (
    ("memory", "builtin", "memory.Memory state"),
    ("situation", "builtin", "situation.facts"),
    ("internet", "tool", "capabilities.check_internet"),
    ("files", "tool", "capabilities.check_files"),
    ("computer", "tool", ""),
    ("claude", "handoff", ""),       # advocate console c: lines; not wired into the pod yet
    ("mistral", "handoff", ""),      # advocate console m: lines; not wired into the pod yet
    ("tailscale", "link", "situation.tailnet_status"),
    ("nodes", "link", "situation.ani_nodes"),
    ("web_search", "tool", ""),      # absent until a search backend exists (plan: SearXNG in the pod)
    ("web_fetch", "tool", "capabilities.check_internet"),   # read one public page (webpage.py)
)


# One plain file per tool in tools/<name>.toml (Phil, 2026-12-14: "just a list of files that it can go to"), like
# the fleet's topic contexts: the index (name, one-line meaning, state) is in every prompt; a tool's full file is
# read only on demand (get_tool_config). Each tool reads its own settings from its own file, by its own name.
TOOLS_DIR = os.environ.get("ANI_TOOLS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))


def tool_file(name):
    """(meaning, config) from tools/<name>.toml, or ("", {}) when there is no such file."""
    import tomllib
    try:
        with open(os.path.join(TOOLS_DIR, name + ".toml"), "rb") as f:
            d = tomllib.load(f)
    except (OSError, ValueError):
        return "", {}
    return d.get("meaning", ""), with_live(name, dict(d.get("config", {})))


# Config fields read live at every call and never saved: the host's link name (such as the Wi-Fi network) and
# Tailscale's state with its one-time login address. registry.json sits unencrypted in the memory volume.
LIVE_FIELDS = ("current_link", "signed_in", "login", "login_url", "tailnet_name")


def with_live(name, cfg):
    if name == "internet":
        cfg["current_link"] = os.environ.get("ANI_LINK", "unknown")
    if name == "tailscale":
        cfg.update(tailscale_live())
    return cfg


def tailscale_live():
    """The tailscale tool's live part, read from the pod's Tailscale socket at every call (never from a saved
    record): signed in or not, and the login link while not (Phil, 2026-12-14: ANI joins by itself, no key)."""
    import situation
    st = situation.tailnet_status()
    if st is None:
        return {"signed_in": False, "login": "no Tailscale in this pod"}
    if st.get("BackendState") == "Running":
        me = st.get("Self") or {}
        return {"signed_in": True, "login": "signed in", "tailnet_name": me.get("DNSName", "").rstrip(".")}
    url = situation.login_url(status=st)
    return {"signed_in": False, "login": "needs login", "login_url": url or "not given yet"}


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


REGISTRY_FILE = os.environ.get("ANI_REGISTRY", "/memory/registry.json")


def config_for(name, path=None):
    """A tool reads its own settings by its own name: from the saved registry record, else the draft default."""
    try:
        for c in load(path or REGISTRY_FILE)[0]:
            if c.name == name and c.config:
                return with_live(name, {k: v for k, v in c.config.items() if k not in LIVE_FIELDS})
    except (OSError, ValueError, TypeError):
        pass
    return tool_file(name)[1]


def tool_list(caps):
    """Level 1, for every prompt: name, one-line meaning, state. Configs stay out (fetched on demand)."""
    words = {1: "not there", 2: "off", 3: "on, not working now", 4: "ready", 5: "ready, used"}
    return "; ".join("%s (%s): %s" % (c.name, words[c.state], c.meaning) for c in caps)


def build(caps, mem, ts_state, ani_nodes, this_node, previous=None):
    """Fresh registry from live results. caps = capabilities.live(); ani_nodes = [(name, online)] or None."""
    t = now()
    out = []
    used = {c.name: (c.last_used, c.use_count) for c in (previous or [])}
    for name, kind, tool in KNOWN:
        c = Capability(name, kind, verify_tool=tool, last_checked=t)
        if name in caps:
            c.enabled = c.live = bool(caps[name][0])
            c.reason = caps[name][1]
        elif name == "memory":
            c.enabled, c.live = True, mem is not None and mem.state != "locked"
            c.reason = "open" if c.live else "locked or missing"
        elif name == "situation":
            c.enabled = c.live = True
            c.reason = "date, place, reach, memory, nodes"
        elif name == "web_search":
            import situation
            c.enabled = bool((caps.get("internet") or (False,))[0])     # needs the internet grant (AND rule)
            c.live = c.enabled and situation.search_ready()
            c.reason = ("SearXNG in the pod" + ("" if c.live else ", not answering")) if c.enabled else \
                "internet is off on this computer"
        elif name == "web_fetch":
            c.enabled, c.reason = bool((caps.get("internet") or (False,))[0]), (caps.get("internet") or (False, ""))[1]
            c.live = c.enabled                              # the internet check that just ran is its verify tool
            c.reason = ("reads public pages; " + c.reason) if c.enabled else "internet is off on this computer"
        elif name in ("tailscale", "nodes"):
            c.enabled = ts_state != "not connected (no Tailscale in this pod)"
            c.live = ani_nodes is not None
            c.reason = ts_state
        else:
            c.reason = "not in this version"
        c.last_used, c.use_count = used.get(name, ("", 0))
        c.meaning, c.config = tool_file(name)
        c.set_state(absent=c.reason == "not in this version")
        out.append(c)
    nodes = [Node(this_node, has_ani_pod=True, reachable=True, last_seen=t)]
    for n, up in ani_nodes or []:
        if n.lower() in ("ani-" + this_node.lower(), this_node.lower()):
            nodes[0].tailnet_name = n
            continue
        nodes.append(Node(n[4:] if n.lower().startswith("ani-") else n, n, True, up, t if up else ""))
    return out, nodes


def save(path, caps, nodes):
    """Written 0600 whatever the umask, and without the live config fields (task 4513f46d): the Tailscale login
    address and the host's link name were landing on disk, readable by anyone the umask let in."""
    def record(c):
        d = dataclasses.asdict(c)
        d["config"] = {k: v for k, v in d["config"].items() if k not in LIVE_FIELDS}
        return d
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=os.path.dirname(path) or ".")
    with os.fdopen(fd, "w", encoding="utf-8") as f:      # mkstemp: 0600 and a name of its own, per thread too
        json.dump({"capabilities": [record(c) for c in caps],
                   "nodes": [dataclasses.asdict(n) for n in nodes]}, f, indent=1)
    os.replace(tmp, path)


def record_use(path, name):
    """Count one real use of a capability in the registry file. Never stops the chat."""
    try:
        caps, nodes = load(path)
        for c in caps:
            if c.name == name:
                c.last_used, c.use_count = now(), c.use_count + 1
                c.set_state(absent=c.state == State.ABSENT)
        save(path, caps, nodes)
    except (OSError, ValueError, TypeError):
        pass


def load(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    return [Capability(**c) for c in d.get("capabilities", [])], [Node(**n) for n in d.get("nodes", [])]


def describe(caps, nodes):
    """The registry in plain words, for the model's registry tool."""
    words = {1: "not there", 2: "there but not enabled", 3: "enabled but not working right now"}
    on = [c.name + (" (used %d times)" % c.use_count if c.use_count else "") for c in caps if c.state >= State.TESTED]
    off = ["%s: %s" % (c.name, words[c.state]) for c in caps if c.state < State.TESTED]
    ns = ", ".join("%s%s" % (n.name, "" if n.reachable else " (offline)") for n in nodes)
    return "Abilities I can use now (enabled and tested): %s. The rest: %s. ANI nodes: %s." % (
        ", ".join(on) or "none", "; ".join(off) or "none", ns)


# --- users (Phil, 2026-12-14: "just like in Fleet, we need a user profile, multiple users potentially") ---------
@dataclasses.dataclass
class User:
    id: str
    name: str = ""
    preferences: dict = dataclasses.field(default_factory=lambda: {"answers": "short"})
    tools: list = dataclasses.field(default_factory=lambda: ["*"])   # tools this person may use; "*" = all ready
    memory_dir: str = ""     # "" = the memory volume's root (the first user); later users: users/<id>
    type: str = "human"      # "human" or "machine" (same shape as ANI's own record, fleet identity_store)
    created: str = ""        # set once by ani-users add; "" for the owner and for people added before stamps. A
    #                          paired program's token names it, so a later person with the same id is someone else.


OWNER = "owner"


# The AND rule (V1-MEMORY-IAM-PLAN review item 3). A tool runs for a person only when ALL three hold:
#   1. the machine grant is on: the permission the tool needs (internet, files, computer) is allowed with
#      ani-permissions on this computer. Tools that need no permission (time, memory, ...) pass this step;
#   2. the tool is in that person's tools list in users.json ("*" = every tool);
#   3. the tool's state is ready: State.TESTED or State.USED.
# No one, the owner included, gets past a machine grant that is off; users.json can only narrow, never widen.
GRANT_OF = {"web_search": "internet", "web_fetch": "internet", "tailscale": "internet", "internet": "internet", "files": "files",
            "computer": "computer"}


def allowed(tool, caps, person, state):
    """(True, "") or (False, why) for one person using one tool. caps = capabilities.live(): name -> (on, reason)."""
    if person is None or not ("*" in person.tools or tool in person.tools):
        return False, "not in this person's tools"
    grant = GRANT_OF.get(tool)
    if grant and not (caps.get(grant) or (False,))[0]:
        return False, "%s is off on this computer (ani-permissions)" % grant
    if int(state) < State.TESTED:
        return False, "not ready"
    return True, ""


def users_file():
    """users.json sits in the memory volume. Read at call time so ANI_USERS / ANI_MEMORY_DIR set later still count."""
    return os.environ.get("ANI_USERS") or os.path.join(os.environ.get("ANI_MEMORY_DIR", "/memory"), "users.json")


def users(path=None):
    """The users list. The first person is the owner, memory at the volume root, so the memory already saved stays
    where it is. More users get their own memory folder; memories are never mixed. Unknown keys in a record are
    ignored, so a newer users.json still reads."""
    fields = {f.name for f in dataclasses.fields(User)}
    name = os.environ.get("ANI_USER_NAME", "")
    try:
        with open(path or users_file(), encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return [User(OWNER, name)]              # first run, no file yet: the owner with every ready tool, as before
    except (OSError, ValueError) as e:
        raw = e
    # A file that is THERE but gives no person (unreadable, not JSON, not a list, empty, or every record bad) fails
    # closed: the owner with NO tools, never the dataclass default "*" (task 71a9a81e). An owner who had narrowed
    # their own list must not get everything back because the file broke. ani-users repairs the file.
    if not isinstance(raw, list) or not raw:
        sys.stderr.write("users.json is there but cannot be used (%s): no tools until it is repaired\n"
                         % (type(raw).__name__ if isinstance(raw, Exception) else "no people in it"))
        return [User(OWNER, name, tools=[])]
    # One record that cannot be read is skipped on its own (and said on stderr); it never drops the whole file
    # back to the default owner with every tool, which would widen an owner who had narrowed their own list.
    found = []
    for r in raw:
        try:
            found.append(_record(r, fields))
        except (TypeError, ValueError, AttributeError) as e:
            sys.stderr.write("users.json: skipped a record that cannot be read (%s)\n" % e)
    return found or [User(OWNER, name, tools=[])]   # every record bad: closed too. v1: no authentication


def _record(raw, fields):
    """One users.json record as a User. users.json can only narrow, never widen (threepio review item 10): a record
    with no tools key (an older version) gives the owner every tool as before and anyone else none, never the dataclass
    default "*". A tools value that is there but is not a list (hand-edited, or written by another version) gives
    everyone none, the owner included: "time" written as a string must not read as "*". A string is never matched by
    substring ("time" in "web_search,time"); entries that are not names are dropped. A record whose id or memory_dir
    is not a string raises ValueError, and users() skips it."""
    if not isinstance(raw.get("id"), str) or not isinstance(raw.get("memory_dir", ""), str):
        raise ValueError("id and memory_dir must be strings")
    u = User(**{k: v for k, v in raw.items() if k in fields})
    u.created = u.created if isinstance(u.created, str) else ""
    t = raw.get("tools")
    if isinstance(t, list):
        u.tools = [x for x in t if isinstance(x, str)]
    elif t is None:
        u.tools = ["*"] if u.id == OWNER else []
    else:
        u.tools = []
    return u


def user(uid, path=None):
    """The record of the person with this id, or None when there is no such person."""
    return next((u for u in users(path) if u.id == uid), None)


def ensure_users(path=None, name=None):
    """First run (task ab703c76): write users.json with the owner record, so the in-memory default becomes a real
    file the host tools can edit. Never overwrites: an existing file, even one that cannot be read, is left alone.
    True when the file was written now. A memory volume that is missing or read-only (the API) writes nothing."""
    path = path or users_file()
    if not os.path.isdir(os.path.dirname(path) or "."):
        return False
    owner = {"id": OWNER, "type": "human", "name": os.environ.get("ANI_USER_NAME", "") if name is None else name,
             "tools": ["*"], "memory_dir": "", "preferences": {"answers": "short"}}
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:                     # already there (FileExistsError), or the volume is read-only
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump([owner], f, indent=1)
        f.write("\n")
    return True
