#!/usr/bin/env python3
"""ANI restarts itself (task 1aa8882e): the question, the answer, the quiet wait at a real terminal, and what
run_pod.sh does after exit code 44. Fake podman, no model.
    python3 ANI_Linux/support/governor/tests/test_selfrestart.py
"""
import os
import pty
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
T = tempfile.mkdtemp()
IN, OUT = T + "/in", T + "/out"
os.makedirs(IN)
os.makedirs(OUT)
os.environ.update(ANI_RESTART_IN=IN, ANI_RESTART_OUT=OUT, ANI_MEMORY_DIR=T + "/memory", ANI_LOG=T + "/gov.log")
sys.path.insert(0, GOV)
import selfrestart as sr  # noqa: E402


def put(folder, name, text):
    with open(os.path.join(folder, name), "w") as f:
        f.write(text)


def got(name):
    try:
        with open(os.path.join(OUT, name)) as f:
            return f.read().strip()
    except FileNotFoundError:
        return None


def clear():
    for d in (IN, OUT):
        for n in os.listdir(d):
            os.remove(os.path.join(d, n))


def one(owner=True, saved=True, busy=False):
    clear()
    return sr.Restarter(lambda: owner, lambda: saved, lambda: busy)


def test_only_a_request_to_ani_counts():
    for t in ("restart yourself", "please restart ANI", "can you reboot yourself now?", "ANI, restart yourself",
              "bootstrap yourself"):
        assert sr.wanted(t) == "restart", t
    for t in ("update yourself", "is there a new version of you?", "check for updates", "are you up to date?",
              "upgrade ani please"):
        assert sr.wanted(t) == "update", t
    for t in ("update yourself automatically", "turn on automatic updates", "switch off automatic upgrades"):
        assert sr.wanted(t) == "auto", t
    for t in ("how do I restart my computer?", "restart the router", "is there a new version of Firefox?", "yes",
              "why does windows turn on automatic updates all the time", "restart", "what did you update?",
              "I had to restart yourself-help books"):
        assert sr.wanted(t) == "", t


def test_restart_asks_first_then_yes():
    r = one()
    assert r.command("restart yourself") == sr.AGAIN and got("request") is None
    assert r.answer("yes") == (sr.YES, True) and got("request") == "restart"


def test_a_newer_version_is_offered_and_yes_asks_for_the_upgrade():
    r = one()
    put(IN, "offer", "version=9.9.9\nauto=off\nsigned=yes\n")
    assert r.command("is there a new version of you?") == sr.NEW
    assert r.answer("sure") == (sr.YES, True) and got("request") == "upgrade"


def test_no_later_and_other_lines():
    r = one()
    for word in ("no", "not now", "later"):
        r.command("restart yourself")
        assert r.answer(word) == (sr.NO, False), word
    r.command("restart yourself")
    assert r.answer("what is the capital of France?") == (None, False)
    assert r.answer("yes") == (None, False)                 # only the line right after the question counts
    assert got("request") is None


def test_unsaved_chat_stops_it():
    r = one(saved=False)
    r.command("restart yourself")
    assert r.answer("yes") == (sr.UNSAVED, False) and got("request") is None


def test_only_the_owner():
    assert one(owner=False).command("restart yourself") == sr.OWNER_ONLY


def test_automatic_is_set_from_the_chat_by_one_word_only():
    # Since 2026-12-27 (task aeb897b0) the owner may say it in the chat; the governor leaves only "on" or "off".
    assert one().command("turn on automatic updates") == sr.ALWAYS and os.listdir(OUT) == ["auto"]
    assert got("auto") == "on"
    assert one(owner=False).command("turn on automatic updates") == sr.OWNER_ONLY and os.listdir(OUT) == []


def test_a_bad_offer_is_no_offer():
    r = one()
    for bad in ("version=1.0; rm -rf /\nauto=on", "auto=on", "version=\x1b[2J1", "", "x" * 900):
        put(IN, "offer", bad)
        assert sr.offer() is None, bad
    assert r.quiet(9999) == ""


