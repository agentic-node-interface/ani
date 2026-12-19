#!/usr/bin/env python3
"""ani-pair: make a pairing code on this computer, outside the chat (the host tool behind pair.sh).

    ani-pair              a code for the owner
    ani-pair NAME         a code for NAME (an id or name from ani-users list)
    ani-pair list         the paired programs and whose they are
    ani-pair remove NAME  a paired program can no longer use ANI

Why this is not a chat command for the owner: the chat's /user NAME has no proof in v1, so anyone at the keyboard
could type "/user owner" and then "/pair" and leave with a lasting owner token (task 273efc3a). Running a program on
this computer's own account is the proof the chat cannot give, the same reason ani-permissions and ani-users are
host tools. Runs in a one-shot container of the governor image: no network, the memory folder read-only.
"""
import sys

import pairing
import registry


def main(argv):
    if argv[:1] in (["-h"], ["--help"], ["help"]):
        print(__doc__.split("\n\n")[1])
        return 0
    if argv[:1] == ["list"] and len(argv) == 1:
        cl = pairing.clients()
        print("\n".join(["Paired programs:"] + ["  %s  (as %s, since %s)" % (c["name"], c["user_id"], c["paired"])
                                               for c in cl]) if cl else "No programs are paired with this ANI.")
        return 0
    if argv[:1] == ["remove"] and len(argv) > 1:
        name = " ".join(argv[1:]).strip()
        if pairing.unpair(name):
            print("%s can no longer use this ANI." % name)
            return 0
        print("ani-pair: no paired program is called that. ani-pair list shows them.", file=sys.stderr)
        return 1
    want = " ".join(argv).strip().lower()
    people = registry.users()
    found = [u for u in people if want in (u.id.lower(), (u.name or "").lower())] if want else \
        [u for u in people if u.id == registry.OWNER]
    if not found:
        print("ani-pair: there is no one called %s here. ani-users list shows who is." % " ".join(argv).strip()[:40],
              file=sys.stderr)
        return 1
    u = found[0]
    try:
        code = pairing.new_code(user_id=u.id, generation=u.created)
    except OSError:
        print("ani-pair: pairing is not available (the pairing folder cannot be written).", file=sys.stderr)
        return 1
    print("Pairing code: %s %s\nType it into the program you want to connect. It works once, for 5 minutes.\n"
          "That program will talk to ANI as %s." % (code[:3], code[3:], u.name or u.id))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
