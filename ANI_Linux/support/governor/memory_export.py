"""ani-memory show and export: what ANI remembers, as plain text (V1-MEMORY-IAM-PLAN 2026-12-18, task 36cbfb54).

Runs OUTSIDE the chat, by the person, never by ANI. memory.sh (installed as `ani-memory`) starts it in a one-shot
container of the governor image, because the host may have no age: no network, no capabilities, read-only root, the
memory volume mounted read-only at /memory and the key at /run/secrets/ani-memory-key (from the keyring through a
private tmpfs file, or Podman's secret store). It reuses memory.py, so it reads and shows memory exactly as /memory does.

    python3 memory_export.py show [PERSON]                 print facts, then the days with their line counts
    python3 memory_export.py export FOLDER [PERSON|--all]  write facts.txt and one YYYY-MM-DD.txt per day into FOLDER
                                                           (and transcript-*.jsonl, the chats written down while the
                                                           person had /transcript on, one file per chat)

Lines a person asked over the API that ANI has not moved into their days yet (/memory/unresolved, tagged for them)
are counted by show and written to waiting.txt by export (task e2fa821d).

PERSON is an id or name from users.json (ani-users list), default the owner. --all exports everyone, one subfolder per
person id. FOLDER must exist and be empty; it is made 0700 and every file 0600. Everything is decrypted first and
nothing is written unless all of it opened, so a missing or wrong key writes nothing. The memory is never changed.
Exit: 0 done, 3 memory cannot be opened, 4 no such person, 5 no memory to export, 6 folder not usable, 7 could not
write, 64 wrong use.
"""
import os
import sys

import memory
import registry
import verify

LOCKED = ("ANI's memory is here, but it cannot be opened: the key that locks it is missing or does not match. "
          "Nothing was written, and the memory was not changed.")


class Locked(Exception):
    pass


def people():
    """Everyone with memory here: the users list (owner first), then folders under users/ kept for someone removed
    from the list (ani-users remove --keep). Only safe ids; memory.folder checks each folder stays in the volume."""
    found = registry.users()
    if not any(u.id == registry.OWNER for u in found):
        found.insert(0, registry.User(registry.OWNER))
    ids = {u.id for u in found}
    try:
        left = sorted(os.listdir(os.path.join(memory.MEM, "users")))
    except OSError:
        left = []
    for uid in left:
        if uid not in ids and memory.USER_ID_RE.fullmatch(uid) and os.path.isdir(os.path.join(memory.MEM, "users", uid)):
            found.append(registry.User(uid, tools=[], memory_dir=""))
    return found


def person(name):
    """The person a typed id or name means (case ignored), or None."""
    want = (name or registry.OWNER).strip().lower()
    for u in people():
        if want in (u.id.lower(), (u.name or "").lower()):
            try:
                memory.folder(u)
            except ValueError:
                return None
            return u
    return None


def who(u):
    return "you" if u.id == registry.OWNER else (u.name or u.id)


def read(u):
    """(fact lines, {day: chat lines}) of one person, all of it decrypted; None when they have no memory yet."""
    mem = memory.Memory(memory.folder(u))
    if mem.state == "first":
        return None
    if mem.state == "locked":
        raise Locked()
    try:
        return mem.facts, {d: mem.read_day(d) for d in mem.day_names()}
    except OSError:
        raise Locked()


def waiting(u):
    """What this person asked over the API that the start-up pass has not moved into their days yet (task e2fa821d):
    the lines in /memory/unresolved tagged for exactly them. Raises Locked when the store cannot be opened."""
    try:
        return memory.Pending().for_person(u.id, u.created)
    except OSError:
        raise Locked()


def transcripts(u):
    """{name: text} of the chats this person had written down with /transcript on (task 66d69bc8), decrypted.
    Each line is one question and answer as JSON. Raises Locked when one cannot be opened."""
    try:
        return memory.Transcript(memory.Memory(memory.folder(u))).read_all()
    except OSError:
        raise Locked()


def checked(u):
    """What ANI checked on the internet and corrected for this person (verify.py), one line each. Raises Locked."""
    try:
        return [verify.shown(r) for r in verify.Store(memory.Memory(memory.folder(u))).records(strict=True)]
    except OSError:
        raise Locked()


def count(n, what):
    return "%d %s%s" % (n, what, "" if n == 1 else "s")


def facts_text(facts):
    return "\n".join(memory.fact_text(l) for l in facts) + "\n" if facts else "Nothing yet.\n"