def test_update_with_nothing_new_and_with_no_answer():
    r = one()
    assert r.command("update yourself", say=lambda _t: put(IN, "checked", ""), wait=0.1) == sr.UNKNOWN
    assert got("check") == ""

    class Clock:                                            # the computer's side answers while ANI waits
        monotonic = staticmethod(time.monotonic)
        n = 0

        @classmethod
        def sleep(cls, _s):                                 # a new answer each look, as the computer's side gives
            cls.n += 1
            put(IN, "checked", "%d 7 newest\n" % cls.n)
    real, sr.time = sr.time, Clock
    try:
        assert r.command("update yourself", say=lambda _t: None, wait=5) == sr.NEWEST
        assert r.command("what version are you?", say=lambda _t: None, wait=5) == sr.HAVE_NONE + " " + sr.NEWEST
    finally:
        sr.time = real


def test_at_the_start_the_offer_comes_after_a_few_quiet_seconds():
    # Task cc1a268c: before the person has typed anything ANI asks at once; later it waits for a pause.
    real, sr.half_typed = sr.half_typed, lambda: False
    try:
        r = one()
        put(IN, "offer", "version=9.9.9\nauto=off\n")
        assert r.quiet(5) == "" and r.quiet(10) == "asked" and r.pending == "upgrade"
        r = one()
        r.spoken = True                                     # a line was typed in this chat
        put(IN, "offer", "version=9.9.9\nauto=off\n")
        assert r.quiet(10) == "" and r.quiet(61) == "asked"
    finally:
        sr.half_typed = real


def test_quiet_rules():
    real, sr.half_typed = sr.half_typed, lambda: False
    try:
        r = one()
        put(IN, "offer", "version=9.9.9\nauto=off\n")
        assert r.quiet(5) == "" and r.quiet(61) == "asked" and r.pending == "upgrade"
        assert r.quiet(9999) == ""                          # a question is waiting
        assert r.answer("no") == (sr.NO_NEW, False)
        assert r.quiet(9999) == ""                          # each version once
        r = one()
        put(IN, "offer", "version=9.9.9\nauto=on\n")
        assert r.quiet(61) == "" and r.quiet(601) == "restart" and got("request") == "upgrade"
        for kw in ({"saved": False}, {"owner": False}, {"busy": True}):
            r = one(**kw)
            put(IN, "offer", "version=9.9.9\nauto=on\n")
            assert r.quiet(9999) == "" and got("request") is None, kw
    finally:
        sr.half_typed = real


CHAT = """
import sys; sys.path.insert(0, %r)
import selfrestart as sr
sr.POLL = 0.1
r = sr.Restarter(lambda: True, lambda: True)
while True:
    line = r.read("> ")
    if line is None: print("RESTART"); break
    print("GOT[%%s]" %% line, flush=True)
    said, now = r.answer(line)
    if now: print("YES"); break
""" % GOV


def terminal(auto, keys, ask="0.6"):
    """Run the wait at a real terminal; keys = [(seconds to wait, bytes)]. Returns all it printed."""
    clear()
    put(IN, "offer", "version=9.9.9\nauto=%s\n" % auto)
    pid, fd = pty.fork()
    if pid == 0:
        os.environ.update(ANI_RESTART_ASK_AFTER=ask, ANI_RESTART_ASK_FIRST=ask, ANI_RESTART_AUTO_AFTER=ask)
        os.execv(sys.executable, [sys.executable, "-c", CHAT])
    for wait, data in keys:
        time.sleep(wait)
        os.write(fd, data)
    out, end = b"", time.time() + 6
    os.set_blocking(fd, False)
    while time.time() < end:
        try:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            out += chunk
        except BlockingIOError:
            time.sleep(0.05)
        except OSError:
            break
    try:
        os.kill(pid, 9)
    except OSError:
        pass
    os.waitpid(pid, 0)
    os.close(fd)
    return out.decode(errors="replace")


def test_terminal_asks_when_quiet_and_reads_the_yes():
    out = terminal("off", [(2, b"yes\n")])
    assert "newer version of me is ready" in out and "9.9.9" not in out and "GOT[yes]" in out and "YES" in out, out


