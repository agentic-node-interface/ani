#!/usr/bin/env python3
"""Tests for the ani-permissions tool (governor/permissions.sh). No real Podman: a stand-in records its calls.
    python3 ANI_Linux/support/governor/tests/test_permissions.py
"""
import os
import shutil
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
# The stand-in answers `podman inspect` with the line in T/model (the running model box), or fails when it is absent.
with open(os.path.join(BIN, "podman"), "w") as f:
    f.write('#!/bin/sh\necho "podman $*" >> "%s"\n'
            '[ "$1 $2" = "container exists" ] && { [ -e "%s/open" ]; exit; }\n'
            '[ "$1" = inspect ] && { cat "%s/model" 2>/dev/null; exit; }\nexit 0\n' % (CALLS, T, T))
os.chmod(os.path.join(BIN, "podman"), 0o755)
ENV = dict(os.environ, HOME=HOME, ANI_PERMISSIONS_FILE=CONF, PATH=BIN + os.pathsep + os.environ["PATH"])
# A PATH with the plain tools the script uses and no podman at all (not even the real one).
NOPODMAN = os.path.join(T, "nopodman")
os.makedirs(NOPODMAN)
for tool in ("sh", "sed", "tail", "head", "cat", "ls", "chmod", "mkdir", "mv", "dirname", "grep", "basename"):
    found = shutil.which(tool)
    if found:
        os.symlink(found, os.path.join(NOPODMAN, tool))
CONFIGURED = "Containment: model: no network, read-only, no capabilities, not root (as run_pod.sh sets it; ANI is not open now)"
passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def run(*args, stdin="", env=None, split=False):
    p = subprocess.run(["sh", TOOL] + list(args), env=env or ENV, input=stdin, capture_output=True, text=True)
    if split:
        return p.returncode, p.stdout, p.stderr
    return p.returncode, p.stdout + p.stderr


def mode(path):
    return os.stat(path).st_mode & 0o777


def calls():
    try:
        with open(CALLS) as f:
            return f.read()
    except OSError:
        return ""


DOCS, DL = os.path.join(HOME, "Documents"), os.path.join(HOME, "Downloads")
rc, out = run("show")
check("show with no settings file: the defaults, in the training order, then the box",
      rc == 0 and out.strip().splitlines() == ["[permissions: internet=on files=off computer=off]", CONFIGURED], out)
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

# The settings file is text with a fixed list of keys (SECURITY-LAYER-V1.md part 2).
check("the settings file is made private: mode 0600", mode(CONF) == 0o600, oct(mode(CONF)))
os.remove(CONF)
run("revoke", "internet")
check("a new settings file is created with mode 0600", mode(CONF) == 0o600, oct(mode(CONF)))
check("its folder is private too (made with 0700)", mode(os.path.dirname(CONF)) == 0o700, oct(mode(os.path.dirname(CONF))))
os.chmod(CONF, 0o644)
rc, out, err = run("show", split=True)
check("found readable by others: set back to 0600 and said on stderr",
      rc == 0 and mode(CONF) == 0o600 and "now private (0600)" in err and "0600" not in out, (oct(mode(CONF)), err))
os.chmod(CONF, 0o666)
rc, out, err = run("settings", split=True)
check("found writable by others (run_pod.sh path): fixed, stdout still only the settings",
      mode(CONF) == 0o600 and out.strip() == "internet=off files=off", (oct(mode(CONF)), out, err))

MARK = os.path.join(T, "ran")
with open(CONF, "w") as f:
    f.write("internet=on\n"
            "camera=on\n"
            "x=$(touch %s)\n"
            "files=`touch %s`\n"
            "internet=$(touch %s)\n"
            "folder=%s; touch %s\n"
            "folder=relative/path\n"
            "folder=/\n"
            "folder=/etc:/files/etc:rw\n"
            "just some words\n"
            "folder=%s\n"
            "files=on\n" % (MARK, MARK, MARK, DOCS, MARK, DL))
