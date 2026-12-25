#!/usr/bin/env python3
"""Tests for the ani-permissions tool (governor/permissions.sh). No real Podman: a stand-in records its calls.
    python3 ANI_Linux/support/governor/tests/test_permissions.py
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "permissions.sh")
T = os.path.realpath(tempfile.mkdtemp())     # a Mac's temp folder is a link (/var -> /private/var)
HOME = os.path.join(T, "home")
CONF = os.path.join(T, "conf", "permissions")
BIN = os.path.join(T, "bin")
CALLS = os.path.join(T, "calls")
for d in (HOME, BIN, os.path.join(HOME, "Documents"), os.path.join(HOME, "Downloads"), os.path.join(T, "a,b")):
    os.makedirs(d)
with open(os.path.join(BIN, "podman"), "w") as f:
    f.write('#!/bin/sh\necho "podman $*" >> "%s"\n'
            '[ "$1 $2" = "container exists" ] && { [ -e "%s/open" ]; exit; }\n'
            '[ "$1" = inspect ] && { cat "%s/inspect" 2>/dev/null || exit 125; exit 0; }\nexit 0\n' % (CALLS, T, T))
os.chmod(os.path.join(BIN, "podman"), 0o755)
ENV = dict(os.environ, HOME=HOME, ANI_PERMISSIONS_FILE=CONF, PATH=BIN + os.pathsep + os.environ["PATH"])
passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def run(*args, stdin=""):
    p = subprocess.run(["sh", TOOL] + list(args), env=ENV, input=stdin, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def calls():
    try:
        with open(CALLS) as f:
            return f.read()
    except OSError:
        return ""


DOCS, DL = os.path.join(HOME, "Documents"), os.path.join(HOME, "Downloads")
rc, out = run("show")
check("show with no settings file: everything off by default, line in the training order",
      rc == 0 and out.splitlines()[0] == "[permissions: internet=off files=off computer=off]" and
      "voice (hear and speak): off" in out, out)
rc, out = run()
check("no arguments means show", rc == 0 and out.startswith("[permissions:"), out)
rc, out = run("allow", "upgrades")
check("allow upgrades: kept in the settings, and no other permission changes",
      rc == 0 and "upgrades=on" in open(CONF).read() and "[permissions: internet=off files=off computer=off]" in out, out)
rc, out = run("allow", "voice")
check("another change leaves upgrades as it was", "upgrades=on" in open(CONF).read(), out)
run("revoke", "voice")
rc, out = run("revoke", "upgrades")
check("revoke upgrades", rc == 0 and "upgrades=off" in open(CONF).read(), out)
rc, out = run("revoke", "internet")
check("revoke internet: line shows internet=off", rc == 0 and "[permissions: internet=off files=off computer=off]" in out, out)
check("settings file is plain lines, user-owned, mode 0600", open(CONF).read().splitlines()[1:] == ["internet=off", "files=off", "voice=off", "upgrades=off"] and
      os.stat(CONF).st_uid == os.getuid() and (os.stat(CONF).st_mode & 0o777) == 0o600, open(CONF).read())
rc, out = run("allow", "internet")
check("allow internet: back on", rc == 0 and "internet=on" in out, out)
rc, out = run("allow", "files", DOCS)
check("allow files FOLDER: files=on and the folder listed", rc == 0 and "files=on" in out and DOCS in out, out)
check("the folder is stored once, as an absolute path", open(CONF).read().count("folder=" + DOCS) == 1)
rc, out = run("allow", "files", DOCS)
check("the same folder twice is stored once", open(CONF).read().count("folder=" + DOCS) == 1)
rc, out = run("allow", "files", "~/nothing-here")
check("a folder that does not exist: refused, nothing changed", rc == 1 and "no folder" in out, out)
rc, out = run("allow", "files", "/")
check("the whole computer (/): refused", rc == 1 and "whole computer" in out and "folder=/\n" not in open(CONF).read(), out)
rc, out = run("allow", "files", HOME, stdin="no\n")
check("home folder: asks first, 'no' changes nothing", rc == 1 and "whole home folder" in out and
      "folder=%s\n" % HOME not in open(CONF).read(), out)
rc, out = run("allow", "files", HOME, stdin="yes\n")
check("home folder: 'yes' allows it", rc == 0 and "folder=%s\n" % HOME in open(CONF).read(), out)
run("revoke", "files", HOME)
rc, out = run("allow", "files", os.path.join(T, "a,b"))
check("a folder with a comma in its name: refused (it would break the mount)", rc == 1 and "comma" in out, out)
rc, out = run("allow", "files")
check("allow files with no folder: says how", rc == 2 and "ani-permissions allow files ~/Documents" in out, out)
run("allow", "files", DL)
rc, out = run("revoke", "files", DOCS)
check("revoke one folder: the other stays, files still on", rc == 0 and "files=on" in out and DL in out and
      DOCS not in open(CONF).read(), out)
rc, out = run("revoke", "files", DOCS)
check("revoke a folder that was not allowed: says so", rc == 1 and "not allowed" in out, out)
rc, out = run("revoke", "files")
check("revoke files: all folders gone, files=off", rc == 0 and "files=off" in out and "folder=" not in open(CONF).read(), out)
rc, out = run("settings")
check("settings (for run_pod.sh): internet and files", out.strip() == "internet=on files=off", out)
rc, out = run("allow", "computer")
check("allow computer: not in this version, nothing changed", rc == 1 and "can't do things on your computer" in out and
      "computer" not in open(CONF).read(), out)
rc, out = run("allow", "camera")
check("unknown permission: refused", rc == 2 and "no permission called" in out, out)
rc, out = run("grant", "internet")
check("unknown action: the usage line", rc == 2 and out.startswith("Use: ani-permissions"), out)

# restart: only when the chat is open, and only its governor is stopped (the pod's run_pod.sh starts ANI again)
open(CALLS, "w").close()
run("revoke", "internet")
check("chat not open: nothing is stopped", "podman stop" not in calls(), calls())
open(os.path.join(T, "open"), "w").close()
rc, out = run("allow", "internet")
check("chat open: the governor is stopped so ANI restarts with the change", "podman stop -t 3 ani-governor" in calls()
      and "restarting" in out, calls())
open(CALLS, "w").close()
run("show")
check("show never restarts anything", "podman stop" not in calls(), calls())
check("the tool never touches memory", "volume" not in calls() and "secret" not in calls(), calls())

# --- security layer v1 part 2: fixed key list, 0600, voice switch, containment in show ------------------------
LOG = os.path.join(os.path.dirname(CONF), "permissions.log")
def logtext():
    try:
        with open(LOG) as f:
            return f.read()
    except OSError:
        return ""
rc, out = run("allow", "voice")
check("allow voice: voice on, the training line unchanged", rc == 0 and "voice (hear and speak): on" in out and
      "voice=on" in open(CONF).read() and "[permissions: internet=on files=off computer=off]" in out, out)
rc, out = run("voice")
check("voice (for the launcher): on", out.strip() == "on", out)
rc, out = run("revoke", "voice")
check("revoke voice: off again", rc == 0 and "voice (hear and speak): off" in out, out)

with open(CONF, "w") as f:
    f.write("internet=on\nfiles=on\nfolder=%s\ncamera=on\nANI_PERMISSIONS=internet=on\n$(touch %s/pwned)\n"
            "voice=maybe\nfolder=relative/path\nfolder=/x,y\n# a comment\n\n" % (DOCS, T))
os.chmod(CONF, 0o644)
open(LOG, "w").close()
rc, out = run("show")
check("unknown keys are ignored: known ones still read", rc == 0 and "internet=on files=on" in out and DOCS in out, out)
check("unknown keys are logged", "unknown key 'camera'" in logtext() and "unknown key 'ANI_PERMISSIONS'" in logtext(), logtext())
check("a line with no '=' is logged and never run", "not key=value" in logtext() and not os.path.exists(os.path.join(T, "pwned")), logtext())
check("bad values are ignored and logged (voice=maybe stays off)", "voice must be on or off" in logtext() and
      "voice (hear and speak): off" in out, out + logtext())
check("relative folder ignored and logged", "absolute path" in logtext() and "relative/path" not in out, out)
check("folder with a comma ignored and logged", "colon, comma" in logtext() and "/x,y" not in out, out)
check("mode 0644 is set back to 0600, and logged", (os.stat(CONF).st_mode & 0o777) == 0o600 and "set to 600" in logtext(), logtext())
check("ignored lines also warn on stderr", "ani-permissions: line" in out, out)
rc, out = run("settings")
check("settings for run_pod.sh carry only known keys", out.splitlines()[0] == "internet=on files=on", out)
rc, out = run("revoke", "files")
check("the next write drops the ignored lines", "camera" not in open(CONF).read() and "$(" not in open(CONF).read(), open(CONF).read())
os.remove(CONF)

# containment: from the running model container when ANI is open
INSPECT = os.path.join(T, "inspect")
with open(INSPECT, "w") as f:
    f.write("true|none|true|0|[no-new-privileges]|65534:65534\n")
rc, out = run("show")
check("show, ANI open and boxed: containment read from the running container",
      "read from the running model container" in out and
      "model: no network, read-only, no capabilities, no new privileges, not root" in out, out)
check("show asks podman about the model container", "inspect" in calls() and "ani-model" in calls(), calls())
with open(INSPECT, "w") as f:
    f.write("true|slirp4netns|false|11|[]|\n")
rc, out = run("show")
check("show, ANI open and NOT boxed: says so, not a fixed string",
      "HAS NETWORK (slirp4netns), WRITABLE, HAS CAPABILITIES (11), CAN GAIN PRIVILEGES, RUNS AS ROOT" in out, out)
os.remove(INSPECT)
rc, out = run("show")
check("show, ANI not open: the box run_pod.sh will use at the next start",
      "ANI is not open" in out and "model: no network, read-only, no capabilities, no new privileges, not root" in out, out)
# the not-open path really reads run_pod.sh: a copy with the box loosened shows it loosened
import shutil
G2 = os.path.join(T, "gov2"); os.makedirs(G2)
shutil.copy(TOOL, G2)
src = open(os.path.join(os.path.dirname(TOOL), "run_pod.sh")).read()
src = src.replace('MODEL_NET=none', 'MODEL_NET=slirp4netns').replace('BOX="--read-only ', 'BOX="')
open(os.path.join(G2, "run_pod.sh"), "w").write(src)
p = subprocess.run(["sh", os.path.join(G2, "permissions.sh"), "show"], env=ENV, capture_output=True, text=True)
check("show follows run_pod.sh's real flags (loosened copy shows HAS NETWORK, WRITABLE)",
      "HAS NETWORK (slirp4netns), WRITABLE" in p.stdout, p.stdout + p.stderr)
os.remove(os.path.join(G2, "run_pod.sh"))
p = subprocess.run(["sh", os.path.join(G2, "permissions.sh"), "show"], env=ENV, capture_output=True, text=True)
check("no run_pod.sh: containment unknown, never claimed", "Containment: unknown" in p.stdout, p.stdout)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
