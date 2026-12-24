#!/usr/bin/env python3
"""ANI capabilities: the version manifest, each capability's verify tool, and the live capability list.

A capability is live only when (1) this version has it, (2) it is allowed (manifest default, or the person's
setting), and (3) its quick-check passes right now. A capability with no verify tool is never live.

Verify tool, by hand (inside the governor container or anywhere with Python 3):
    python3 capabilities.py verify internet          # full check
    python3 capabilities.py verify internet --quick  # quick-check: one tiny request, a second or two
    python3 capabilities.py list                     # the live list, as the governor builds it
Exit code 0 = live, 1 = not live.
"""
import json
import os
import sys
import threading
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.environ.get("ANI_MANIFEST", os.path.join(HERE, "manifest.json"))
# The update source. Any HTTP answer at all means the internet works; only a network failure means it does not.
DEFAULT_NET_URL = "https://ghcr.io/v2/"
NET_URL = os.environ.get("ANI_NET_CHECK_URL", DEFAULT_NET_URL)
NAMES = ("internet", "files", "computer")
# Folders the person allowed (ani-permissions allow files ...) are mounted here, read-only, one per folder.
FILES_DIR = os.environ.get("ANI_FILES_DIR", "/files")


def load_manifest(path=MANIFEST):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def settings():
    """The computer's own settings, from ANI_PERMISSIONS such as "internet=off files=on". run_pod.sh fills it from
    the settings file that the ani-permissions program (permissions.sh, outside the pod) writes; ANI never changes
    that file. Internet the person gave in the chat (grants.py: once or standing) is added by live(grant=...). Unknown names are ignored. A known name with any value but exactly "on" or "off" (internet=OFF, internet=,
    a bare "internet") reads as off, never as the manifest default: a revoke that is spelled wrong must not turn
    into a grant (task 71a9a81e). A name given twice with one bad value stays off."""
    out, bad = {}, set()
    for part in os.environ.get("ANI_PERMISSIONS", "").replace(",", " ").split():
        name, _, value = part.partition("=")
        if name not in NAMES:
            continue
        if value in ("on", "off"):
            out[name] = value
        else:
            bad.add(name)
    for name in bad:
        out[name] = "off"
    return out


# --- verify tools: each returns (works, reason) -------------------------------------------------------------------
def _reach(url, wait):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "ani-governor"})
        urllib.request.urlopen(req, timeout=wait).close()
        return True, "reached " + url
    except urllib.error.HTTPError as e:      # the server answered: the internet works
        return True, "reached %s (HTTP %d)" % (url, e.code)
    except (OSError, ValueError) as e:
        return False, "network: %s" % (getattr(e, "reason", None) or e)


def check_internet(quick=True, url=None):
    """Quick: one tiny request, given up after 2 seconds in all (the socket timeout does not cover the name
    lookup, so the whole request runs in a thread with its own deadline). Full: up to two tries of 5 seconds."""
    if url is None and NET_URL == DEFAULT_NET_URL:
        try:                                    # the internet tool reads its own config record
            import registry
            url = registry.config_for("internet").get("verify_target")
        except ImportError:
            pass
    url, wait = url or NET_URL, 2 if quick else 5
    result = []
    for _ in range(1 if quick else 2):
        t = threading.Thread(target=lambda: result.append(_reach(url, wait)), daemon=True)
        t.start()
        t.join(wait + 0.5)
        if result and result[-1][0]:
            return result[-1]
    return result[-1] if result else (False, "network: no answer within %d seconds" % wait)


def check_files(quick=True, path=None):
    """Works when at least one allowed folder is mounted and readable. Never looks inside the folders."""
    path = path or FILES_DIR
    try:
        names = sorted(n for n in os.listdir(path) if os.path.isdir(os.path.join(path, n))
                       and os.access(os.path.join(path, n), os.R_OK | os.X_OK))
    except OSError:
        names = []
    return (True, "can read " + ", ".join(names)) if names else (False, "no folder shared")


VERIFY = {"internet": check_internet, "files": check_files}     # computer has no verify tool in this version


def allowed_by_settings(name, manifest=None):
    """True when the computer's own setting (or, with none, this version's default) has this capability on."""
    have = (manifest or load_manifest()).get("capabilities", {})
    return name in have and settings().get(name, have[name].get("default", "off")) == "on"


def live(manifest=None, quick=True, grant=None):
    """{name: (on, reason)} for every capability the governor knows. Runs each quick-check once. grant: what the
    person at the keyboard gave or took back in the chat, such as {"internet": "on"}; the governor passes it, and
    it counts over the computer's setting for this one call."""
    manifest = manifest or load_manifest()
    have = manifest.get("capabilities", {})
    mine = settings()
    mine.update({n: v for n, v in (grant or {}).items() if n in NAMES and v in ("on", "off")})
    out = {}
    for name in NAMES:
        if name not in have:
            out[name] = (False, "not in this version")
            continue
        allowed = mine.get(name, have[name].get("default", "off")) == "on"
        if not allowed:
            out[name] = (False, "turned off")
        elif name not in VERIFY:
            out[name] = (False, "no verify tool")
        else:
            works, why = VERIFY[name](quick=quick)
            out[name] = (works, why if works else "not working right now: " + why)
    return out


def permissions_line(caps):
    return "[permissions: %s]" % " ".join("%s=%s" % (n, "on" if caps[n][0] else "off") for n in NAMES)


def main(argv):
    if argv[:1] == ["list"]:
        caps = live()
        print(permissions_line(caps))
        for n, (on, why) in caps.items():
            print("  %-9s %-3s %s" % (n, "on" if on else "off", why))
        return 0
    if len(argv) >= 2 and argv[0] == "verify":
        name, quick = argv[1], "--quick" in argv
        caps = live(quick=quick)
        if name not in caps:
            print("unknown capability: " + name)
            return 2
        on, why = caps[name]
        print("%s: %s (%s)" % (name, "on" if on else "off", why))
        return 0 if on else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