def test_terminal_restarts_by_itself_when_automatic():
    out = terminal("on", [])
    assert "RESTART" in out and got("request") == "upgrade", out


def test_terminal_never_restarts_over_a_half_typed_line():
    out = terminal("on", [(0.3, b"half a li"), (2, b"ne\n")], ask="1")
    assert "GOT[half a line]" in out and out.index("GOT[") < out.index("RESTART"), out


# run_pod.sh after exit code 44 -------------------------------------------------------------------------------------
PODMAN = r"""#!/bin/sh
echo "podman $*" >> "$CALLS"
case "$*" in
  "unshare "*) shift; case "$1" in chown) ;; *) "$@" ;; esac ;;
  "inspect "*) echo false ;;
  "exec "*) exit 1 ;;
  "run "*" --rm --pod "*) n=$(cat "$D/n" 2>/dev/null || echo 0); echo $((n+1)) > "$D/n"
     out=$(printf '%s\n' "$*" | tr ' ' '\n' | sed -n 's|^\(/.*/restart/out\):/restart/out:z$|\1|p')
     [ "$n" = 0 ] || exit 0
     [ -z "$ASK" ] || echo "$ASK" > "$out/request"
     exit 44 ;;
esac
exit 0
"""


def run_pod(ask):
    d = tempfile.mkdtemp(dir=T)
    os.makedirs(d + "/bin")
    os.makedirs(d + "/run", mode=0o700)
    shutil.copytree(GOV, d + "/gov", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    os.makedirs(d + "/gov.previous")
    put(d + "/bin", "podman", PODMAN)
    os.chmod(d + "/bin/podman", 0o755)
    # A stand-in upgrade.sh: says what it was called with; "apply" reports an upgrade.
    put(d + "/gov", "upgrade.sh", 'echo "upgrade $*" >> "$CALLS"\ncase $1 in apply) exit 10 ;; esac\nexit 0\n')
    put(d + "/gov.previous", "upgrade.sh", 'echo "previous $* upgraded=$ANI_UPGRADED" >> "$CALLS"\nexit 0\n')
    env = dict(os.environ, PATH=d + "/bin:" + os.environ["PATH"], CALLS=d + "/calls", D=d, HOME=d, ASK=ask,
               XDG_RUNTIME_DIR=d + "/run", XDG_CONFIG_HOME=d + "/config", ANI_NO_KEYRING="1", ANI_EVENT_CHECK="0",
               POD="anitest", ANI_LAUNCHER=d + "/ani-chat")
    p = subprocess.run(["sh", d + "/gov/run_pod.sh", "a b"], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=60)
    with open(d + "/calls") as f:
        return p.returncode, f.read(), os.listdir(d + "/run"), d


def test_run_pod_restarts_the_same_version():
    rc, calls, left, _ = run_pod("restart")
    assert rc == 0 and calls.count("--rm --pod anitest") == 2 and "apply" not in calls and left == [], calls


def test_run_pod_upgrades_and_hands_over_to_the_trial():
    rc, calls, left, d = run_pod("upgrade")
    assert rc == 0 and "upgrade apply %s/ani-chat" % d in calls and calls.count("--rm --pod anitest") == 1, calls
    assert "previous trial %s/ani-chat a b upgraded=1" % d in calls and left == [], calls


def test_run_pod_believes_only_the_two_words():
    for bad in ("upgrade; touch /tmp/x", "apply /etc/passwd", ""):
        rc, calls, _, _ = run_pod(bad)
        assert rc == 0 and "apply" not in calls and calls.count("--rm --pod anitest") == 2, calls


def test_the_governor_cannot_write_where_the_offer_is():
    _, calls, _, _ = run_pod("restart")
    assert "/restart/in:/restart/in:ro,z" in calls


if __name__ == "__main__":
    passed = failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                passed += 1
                print("ok   " + name)
            except Exception as exc:          # noqa: BLE001
                failed += 1
                print("FAIL %s   %r" % (name, exc))
    shutil.rmtree(T, ignore_errors=True)
    print("\n%d passed, %d failed" % (passed, failed))
    sys.exit(1 if failed else 0)