os.chmod(CONF, 0o600)
rc, out, err = run("show", split=True)
check("unknown key ignored and logged: camera=on is not a setting", "line 2 " in err and "camera" not in out, err)
check("x=$(...) and backticks are never run, only read as text (and ignored)", not os.path.exists(MARK) and
      "line 3 " in err and "line 4 " in err and "line 5 " in err, err)
check("folder lines that are not an absolute path, or are / or have a colon or comma, are ignored and logged",
      all("line %d " % n in err for n in (7, 8, 9)) and "/etc" not in out and "relative" not in out, err)
ODD = "%s; touch %s" % (DOCS, MARK)
check("a line with no '=' is ignored and logged", "line 10 " in err, err)
check("the good lines still count; a folder line with shell syntax in it is only a (missing) folder name, not run",
      rc == 0 and "[permissions: internet=on files=on computer=off]" in out and "  " + DL in out.splitlines() and
      "  " + ODD in out.splitlines() and not os.path.exists(MARK), out)
rc, out, err = run("folders", split=True)
check("folders (for run_pod.sh): only folder lines on stdout (run_pod.sh skips one that is not a folder), junk on stderr",
      out.splitlines() == [ODD, DL] and "ignored line" in err and "ignored" not in out, (out, err))
run("revoke", "internet")
check("the next change writes the file back clean, still 0600",
      open(CONF).read().splitlines()[1:] == ["internet=off", "files=on", "folder=" + ODD, "folder=" + DL] and
      mode(CONF) == 0o600 and
      not os.path.exists(MARK), open(CONF).read())
rc, out, err = run("show", split=True)
check("a clean file logs nothing", err == "", err)
run("revoke", "files", ODD)

# show prints the containment state (SECURITY-LAYER-V1.md part 2, from part 1's run_pod.sh)
rc, out, err = run("show", env=dict(ENV, PATH=NOPODMAN), split=True)
check("podman absent: show still works and prints the configured box",
      rc == 0 and CONFIGURED in out.splitlines() and err == "", (out, err))
rc, out = run("allow", "internet", env=dict(ENV, PATH=NOPODMAN))
check("podman absent: a change still works (no restart attempted, no error)", rc == 0 and "internet=on" in out and
      CONFIGURED in out, out)
rc, out = run("show")
check("podman there but ANI not open: the configured box", rc == 0 and CONFIGURED in out, out)
with open(os.path.join(T, "model"), "w") as f:
    f.write("true|none|true|[]|65534:65534\n")
rc, out = run("show")
check("ANI open: the box read from the running model container",
      "Containment: model: no network, read-only, no capabilities, not root (checked on the open ANI)" in out, out)
with open(os.path.join(T, "model"), "w") as f:
    f.write("true|slirp4netns|false|[CAP_NET_RAW]|0:0\n")
rc, out = run("show")
check("a model box that is NOT closed is shown as it is, loudly",
      "Containment: model: NETWORK: slirp4netns, WRITABLE, HAS CAPABILITIES, ROOT (checked on the open ANI)" in out, out)
with open(os.path.join(T, "model"), "w") as f:
    f.write("false|none|true|[]|65534:65534\n")
rc, out = run("show")
check("model container there but stopped: the configured box", CONFIGURED in out, out)
os.remove(os.path.join(T, "model"))
RUN_POD = open(os.path.join(os.path.dirname(TOOL), "run_pod.sh")).read()
model_run = [ln for ln in RUN_POD.splitlines() if '--name "$POD-model"' in ln and "podman run" in ln]
box = [ln for ln in RUN_POD.splitlines() if ln.startswith("BOX=")]
check("the configured text matches run_pod.sh: model has --network none, BOX, non-root user",
      len(model_run) == 1 and "--network none" in model_run[0] and "$BOX" in model_run[0] and
      '--user "$MUID:$MUID"' in model_run[0] and "MUID=65534" in RUN_POD, model_run)
check("the configured text matches run_pod.sh: BOX is read-only with no capabilities",
      len(box) == 1 and "--read-only " in box[0] and "--cap-drop=all" in box[0] and "no-new-privileges" in box[0], box)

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
