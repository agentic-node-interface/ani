#!/usr/bin/env python3
"""Internet permission the person gave ANI in the chat (Phil, 2026-12-18 and 2026-12-24).

Internet is a privilege. When a question needs it and it is off, ANI asks in the chat: this one query, standing
permission, or no. The governor reads the answer from what the person typed (never from the model's words or from
website text) and applies it at once, with no restart.

  once      held in the governor's memory only, for one question; nothing is written.
  standing  written here, per person: {"<person id>": {"internet": "standing", "since": "<UTC time>"}}.
  off       the person said "turn the internet off": written here as "off", so ANI asks again next time.

The file is in the memory volume next to users.json (ANI_GRANTS overrides the place). It holds no chat text. A file
that cannot be read counts as no permission at all: ANI asks again, it never guesses "on".
`ani-permissions revoke internet` on the computer removes this file, so that command still turns everything off.
"""
import datetime
import json
import os
import sys

VALUES = ("standing", "off")


def path():
    """Read at call time, so ANI_GRANTS / ANI_MEMORY_DIR set later (tests) still count."""
    return os.environ.get("ANI_GRANTS") or os.path.join(os.environ.get("ANI_MEMORY_DIR", "/memory"),
                                                        "internet-grants.json")


def load():
    """{person id: record}. Missing file: {}. A file that is there but cannot be used: {} and one line on stderr,
    so a broken file is never mistaken for "nobody was ever asked"."""
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        sys.stderr.write("internet-grants.json is there but cannot be used (%s): asking again\n" % type(e).__name__)
        return {}
    if not isinstance(data, dict):
        sys.stderr.write("internet-grants.json is not a record list: asking again\n")
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}


def get(uid):
    """"standing", "off", or "" (never asked, or the file cannot be read)."""
    value = load().get(uid, {}).get("internet", "")
    return value if value in VALUES else ""


def put(uid, value):
    """Save one person's choice. Raises OSError when it cannot be written (the API's memory is read-only)."""
    if value not in VALUES:
        raise ValueError(value)
    data = load()
    data[uid] = {"internet": value,
                 "since": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    new = path() + ".new"
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(new, path())
