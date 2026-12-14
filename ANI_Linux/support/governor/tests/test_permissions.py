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
T = tempfile.mkdtemp()
HOME = os.path.join(T, "home")
CONF = os.path.join(T, "conf", "permissions")
BIN = os.path.join(T, "bin")
CALLS = os.path.join(T, "calls")
for d in (HOME, BIN, os.path.join(HOME, "Documents"), os.path.join(HOME, "Downloads"), os.path.join(T, "a,b")):
    os.makedirs(d)
with open(os.path.join(BIN, "podman"), "w") as f:
    f.write('#!/bin/sh\necho "podman $*" >> "%s"\n'
            '[ "$1 $2" = "container exists" ] && { [ -e "%s/open" ]; exit; }\nexit 0\n' % (CALLS, T))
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
check("show with no settings file: the defaults, in the training order",
      rc == 0 and out.strip() == "[permissions: internet=on files=off computer=off]", out)
rc, out = run()
check("no arguments means show", rc == 0 and out.startswith("[permissions:"), out)
rc, out = run("revoke", "internet")
check("revoke internet: line shows internet=off", rc == 0 and "[permissions: internet=off files=off computer=off]" in out, out)
check("settings file is plain lines, user-owned", open(CONF).read().splitlines()[1:] == ["internet=off", "files=off"] and
      os.stat(CONF).st_uid == os.getuid(), open(CONF).read())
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

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
