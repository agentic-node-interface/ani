#!/usr/bin/env python3
"""ani-memory show and export (V1-MEMORY-IAM-PLAN-2026-12-18, section 4 test 4; threepio review 9; sandcrawler 5).
Fake age, no model, no real Podman or keyring: stand-ins on PATH, as in test_memory_tool.py. The podman stand-in runs
memory_export.py itself for `podman run`, with the volume, key and export folder it was given mapped to temp folders,
so memory.sh and the helper are tested together without a container.
    python3 ANI_Linux/support/governor/tests/test_memory_export.py
"""
import base64
import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))   # repository top
TOOL = os.path.join(GOV, "memory.sh")
HELPER = os.path.join(GOV, "memory_export.py")
T = tempfile.mkdtemp()
MEM, KEY, OTHER_KEY = os.path.join(T, "memory"), os.path.join(T, "key"), os.path.join(T, "other-key")
KEYTEXT = "AGE-SECRET-KEY-EXPORT-TEST"
os.makedirs(MEM)
for p, k in ((KEY, KEYTEXT), (OTHER_KEY, "AGE-SECRET-KEY-SOMEONE-ELSE")):
    with open(p, "w") as f:
        f.write(k + "\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  TZ="UTC")
os.environ.pop("ANI_USERS", None)
import time  # noqa: E402
time.tzset()                                # TZ=UTC for this process too, as memory.sh gives the container
sys.path.insert(0, GOV)
import governor  # noqa: E402
import memory  # noqa: E402
import memory_export  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def snapshot(top):
    """Every file and folder under top -> its bytes (None for a folder) and mode."""
    out = {}
    for d, ds, fs in os.walk(top):
        for n in ds + fs:
            p = os.path.join(d, n)
            data = None
            if os.path.isfile(p):
                with open(p, "rb") as h:
                    data = h.read()
            out[os.path.relpath(p, top)] = (data, stat.S_IMODE(os.stat(p).st_mode), os.stat(p).st_mtime_ns)
    return out


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


def quiet(fn, *a, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*a, **kw)
    return rc, buf.getvalue()


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


# --- a memory volume: the owner at the root, sam in users/sam, ANI's own record beside them ------------------------
def enc(rel, text):
    path = os.path.join(MEM, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    memory.encrypt_to(path, text)


enc("facts.age", "2026-12-10T10:00:00Z | name | Robin\n2026-12-10T10:01:00Z | note | I like pizza\n")
enc("2026-12-10.log.age", "2026-12-10T10:00:00Z | YOU | my name is Robin\n2026-12-10T10:00:01Z | ANI | Hi Robin.\n")
enc("2026-12-12.log.age", "2026-12-12T09:00:00Z | YOU | what is my name?\n2026-12-12T09:00:01Z | ANI | Robin.\n"
                          "2026-12-12T09:05:00Z | YOU | thanks\n2026-12-12T09:05:01Z | ANI | Any time.\n")
enc("self.json.age", '{"name": "Ani"}\n')
enc("users/sam/facts.age", "2026-12-11T08:00:00Z | name | Sam\n")
enc("users/sam/2026-12-11.log.age", "2026-12-11T08:00:00Z | YOU | call me Sam\n2026-12-11T08:00:01Z | ANI | Hi Sam.\n")
with open(os.path.join(MEM, "users.json"), "w") as f:
    json.dump([{"id": "owner", "name": "Robin", "memory_dir": ""},
               {"id": "sam", "name": "Sam", "tools": ["time", "memory"], "memory_dir": ""}], f)
VOLUME = snapshot(MEM)


def shown(folder, arg=""):
    """What the chat's /memory (or /memory DAY) prints for the person whose folder this is."""
    return quiet(governor.show_memory, memory.Memory(folder), arg)[1]


def chat_lines(out):
    return [l[2:] for l in out.splitlines() if l.startswith("  ")]


def fact_lines(out):
    body = out.split("What I remember about you:\n", 1)[1].split("Days we chatted", 1)[0]
    return [l[2:] for l in body.splitlines()]


# === the helper, directly ==========================================================================================
rc, out = quiet(memory_export.main, ["show"])
check("show: owner by default, facts as /memory words them", rc == 0 and "What ANI remembers about you:" in out and
      all("  " + l in out for l in fact_lines(shown(MEM))), out)
check("show: the days, each with its line count, oldest first",
      "  2026-12-10  2 lines\n  2026-12-12  4 lines\n" in out and "2026-12-11" not in out, out)
check("show: never another person's memory", "Sam" not in out and "call me" not in out, out)
rc, out = quiet(memory_export.main, ["show", "SAM"])
check("show SAM: sam's facts and day, by name, case ignored", rc == 0 and "about Sam:" in out and
      "Your name is Sam" in out and "2026-12-11  2 lines" in out and "Robin" not in out, out)
rc, out = quiet(memory_export.main, ["show", "../x"])
check("show ../x: no such person, nothing shown", rc == 4 and "No one called ../x" in out and "Robin" not in out, out)
check("show wrote nothing to the memory", snapshot(MEM) == VOLUME)

# export: one person
D = os.path.join(T, "out-owner")
os.mkdir(D, 0o755)
old = os.umask(0)                       # modes must not depend on the umask
try:
    rc, out = quiet(memory_export.main, ["export", D])
finally:
    os.umask(old)
check("export: done, says what it wrote", rc == 0 and "facts.txt and 2 day files" in out, out)
check("export: facts.txt and one YYYY-MM-DD.txt per day, nothing else",
      sorted(os.listdir(D)) == ["2026-12-10.txt", "2026-12-12.txt", "facts.txt"], os.listdir(D))
check("export: folder 0700, every file 0600 (even with umask 0)",
      mode(D) == 0o700 and all(mode(os.path.join(D, f)) == 0o600 for f in os.listdir(D)),
      [oct(mode(os.path.join(D, f))) for f in os.listdir(D)] + [oct(mode(D))])
check("export: facts.txt is the facts exactly as /memory shows them",
      read(os.path.join(D, "facts.txt")).splitlines() == fact_lines(shown(MEM)), read(os.path.join(D, "facts.txt")))
for day in ("2026-12-10", "2026-12-12"):
    check("export: %s.txt is that day exactly as /memory %s shows it" % (day, day),
          read(os.path.join(D, day + ".txt")).splitlines() == chat_lines(shown(MEM, day)),
          (read(os.path.join(D, day + ".txt")), shown(MEM, day)))
check("export: readable text, no age header", "FAKE-AGE" not in "".join(read(os.path.join(D, f)) for f in os.listdir(D)))
check("export: the memory volume byte-identical afterwards", snapshot(MEM) == VOLUME)

D = os.path.join(T, "out-sam")
os.mkdir(D)
rc, out = quiet(memory_export.main, ["export", D, "sam"])
check("export sam: only sam's memory", rc == 0 and sorted(os.listdir(D)) == ["2026-12-11.txt", "facts.txt"] and
      read(os.path.join(D, "facts.txt")) == memory.fact_text("2026-12-11T08:00:00Z | name | Sam") + "\n", out)

D = os.path.join(T, "out-all")
os.mkdir(D)
rc, out = quiet(memory_export.main, ["export", D, "--all"])
check("export --all: one 0700 folder per person id, files 0600",
      rc == 0 and sorted(os.listdir(D)) == ["owner", "sam"] and mode(os.path.join(D, "sam")) == 0o700 and
      sorted(os.listdir(os.path.join(D, "owner"))) == ["2026-12-10.txt", "2026-12-12.txt", "facts.txt"] and
      sorted(os.listdir(os.path.join(D, "sam"))) == ["2026-12-11.txt", "facts.txt"] and
      all(mode(os.path.join(D, p, f)) == 0o600 for p in ("owner", "sam") for f in os.listdir(os.path.join(D, p))),
      (out, os.listdir(D)))
check("export --all: says how many people", "memory of 2 people" in out and "3 day files" in out, out)

# a folder that is not empty is refused, and nothing is written
D = os.path.join(T, "out-full")
os.mkdir(D, 0o755)
with open(os.path.join(D, "mine.txt"), "w") as f:
    f.write("my own notes\n")
before = snapshot(D)
rc, out = quiet(memory_export.main, ["export", D])
check("export into a folder that is not empty: refused, plain words", rc == 6 and "is not empty" in out and
      "Nothing was written." in out, out)
check("export into a folder that is not empty: the folder untouched (files, modes)", snapshot(D) == before and
      mode(D) == 0o755, snapshot(D))
rc, out = quiet(memory_export.main, ["export", os.path.join(D, "mine.txt")])
check("export to a file instead of a folder: refused", rc == 6 and "not a folder" in out, out)

# wrong key: locked, nothing written, the memory byte-identical
memory.KEY = OTHER_KEY
D = os.path.join(T, "out-locked")
os.mkdir(D)
rc, out = quiet(memory_export.main, ["export", D])
check("wrong key, export: says the memory cannot be opened", rc == 3 and out.strip() == memory_export.LOCKED, out)
check("wrong key, export: nothing written", os.listdir(D) == [], os.listdir(D))
rc, out = quiet(memory_export.main, ["show"])
check("wrong key, show: the same plain words, no memory shown", rc == 3 and "Robin" not in out and
      "cannot be opened" in out, out)
memory.KEY = os.path.join(T, "no-such-key")
rc, out = quiet(memory_export.main, ["export", D, "--all"])
check("no key at all: locked, nothing written", rc == 3 and os.listdir(D) == [], out)
check("wrong or missing key: the memory volume byte-identical", snapshot(MEM) == VOLUME)
memory.KEY = KEY

# all or nothing: one person whose memory cannot be opened stops the whole --all export
os.replace(os.path.join(MEM, "users/sam/2026-12-11.log.age"), os.path.join(T, "sam-day"))
with open(os.path.join(MEM, "users/sam/2026-12-11.log.age"), "w") as f:
    f.write("FAKE-AGE AGE-SECRET-KEY-SOMEONE-ELSE\n2026-12-11T08:00:00Z | YOU | hidden\n")
SAM_BAD = snapshot(MEM)
rc, out = quiet(memory_export.main, ["export", D, "--all"])
check("--all with one memory that cannot be opened: locked, nothing written for anyone",
      rc == 3 and os.listdir(D) == [] and snapshot(MEM) == SAM_BAD, (out, os.listdir(D)))
os.replace(os.path.join(T, "sam-day"), os.path.join(MEM, "users/sam/2026-12-11.log.age"))
check("the volume restored for the host-tool tests", {k: v[0] for k, v in snapshot(MEM).items()} ==
      {k: v[0] for k, v in VOLUME.items()})

# someone with no memory yet
os.makedirs(os.path.join(MEM, "users", "kim"))
rc, out = quiet(memory_export.main, ["export", D, "kim"])
check("a person with no memory yet: says so, nothing written", rc == 5 and "no memory of kim" in out and
      os.listdir(D) == [], out)
os.rmdir(os.path.join(MEM, "users", "kim"))
rc, out = quiet(memory_export.main, ["export", D, "--bogus"])
check("an unknown option: how to use it, nothing written", rc == 64 and "Use: ani-memory" in out and os.listdir(D) == [])

# === memory.sh with stand-ins ======================================================================================
BIN = os.path.join(T, "bin")
ST = os.path.join(T, "state")
CALLS = os.path.join(T, "calls")
os.makedirs(BIN)
# podman stand-in. State: ST/volume/<name> (its files in ST/data/<name>), ST/secret/<name> (holds the key),
# ST/noimage. Every call is logged as JSON (argv) plus the environment `podman run` was given.
PODMAN = r'''#!%(py)s
import json, os, shutil, subprocess, sys
S, CALLS, HELPER, AGE = %(st)r, %(calls)r, %(helper)r, %(age)r
a = sys.argv[1:]
with open(CALLS, "a") as f:
    f.write(json.dumps({"argv": a, "env": dict(os.environ)}) + "\n")
two = " ".join(a[:2])
if two == "volume exists":
    sys.exit(0 if os.path.exists(os.path.join(S, "volume", a[2])) else 1)
if two == "secret inspect":
    sys.exit(0 if os.path.exists(os.path.join(S, "secret", a[2])) else 1)
if two == "image exists":
    sys.exit(1 if os.path.exists(os.path.join(S, "noimage")) else 0)
if a[:1] != ["run"]:
    sys.exit(0)
mem = key = out = None
env = {"PATH": os.environ["PATH"], "ANI_AGE": AGE, "PYTHONDONTWRITEBYTECODE": "1"}
i = 1
while i < len(a):
    o = a[i]
    if o == "--entrypoint":
        entry, image, rest = a[i + 1], a[i + 2], a[i + 3:]
        break
    if o in ("-v", "--secret", "-e", "--security-opt", "--network", "--mount", "--tmpfs", "--name", "--pod"):
        v = a[i + 1]
        if o == "-v":
            parts = v.split(":")
            if parts[1] == "/memory":
                mem = os.path.join(S, "data", parts[0])
            elif parts[1] == "/run/secrets/ani-memory-key":
                key = parts[0]
            elif parts[1] == "/export":
                out = parts[0]
        elif o == "--secret":
            name, target = v.split(",target=")
            key = os.path.join(S, "secret", name) if target == "ani-memory-key" else None
        elif o == "-e":
            k, _, val = v.partition("=")
            env[k] = val
        i += 2
    else:
        i += 1
if key:                                   # what the container would see, kept for the test to compare
    shutil.copy(key, os.path.join(S, "seen-key"))
env.update(ANI_MEMORY_DIR=mem or os.path.join(S, "no-volume"), ANI_KEY_FILE=key or os.path.join(S, "no-key"))
if entry != "python3" or rest[:1] != ["/governor/memory_export.py"]:
    sys.exit(0)
rest = [out if x == "/export" else x for x in rest[1:]]
sys.exit(subprocess.run([sys.executable, HELPER] + rest, env=env).returncode)
'''
SECRET_TOOL = r'''#!/bin/sh
echo "secret-tool $*" >> "%(calls)s.st"
S="%(st)s"
case "$1" in
  lookup) [ -e "$S/keyring/$5" ] && cat "$S/keyring/$5"; [ -e "$S/keyring/$5" ]; exit ;;
esac
exit 1
'''
for name, body in (("podman", PODMAN), ("secret-tool", SECRET_TOOL)):
    p = os.path.join(BIN, name)
    with open(p, "w") as f:
        f.write(body % {"calls": CALLS, "st": ST, "py": sys.executable, "helper": HELPER, "age": FAKE_AGE})
    os.chmod(p, 0o755)

# A minimal environment, nothing inherited: the stand-in records the environment it gets (to show the key is never
# in it), and a failing check prints that record.
ENV = {"PATH": BIN + os.pathsep + os.environ["PATH"], "HOME": T, "LANG": "C.UTF-8", "TZ": "UTC"}
ENV["XDG_RUNTIME_DIR"] = os.path.join(T, "run")
os.makedirs(ENV["XDG_RUNTIME_DIR"], mode=0o700)
# Never reach the real tools: the stand-ins must be the ones found.
for name in ("podman", "secret-tool"):
    if shutil.which(name, path=ENV["PATH"]) != os.path.join(BIN, name):
        sys.exit("stand-in %s is not first on PATH; refusing to run" % name)

DATA = os.path.join(ST, "data", "ani-memory")


def setup(keyring=True, secret=False, volume=True, image=True, key=KEYTEXT):
    if os.path.isdir(DATA):
        os.chmod(DATA, 0o700)
    shutil.rmtree(ST, ignore_errors=True)
    for d in ("volume", "secret", "keyring", "data"):
        os.makedirs(os.path.join(ST, d))
    if volume:
        open(os.path.join(ST, "volume", "ani-memory"), "w").close()
        shutil.copytree(MEM, DATA)
        os.chmod(DATA, 0o555)              # read-only, as mounted: the helper must not need to write it
    open(os.path.join(ST, "volume", "ani-models"), "w").close()
    if not image:
        open(os.path.join(ST, "noimage"), "w").close()
    if keyring:
        with open(os.path.join(ST, "keyring", "ani-memory-key"), "w") as f:
            f.write("b64:" + base64.b64encode((key + "\n").encode()).decode())
    if secret:
        with open(os.path.join(ST, "secret", "ani-memory-key"), "w") as f:
            f.write(key + "\n")
    for p in (CALLS, CALLS + ".st"):
        if os.path.exists(p):
            os.remove(p)


def calls():
    try:
        with open(CALLS) as f:
            return [json.loads(l) for l in f]
    except OSError:
        return []


def runs():
    return [c for c in calls() if c["argv"][:1] == ["run"]]


def sh(*args):
    p = subprocess.run(["sh", TOOL] + list(args), env=ENV, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


def pair(argv, opt):
    """The value after each `opt` in argv."""
    return [argv[i + 1] for i, x in enumerate(argv[:-1]) if x == opt]


def data_now():
    return {k: v[0] for k, v in snapshot(DATA).items()} if os.path.isdir(DATA) else {}


setup()
DATA_BEFORE = data_now()
rc, out = sh("show")
r = runs()
check("show: prints the owner's facts and days", rc == 0 and "What ANI remembers about you:" in out and
      "Your name is Robin" in out and "2026-12-12  4 lines" in out and "Sam" not in out, out)
check("show: exactly one one-shot container", len(r) == 1, [c["argv"] for c in calls()])
argv = r[0]["argv"] if r else []
check("show: --rm --network none --cap-drop=all no-new-privileges --read-only",
      "--rm" in argv and pair(argv, "--network") == ["none"] and "--cap-drop=all" in argv and
      "no-new-privileges" in pair(argv, "--security-opt") and "--read-only" in argv, argv)
check("show: memory volume mounted read-only, nothing else of ANI's", "ani-memory:/memory:ro" in pair(argv, "-v") and
      not any("ani-models" in x for x in argv) and not any(x.endswith(":/export") for x in pair(argv, "-v")), argv)
keymounts = [v for v in pair(argv, "-v") if ":/run/secrets/ani-memory-key:" in v]
check("show: keyring key goes in as a read-only file on tmpfs (XDG_RUNTIME_DIR)",
      len(keymounts) == 1 and keymounts[0].startswith(ENV["XDG_RUNTIME_DIR"] + "/") and
      keymounts[0].endswith(":ro,z"), keymounts)
check("show: the container got the right key", os.path.exists(os.path.join(ST, "seen-key")) and
      read(os.path.join(ST, "seen-key")).strip() == KEYTEXT)
everything = json.dumps([c["argv"] for c in calls()]) + json.dumps([{k: v for k, v in c["env"].items() if k != "PATH"}
                                                                    for c in calls()])
check("show: the key value is never in any argument or environment value, nor printed",
      KEYTEXT not in everything and base64.b64encode(KEYTEXT.encode()).decode()[:20] not in everything and
      KEYTEXT not in out)
check("show: the key's tmpfs file is gone afterwards", os.listdir(ENV["XDG_RUNTIME_DIR"]) == [],
      os.listdir(ENV["XDG_RUNTIME_DIR"]))
check("show: the memory volume unchanged", data_now() == DATA_BEFORE)
check("show: local time zone given to the container", any(x.startswith("TZ=LOC") for x in pair(argv, "-e")), argv)

setup(keyring=False, secret=True)
rc, out = sh("show", "sam")
argv = runs()[0]["argv"] if runs() else []
check("no keyring entry: key from Podman's secret store as a secret, not a value",
      rc == 0 and pair(argv, "--secret") == ["ani-memory-key,target=ani-memory-key"] and
      not any(":/run/secrets/" in v for v in pair(argv, "-v")) and "Your name is Sam" in out, (out, argv))

setup()
rc, out = sh("show", "nobody")
check("show nobody: no such person, exit 4", rc == 4 and "No one called nobody" in out, out)
os.remove(CALLS)
rc, out = sh("show", "a", "b")
check("show with two names: how to use it", rc == 2 and "Use: ani-memory" in out and runs() == [], out)

setup(volume=False)
rc, out = sh("show")
check("show with no memory volume: says so, runs nothing", rc == 0 and "There is no ANI memory" in out and
      runs() == [], out)
setup(image=False)
rc, out = sh("show")
check("show without the governor image: ANI is not installed", rc == 1 and "not installed" in out and runs() == [], out)

setup(keyring=False, secret=False)
rc, out = sh("show")
check("show with no key anywhere: cannot be opened, exit 3", rc == 3 and "cannot be opened" in out and
      "Robin" not in out, out)
setup(key="AGE-SECRET-KEY-WRONG")
rc, out = sh("show")
check("show with the wrong key: cannot be opened, exit 3, volume unchanged", rc == 3 and "cannot be opened" in out and
      data_now() == DATA_BEFORE, out)

# --- export ---------------------------------------------------------------------------------------------------------
setup()
E = os.path.join(T, "export one")          # a space in the name, too
rc, out = sh("export", E)
argv = runs()[0]["argv"] if runs() else []
check("export: done, says where and that the files are not encrypted", rc == 0 and ("Saved in %s." % E) in out and
      "not encrypted" in out and "facts.txt and 2 day files" in out, out)
check("export: the folder made 0700, files 0600", os.path.isdir(E) and mode(E) == 0o700 and
      sorted(os.listdir(E)) == ["2026-12-10.txt", "2026-12-12.txt", "facts.txt"] and
      all(mode(os.path.join(E, f)) == 0o600 for f in os.listdir(E)), os.listdir(E) if os.path.isdir(E) else None)
check("export: the files belong to this user", all(os.stat(os.path.join(E, f)).st_uid == os.getuid()
                                                   for f in os.listdir(E)))
check("export: same text as the helper writes", read(os.path.join(E, "2026-12-12.txt")) ==
      read(os.path.join(T, "out-owner", "2026-12-12.txt")))
check("export: the folder mounted at /export, label=disable, memory still :ro, no models",
      (os.path.realpath(E) + ":/export") in pair(argv, "-v") and "label=disable" in pair(argv, "--security-opt") and
      "ani-memory:/memory:ro" in pair(argv, "-v") and pair(argv, "--network") == ["none"] and
      not any("ani-models" in x for x in argv), argv)
check("export: key as a file, never a value; its tmpfs file gone", KEYTEXT not in json.dumps(calls()) and
      os.listdir(ENV["XDG_RUNTIME_DIR"]) == [])
check("export: the memory volume unchanged", data_now() == DATA_BEFORE)

setup()
E = os.path.join(T, "export-all")
rc, out = sh("export", E, "--all")
check("export --all: a folder per person", rc == 0 and sorted(os.listdir(E)) == ["owner", "sam"], out)

setup()
E = os.path.join(T, "export-full")
os.mkdir(E)
with open(os.path.join(E, "mine.txt"), "w") as f:
    f.write("mine\n")
before = snapshot(E)


def sh_fresh(*args):
    if os.path.exists(CALLS):
        os.remove(CALLS)
    return sh(*args)


rc, out = sh_fresh("export", E)
check("export into a folder that is not empty: refused before Podman is even asked, nothing written",
      rc == 1 and "is not empty" in out and "Nothing was exported." in out and calls() == [] and snapshot(E) == before,
      (out, calls()))
rc, out = sh_fresh("export", os.path.join(E, "mine.txt"))
check("export to a file: refused, nothing written", rc == 1 and "is not a folder" in out and calls() == [], out)
rc, out = sh_fresh("export")
check("export without a folder: how to use it", rc == 2 and "Use: ani-memory" in out and calls() == [], out)
rc, out = sh_fresh("export", os.path.join(T, "a:b"))
check("export to a name with ':' (Podman's separator): refused, nothing made", rc == 2 and
      not os.path.exists(os.path.join(T, "a:b")) and calls() == [], out)

setup(key="AGE-SECRET-KEY-WRONG")
E = os.path.join(T, "export-locked")
rc, out = sh("export", E)
check("export with the wrong key: cannot be opened, exit 3", rc == 3 and "cannot be opened" in out, out)
check("export with the wrong key: the folder it made is taken away again", not os.path.exists(E))
check("export with the wrong key: the memory volume unchanged", data_now() == DATA_BEFORE)
E = os.path.join(T, "export-locked-empty")
os.mkdir(E)
rc, out = sh("export", E)
check("export with the wrong key into an empty folder: folder kept, still empty", rc == 3 and os.listdir(E) == [], out)

setup(volume=False)
E = os.path.join(T, "export-novol")
rc, out = sh("export", E)
check("export with no memory volume: says so, makes no folder", rc == 1 and "There is no ANI memory" in out and
      "Nothing was exported." in out and not os.path.exists(E) and runs() == [], out)

# --- the image, the file list and the docs carry it -----------------------------------------------------------------
with open(os.path.join(GOV, "Containerfile")) as f:
    copy = [l for l in f if l.startswith("COPY ") and "/governor/" in l and "tools/" not in l]
check("memory_export.py is copied into the governor image", len(copy) == 1 and " memory_export.py " in copy[0], copy)
ONE_LIST = subprocess.run(["sh", os.path.join(GOV, "upgrade.sh"), "files"], capture_output=True, text=True).stdout.split()
check("memory_export.py is in the one file list (install, upgrade, uninstall)", "memory_export.py" in ONE_LIST)
check("README names ani-memory show and export", all(w in read(os.path.join(ROOT, "README.md"))
                                                     for w in ("ani-memory show", "ani-memory export")))
if os.path.isdir(DATA):
    os.chmod(DATA, 0o700)
shutil.rmtree(T, ignore_errors=True)
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
