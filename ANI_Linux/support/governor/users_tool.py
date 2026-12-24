"""ani-users: the person's own tool for who may use ANI here (V1-MEMORY-IAM-PLAN section 3, task 20f04402).

Runs OUTSIDE the chat, by the person, never by ANI. users.sh (installed as `ani-users`) starts it in a one-shot,
network-less container on the memory volume, so this is the one code path that changes users.json from the host:

    ani-users list                            everyone who may use ANI here, with their tools
    ani-users add NAME [--tools time,memory]  a new person; default tools: time, memory, registry (no internet, no files)
    ani-users remove NAME [--keep|--delete]   take a person away; asks whether to keep or delete their memory folder

Rules (plan review, sandcrawler 3 and threepio 3):
- The name becomes a safe id (lowercase, spaces to "-", [a-z0-9][a-z0-9_-]{0,39}); the typed name is kept as "name".
  "owner", ".", "..", slashes and a name that matches someone already there (Sam / sam / SAM) are refused.
- The owner cannot be removed. Only known tool names are accepted, and only tools this ANI may use at all: web_search,
  web_fetch and tailscale need internet on (ani-permissions allow internet first).
- users.json is written whole to a temporary file and renamed into place (0600), so a running ANI never reads half a
  file. Memory folders are only ever inside the memory volume (memory.folder checks it).
- Remove keeps the memory folder unless "delete" is typed (or --delete given): anything else keeps it. What they
  asked over the API and is still waiting in /memory/unresolved goes the same way: moved into the kept folder, or
  deleted with it (task e2fa821d).
"""
import json
import os
import re
import secrets
import shutil
import sys

import capabilities
import memory
import pairing
import registry
import situation

DEFAULT_TOOLS = ["time", "memory", "registry"]
KNOWN_TOOLS = [t for t in situation.TOOLS if t != "none"]
NEEDS_INTERNET = ("web_search", "web_fetch", "tailscale")


def fail(msg):
    print("ani-users: " + msg, file=sys.stderr)
    return 1


def make_id(name):
    """The safe id for a typed name, or None when it cannot be one."""
    n = name.strip()
    if not n or "/" in n or "\\" in n or n in (".", ".."):
        return None
    uid = re.sub(r"\s+", "-", n.lower())
    return uid if memory.USER_ID_RE.fullmatch(uid) else None


def find(people, name):
    """The person a typed name means: by id or by name, case ignored."""
    want = name.strip().lower()
    return next((u for u in people if want and want in (u.id.lower(), (u.name or "").lower())), None)


def save(people, path):
    tmp = path + ".new"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump([dict({"id": u.id, "type": u.type, "name": u.name, "tools": u.tools, "memory_dir": u.memory_dir,
                         "preferences": u.preferences}, **({"created": u.created} if u.created else {}))
                   for u in people], f, indent=1)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load(path):
    """users.json as it is, or with the owner record written first (same as the governor's first run)."""
    registry.ensure_users(path)
    return registry.users(path)


def cmd_list(path):
    for u in load(path):
        tools = "all" if "*" in u.tools else (", ".join(u.tools) or "none")
        print("%-20s %-20s tools: %s" % (u.id, u.name or ("(the owner)" if u.id == registry.OWNER else ""), tools))
    return 0


def cmd_add(path, name, tools_arg=None):
    uid = make_id(name)
    if uid is None:
        return fail("'%s' cannot be a name here. Use letters, numbers, spaces, - or _." % name.strip()[:40])
    if uid == registry.OWNER:
        return fail("'owner' is the person who installed ANI; choose another name.")
    people = load(path)
    if find(people, name) or find(people, uid):
        return fail("there is already someone called %s here." % name.strip())
    tools = DEFAULT_TOOLS if tools_arg is None else [t.strip() for t in tools_arg.split(",") if t.strip()]
    bad = [t for t in tools if t not in KNOWN_TOOLS]
    if bad:
        return fail("unknown tool %s. Tools: %s." % (", ".join(bad), ", ".join(KNOWN_TOOLS)))
    if capabilities.settings().get("internet") != "on":
        off = [t for t in tools if t in NEEDS_INTERNET]
        if off:
            return fail("%s needs the internet, which ANI may not use. Run ani-permissions allow internet first."
                        % ", ".join(off))
    # The stamp tells this person apart from anyone who had the same name before: a program paired for an earlier
    # "sam" carries the earlier stamp and is refused (task 1b7d38bb).
    u = registry.User(uid, name.strip(), tools=tools, created="%s-%s" % (registry.now(), secrets.token_hex(4)))
    try:
        folder = memory.folder(u)
    except ValueError:
        return fail("'%s' cannot be a name here." % name.strip()[:40])
    os.makedirs(folder, mode=0o700, exist_ok=True)
    save(people + [u], path)
    print("Added %s (tools: %s). At the chat, type /user %s to talk as them." % (u.name, ", ".join(tools) or "none",
                                                                                   u.name))
    return 0


