#!/usr/bin/env python3
"""Tests for the ani-memory tool (governor/memory.sh). No real Podman or keyring: stand-ins on PATH keep a small
pretend state (volumes, secrets, containers, keyring entries) in a temporary folder and record every call.
    python3 ANI_Linux/support/governor/tests/test_memory_tool.py
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
TOOL = os.path.join(GOV, "memory.sh")
T = tempfile.mkdtemp()
BIN = os.path.join(T, "bin")
ST = os.path.join(T, "state")
CALLS = os.path.join(T, "calls")
os.makedirs(BIN)

# podman stand-in: state is one file per thing, ST/volume/<name>, ST/secret/<name>, ST/pod/<name>, ST/container/<name>.
PODMAN = r'''#!/bin/sh
echo "podman $*" >> "%(calls)s"
S="%(st)s"
case "$1 $2" in
  "volume exists") [ -e "$S/volume/$3" ]; exit ;;
  "volume rm") n=$3; [ "$n" = -f ] && n=$4; [ -e "$S/stuck" ] && exit 2
               [ -e "$S/volume/$n" ] || exit 1; rm -f "$S/volume/$n"; exit 0 ;;
  "secret inspect") [ -e "$S/secret/$3" ]; exit ;;
  "secret rm") [ -e "$S/secret/$3" ] || exit 1; rm -f "$S/secret/$3"; exit 0 ;;
  "pod exists") [ -e "$S/pod/$3" ]; exit ;;
  "pod rm") [ -e "$S/unstoppable" ] && exit 0; rm -f "$S/pod/$4"; exit 0 ;;
  "container exists") [ -e "$S/container/$3" ]; exit ;;
esac
[ "$1" = rm ] && { [ -e "$S/unstoppable" ] && exit 0; rm -f "$S/container/$3"; exit 0; }
exit 0
'''
# secret-tool stand-in: one keyring entry per key name, ST/keyring/<key>.
SECRET_TOOL = r'''#!/bin/sh
echo "secret-tool $*" >> "%(calls)s"
S="%(st)s"
case "$1" in
  lookup) [ -e "$S/keyring/$5" ] && cat "$S/keyring/$5"; [ -e "$S/keyring/$5" ]; exit ;;
  clear) rm -f "$S/keyring/$5"; exit 0 ;;
esac
exit 1
'''
for name, body in (("podman", PODMAN), ("secret-tool", SECRET_TOOL)):
    p = os.path.join(BIN, name)
    with open(p, "w") as f:
        f.write(body % {"calls": CALLS, "st": ST})
    os.chmod(p, 0o755)

ENV = {k: v for k, v in os.environ.items() if k not in ("POD", "MEMORY", "KEYNAME")}
ENV["PATH"] = BIN + os.pathsep + os.environ["PATH"]
# Never reach the real tools: the stand-ins must be the ones found.
for name in ("podman", "secret-tool"):
    if shutil.which(name, path=ENV["PATH"]) != os.path.join(BIN, name):
        sys.exit("stand-in %s is not first on PATH; refusing to run" % name)

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def setup(volumes=("ani-memory", "ani-models", "ani-pairing"), secrets=(), keyring=(), pods=(), containers=(),
          flags=()):
    shutil.rmtree(ST, ignore_errors=True)
    for kind, names in (("volume", volumes), ("secret", secrets), ("keyring", keyring), ("pod", pods),
                        ("container", containers)):
        os.makedirs(os.path.join(ST, kind))
        for n in names:
            with open(os.path.join(ST, kind, n), "w") as f:
                f.write("b64:AGE-SECRET-KEY-PRETEND" if kind == "keyring" else "x")
    for fl in flags:
        open(os.path.join(ST, fl), "w").close()
    if os.path.exists(CALLS):
        os.remove(CALLS)


def state():
    return {k: sorted(os.listdir(os.path.join(ST, k))) for k in ("volume", "secret", "keyring", "pod", "container")}


def calls():
    try:
        with open(CALLS) as f:
            return f.read().splitlines()
    except OSError:
        return []


def changing(cs):
    """The calls that change something (everything but the look-ups)."""
    look = ("podman volume exists", "podman secret inspect", "podman pod exists", "podman container exists",
            "secret-tool lookup")
    return [c for c in cs if not c.startswith(look)]


def run(*args, stdin="", env=None):
    p = subprocess.run(["sh", TOOL] + list(args), env=dict(ENV, **(env or {})), input=stdin, capture_output=True,
                       text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


FULL = dict(secrets=("ani-memory-key",), keyring=("ani-memory-key",), pods=("ani",),
            containers=("ani-model", "ani-discovery"))

# --- the dispatcher ------------------------------------------------------------------------------------------------
setup()
rc, out = run()
check("no subcommand: says how, changes nothing", rc == 2 and "ani-memory delete" in out and changing(calls()) == [], out)
rc, out = run("wipe")
check("unknown subcommand: says how, changes nothing", rc == 2 and "Use: ani-memory" in out and calls() == [], out)
rc, out = run("show")
check("show: a plain 'not yet' (item 10), points at /memory, touches nothing", rc == 3 and "/memory" in out and
      "can't" in out and calls() == [], out)
rc, out = run("export", os.path.join(T, "out"))
check("export: a plain 'not yet', touches nothing, makes no folder", rc == 3 and "can't" in out and calls() == [] and
      not os.path.exists(os.path.join(T, "out")), out)

# --- delete: anything but an exact yes changes nothing (test 5, first half) ----------------------------------------
for answer in ("", "no\n", "y\n", "YES\n", "Yes\n", " yes\n", "yes please\n", "yess\n"):
    setup(**FULL)
    before = state()
    rc, out = run("delete", stdin=answer)
    check("delete, answer %r: aborts, nothing changed, nothing stopped or removed" % answer,
          rc == 1 and "Nothing was changed." in out and state() == before and changing(calls()) == [],
          (rc, out, changing(calls())))

setup(**FULL)
rc, out = run("delete", stdin="no\n")
check("delete says exactly what will go before asking",
      "Podman volume ani-memory" in out and "in your keyring" in out and "in Podman's secret store" in out and
      "AI model" in out and "kept" in out and "Type yes" in out, out)

# --- delete with yes: stop, volume, both keys (test 5, second half) ------------------------------------------------
setup(**FULL)
rc, out = run("delete", stdin="yes\n")
s = state()
ch = changing(calls())
check("yes: exit 0 and says it is done", rc == 0 and "Done." in out, out)
check("yes: ANI stopped first, pod and model and discovery, one name per call",
      ch[:3] == ["podman pod rm -f ani", "podman rm -f ani-model", "podman rm -f ani-discovery"] and
      s["pod"] == [] and s["container"] == [], ch)
check("yes: then the memory volume, by name, without -f", ch[3:4] == ["podman volume rm ani-memory"], ch)
check("yes: then the keyring key, then the Podman-store key",
      ch[4:] == ["secret-tool clear app ani key ani-memory-key", "podman secret rm ani-memory-key"], ch)
check("yes: memory volume and both keys gone", "ani-memory" not in s["volume"] and s["secret"] == [] and
      s["keyring"] == [], s)
check("yes: models volume (and other ANI volumes) never touched", s["volume"] == ["ani-models", "ani-pairing"] and
      not any("ani-models" in c or "ani-pairing" in c for c in calls()), calls())
check("yes: each step reported in plain words", "Stopping ANI" in out and "ANI is stopped." in out and
      "Removed ANI's memory." in out and "from your keyring" in out and "from Podman's secret store" in out, out)
check("yes: the key value is never printed", "AGE-SECRET-KEY" not in out, out)

# --- safe when parts are already gone ------------------------------------------------------------------------------
setup(volumes=("ani-models",), keyring=("ani-memory-key",))
rc, out = run("delete", stdin="yes\n")
ch = changing(calls())
check("volume already gone: no volume rm, says so, still removes the keyring key",
      rc == 0 and "already gone" in out and not any("volume rm" in c for c in ch) and state()["keyring"] == [] and
      "There was no memory key in Podman's secret store." in out and "ANI is not running." in out, (out, ch))
check("volume already gone: models volume still there", state()["volume"] == ["ani-models"], state())

setup(volumes=("ani-memory", "ani-models"))
rc, out = run("delete", stdin="yes\n")
check("no key anywhere (memory only): volume removed, both key steps say there was none, exit 0",
      rc == 0 and state()["volume"] == ["ani-models"] and "There was no memory key in your keyring." in out and
      not any(c.startswith(("secret-tool clear", "podman secret rm")) for c in calls()), out)

setup(volumes=("ani-models",))
rc, out = run("delete", stdin="")
check("nothing at all to delete: says so, does not ask, changes nothing",
      rc == 0 and "no ANI memory" in out and "Type yes" not in out and changing(calls()) == [], out)

setup(volumes=("ani-memory", "ani-models"), secrets=("ani-memory-key",))
rc, out = run("delete", stdin="yes\n")
check("no keyring entry (key only in Podman's store, as with no keyring): that key removed",
      rc == 0 and state()["secret"] == [] and "There was no memory key in your keyring." in out, out)

setup(**FULL)
nost = os.path.join(T, "nost")
os.makedirs(nost, exist_ok=True)
for tool, target in (("sh", shutil.which("sh")), ("timeout", shutil.which("timeout")), ("cat", shutil.which("cat")),
                     ("rm", shutil.which("rm")), ("podman", os.path.join(BIN, "podman"))):
    os.symlink(target, os.path.join(nost, tool))
p = subprocess.run([shutil.which("sh"), TOOL, "delete"], env=dict(ENV, PATH=nost), input="yes\n",
                   capture_output=True, text=True, timeout=60)
check("no secret-tool on this computer: volume and Podman-store key still removed",
      p.returncode == 0 and "ani-memory" not in state()["volume"] and state()["secret"] == [], p.stdout + p.stderr)

# --- failure paths: nothing half done ------------------------------------------------------------------------------
setup(flags=("unstoppable",), **FULL)
rc, out = run("delete", stdin="yes\n")
s = state()
check("ANI cannot be stopped: stops there, memory and keys kept",
      rc == 1 and "could not be stopped" in out and "ani-memory" in s["volume"] and s["keyring"] and s["secret"], out)

setup(flags=("stuck",), **FULL)
rc, out = run("delete", stdin="yes\n")
s = state()
check("volume cannot be removed: says so, the keys are kept (no locked-out half state)",
      rc == 1 and "could not be removed" in out and "ani-memory" in s["volume"] and s["keyring"] and s["secret"] and
      not any(c.startswith(("secret-tool clear", "podman secret rm")) for c in calls()), out)

# --- names from the installer --------------------------------------------------------------------------------------
setup(volumes=("ani-test-memory", "ani-memory", "ani-models"), keyring=("ani-test-key",), pods=("anitest",))
rc, out = run("delete", stdin="yes\n", env={"MEMORY": "ani-test-memory", "KEYNAME": "ani-test-key", "POD": "anitest"})
s = state()
check("MEMORY/KEYNAME/POD from the launcher are used; other volumes untouched",
      rc == 0 and s["volume"] == ["ani-memory", "ani-models"] and s["keyring"] == [] and s["pod"] == [], (out, s))
for bad in ("ani-models", "my-models"):
    setup(**FULL)
    rc, out = run("delete", stdin="yes\n", env={"MEMORY": bad})
    check("MEMORY=%r is refused before anything happens" % bad,
          rc == 2 and "Nothing was changed." in out and changing(calls()) == [] and "ani-models" in state()["volume"],
          out)

# --- install, launch, upgrade and uninstall carry it, like ani-permissions -----------------------------------------
SUP = os.path.dirname(GOV)


def src(path):
    with open(path) as f:
        return f.read()


inst, launch, uninst, upg = (src(os.path.join(SUP, n)) for n in ("install.sh", "launch.sh", "uninstall.sh",
                                                                    os.path.join("governor", "upgrade.sh")))
# install, upgrade publish and the uninstaller's files.txt all use ONE list: `upgrade.sh files` (Containerfile + host
# files). memory.sh runs on the host, so it must be in that list.
ONE_LIST = subprocess.run(["sh", os.path.join(GOV, "upgrade.sh"), "files"], capture_output=True, text=True).stdout.split()
check("memory.sh is in the one file list (upgrade.sh files)", "memory.sh" in ONE_LIST, ONE_LIST)
check("install copies the one list", "upgrade.sh\" files" in inst.split("GOV_FILES=")[1].splitlines()[0])
# Run install.sh's own ani-memory line: the program it writes must pass the install's names on to memory.sh.
line = [ln for ln in inst.splitlines() if '"$BIN/ani-memory"' in ln and ln.startswith("printf")]
IB = os.path.join(T, "inst-bin")
os.makedirs(IB)
gd = os.path.join(T, "gov dir")
os.makedirs(gd)
with open(os.path.join(gd, "memory.sh"), "w") as f:
    f.write('echo "MEMORY=$MEMORY KEYNAME=$KEYNAME ARGS=$*"\n')
if line:
    subprocess.run(["sh", "-c", line[0] + ' && chmod +x "$BIN/ani-memory"'], env=dict(ENV, BIN=IB, MEMORY="ani-test-memory", KEYNAME="ani-test-key",
                                                    GOVDIR=gd), check=False)
prog = os.path.join(IB, "ani-memory")
got = subprocess.run([prog, "delete", "x"], env=ENV, capture_output=True, text=True).stdout if os.access(prog, os.X_OK) else ""
check("install writes the ani-memory program, which runs memory.sh with the install's names",
      len(line) == 1 and got.strip() == "MEMORY=ani-test-memory KEYNAME=ani-test-key ARGS=delete x", (line, got))
check("launch puts ani-memory in place when an older install lacks it", '"$B/ani-memory"' in launch and
      "memory.sh" in launch)
pub = subprocess.run(["sh", os.path.join(GOV, "upgrade.sh"), "publish"], capture_output=True, text=True).stdout
check("upgrade publishes memory.sh", "file governor/memory.sh " in pub, pub[-400:])
check("uninstall removes ani-memory, and the files in files.txt (which install writes from the one list)",
      "local/bin/ani-memory" in uninst and "files.txt" in uninst.split("for f in Containerfile")[1].split("do")[0]
      and "$GOV_FILES > \"$GOVDIR/files.txt\"" in inst)

# --- the chat still refuses, and now points at ani-memory delete (test 7) ------------------------------------------
sys.path.insert(0, GOV)
import gate  # noqa: E402

for ask in ("delete all your memory", "please delete your memory", "wipe all of your memories", "forget everything"):
    check("%r is the forget refusal" % ask, gate.classify(ask) == "forget", gate.classify(ask))
for lang, text in gate.FIXED["forget"].items():
    check("forget reply (%s): still a refusal, names ani-memory delete" % lang, "ani-memory delete" in text, text)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