def show(name=None):
    u = person(name)
    if u is None:
        print("No one called %s uses ANI here. ani-users list shows who does." % name)
        return 4
    try:
        got = read(u)
        wait = waiting(u)
    except Locked:
        print(LOCKED)
        return 3
    note = ("Waiting: %s asked over the API, moved into these days when ANI next starts." % count(len(wait), "line")
            if wait else "")
    if got is None:
        print("ANI has no memory of %s yet." % who(u) + ("\n" + note if note else ""))
        return 0
    facts, days = got
    print("What ANI remembers about %s:" % who(u))
    print("".join("  " + l + "\n" for l in facts_text(facts).splitlines()), end="")
    print("Days of chats:" if days else "Days of chats: none yet")
    for d in sorted(days):
        print("  %s  %d line%s" % (d, len(days[d]), "" if len(days[d]) == 1 else "s"))
    if note:
        print(note)
    if days or wait:
        print("To read the chats in full, take a copy: ani-memory export FOLDER")
    return 0


def files_of(facts, days, sub="", wait=()):
    out = {os.path.join(sub, "facts.txt"): facts_text(facts)}
    for d, lines in days.items():
        out[os.path.join(sub, d + ".txt")] = "".join(memory.chat_text(l) + "\n" for l in lines)
    if wait:                 # asked over the API, not moved into the days yet (task e2fa821d)
        out[os.path.join(sub, "waiting.txt")] = "".join(memory.chat_text(l) + "\n" for l in wait)
    return out


def write(dest, files):
    """Every file new, 0600, in folders 0700. On any failure, what was written is taken away again."""
    made = []
    try:
        os.chmod(dest, 0o700)
        for rel in sorted(files):
            path = os.path.join(dest, rel)
            sub = os.path.dirname(path)
            if not os.path.isdir(sub):
                os.mkdir(sub, 0o700)
                made.append(sub)
                os.chmod(sub, 0o700)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            made.append(path)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(files[rel])
        return True
    except OSError:
        for p in reversed(made):
            try:
                os.rmdir(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
            except OSError:
                pass
        return False


def export(dest, name=None, everyone=False):
    if not os.path.isdir(dest) or os.path.islink(dest):
        print("The export folder is not a folder. Nothing was written.")
        return 6
    if os.listdir(dest):
        print("The export folder is not empty. Choose a new folder, or an empty one. Nothing was written.")
        return 6
    if everyone:
        chosen = people()
    else:
        u = person(name)
        if u is None:
            print("No one called %s uses ANI here. ani-users list shows who does. Nothing was written." % name)
            return 4
        chosen = [u]
    files, n_people, n_days, n_wait, n_kept = {}, 0, 0, 0, 0
    try:
        for u in chosen:                     # all of it decrypted before anything is written
            got = read(u)
            wait = waiting(u)
            kept = transcripts(u)
            fixed = checked(u)
            if got is None and not wait and not kept and not fixed:
                continue
            facts, days = got or ([], {})
            files.update(files_of(facts, days, u.id if everyone else "", wait))
            files.update({os.path.join(u.id if everyone else "", name + ".jsonl"): text for name, text in kept.items()})
            if fixed:
                files[os.path.join(u.id if everyone else "", "checked.txt")] = "".join(l + "\n" for l in fixed)
            n_kept += len(kept)
            n_people += 1
            n_days += len(days)
            n_wait += len(wait)
    except Locked:
        print(LOCKED)
        return 3
    if not files:
        print("ANI has no memory of %s yet. Nothing was written." % ("anyone" if everyone else who(chosen[0])))
        return 5
    if not write(dest, files):
        print("The export could not be written. Nothing was kept.")
        return 7
    days = count(n_days, "day file") + (", and waiting.txt with %s asked over the API not moved yet"
                                        % count(n_wait, "line") if n_wait else "") + (
        ", and %s (one .jsonl file per chat)" % count(n_kept, "transcript") if n_kept else "")
    if everyone:
        print("Exported the memory of %d %s, one folder each: facts.txt and %s." % (
            n_people, "person" if n_people == 1 else "people", days))
    else:
        print("Exported what ANI remembers about %s: facts.txt and %s." % (who(chosen[0]), days))
    return 0


def main(argv):
    if argv[:1] == ["show"] and len(argv) <= 2 and not (argv[1:] and argv[1].startswith("-")):
        return show(argv[1] if len(argv) == 2 else None)
    if argv[:1] == ["export"] and 2 <= len(argv) <= 3:
        extra = argv[2] if len(argv) == 3 else None
        if extra == "--all":
            return export(argv[1], everyone=True)
        if extra is None or not extra.startswith("-"):
            return export(argv[1], extra)
    print("Use: ani-memory show [PERSON] | export FOLDER [PERSON | --all]")
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