def cmd_remove(path, name, choice=None, ask=input):
    people = load(path)
    u = find(people, name)
    if u is None:
        return fail("there is no one called %s here." % name.strip()[:40])
    if u.id == registry.OWNER:
        return fail("the owner cannot be removed.")
    try:
        folder = memory.folder(u)
    except ValueError:
        folder = None
    if choice is None:
        try:
            choice = ask("Keep %s's memory, or delete it? Type keep or delete: " % (u.name or u.id))
        except EOFError:
            choice = "keep"
    delete = choice.strip().lower() == "delete"
    save([p for p in people if p.id != u.id], path)
    try:                    # every program paired as them stops working now, not at the next restart
        gone = pairing.remove_person(u.id)
    except OSError:
        gone = None
        print("Note: the programs paired as %s could not be removed here; they are refused anyway." % (u.name or u.id))
    if gone:
        print("%d paired program%s can no longer use ANI as %s." % (gone, "" if gone == 1 else "s", u.name or u.id))
    waiting(u, folder, delete)
    if delete and folder and os.path.isdir(folder):
        shutil.rmtree(folder)
        print("Removed %s and deleted their memory." % (u.name or u.id))
    else:
        print("Removed %s. Their memory is kept%s." % (u.name or u.id, " in " + os.path.relpath(folder, memory.MEM)
                                                          if folder and os.path.isdir(folder) else ""))
    return 0


def waiting(u, folder, delete):
    """What this person asked over the API that the start-up pass has not moved yet (task e2fa821d): lines in
    /memory/unresolved tagged 'person <id> <created>'. Once they are removed no pass will ever move them, so they are
    dealt with now: delete drops them with the rest of the memory; keep moves them into the kept folder first. If
    that cannot be written here they stay in the store, and the person is told how many."""
    pending = memory.Pending()
    try:
        mine = pending.for_person(u.id, u.created)
    except OSError:
        mine = None
    if not mine:
        return
    n = len(mine)
    lines = "%d waiting line%s" % (n, "" if n == 1 else "s")
    if delete:
        pending.remove(mine)
        print("Deleted %s %s asked over the API." % (lines, u.name or u.id))
        return
    try:
        if not folder:
            raise OSError("no memory folder")
        moved = memory.Memory(folder).attach_own(u.id, u.created, pending)
        print("Moved %d line%s %s asked over the API into their kept memory." % (moved, "" if moved == 1 else "s",
                                                                                 u.name or u.id))
    except (OSError, ValueError):
        print("Note: %s from %s stay in the unresolved store (memory cannot be written here)." % (lines,
                                                                                                  u.name or u.id))


USAGE = "usage: ani-users list | add NAME [--tools time,memory] | remove NAME [--keep|--delete]"


def main(argv, path=None, ask=input):
    path = path or registry.users_file()
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.split("\n\n")[1] if argv else USAGE)
        return 0 if argv else 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "list" and not rest:
        return cmd_list(path)
    if cmd == "add" and rest:
        tools = None
        if "--tools" in rest:
            i = rest.index("--tools")
            if i + 1 >= len(rest):
                return fail("--tools needs a list, such as --tools time,memory")
            tools, rest = rest[i + 1], rest[:i] + rest[i + 2:]
        if rest:
            return cmd_add(path, " ".join(rest), tools)
    if cmd == "remove" and rest:
        choice = None
        for flag in ("--keep", "--delete"):
            if flag in rest:
                rest = [r for r in rest if r != flag]
                choice = flag[2:]
        if rest:
            return cmd_remove(path, " ".join(rest), choice, ask)
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
