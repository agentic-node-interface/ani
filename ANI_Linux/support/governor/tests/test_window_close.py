"""Closing the chat window ends ANI, and a chat that was killed never locks ANI out (task 62eaad11).

Run: python3 test_window_close.py   (no podman needed: a fake one answers and writes down its calls)
"""
import os
import pty
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RUN_POD = os.path.join(HERE, "..", "run_pod.sh")
T = tempfile.mkdtemp()

FAKE = r"""#!/bin/sh
echo "podman $*" >> "$CALLS"
case "$*" in
  "inspect -f {{.State.Running}} "*) echo "${UP:-false}" ;;
  "pod inspect "*ani.starter*) echo "$STARTER" ;;
  "pod inspect "*ani.run*) echo "$OLDRUN" ;;
  "unshare "*) shift; case "$1" in chown) ;; *) "$@" ;; esac ;;
  "run "*" --rm --pod "*) [ -n "$CHAT" ] && exec sleep "$CHAT" ;;
esac
exit 0
"""


def setup(**over):
    d = tempfile.mkdtemp(dir=T)
    os.makedirs(d + "/bin")
    os.makedirs(d + "/run", mode=0o700)
    with open(d + "/bin/podman", "w") as f:
        f.write(FAKE)
    os.chmod(d + "/bin/podman", 0o755)
    env = dict(os.environ, PATH=d + "/bin" + os.pathsep + os.environ["PATH"], CALLS=d + "/calls", HOME=d,
               XDG_RUNTIME_DIR=d + "/run", XDG_CONFIG_HOME=d + "/config", ANI_NO_KEYRING="1", ANI_EVENT_CHECK="0",
               POD="anitest")
    env.pop("ANI_FORCE_RESTART", None)
    env.update(over)
    return d, env


def calls(d):
    try:
        with open(d + "/calls") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def start(env):
    p = subprocess.run(["sh", RUN_POD], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout


def test_closing_the_window_removes_the_pod_and_the_run_folder():
    d, env = setup(CHAT="60")
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe("sh", ["sh", RUN_POD], env)
    for _ in range(100):
        if "--rm --pod anitest" in calls(d):
            break
        time.sleep(0.1)
    before = calls(d)
    assert "--rm --pod anitest" in before and os.listdir(d + "/run")
    os.close(fd)                                             # the person closes the window
    for _ in range(100):
        if os.waitpid(pid, os.WNOHANG)[0]:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        raise AssertionError("still running after its window closed")
    after = calls(d)[len(before):]
    assert "podman pod rm -f anitest" in after and "podman rm -f anitest-model" in after
    assert os.listdir(d + "/run") == []


def test_open_elsewhere_is_left_alone():
    owner = subprocess.Popen(["sh", "-c", "sleep 60; :", "run_pod.sh"])
    try:
        d, env = setup(UP="true", STARTER=str(owner.pid))
        rc, out = start(env)
    finally:
        owner.kill()
        owner.wait()
    assert rc == 0 and "already open" in out
    assert " rm " not in calls(d) and "pod create" not in calls(d)


def test_a_pod_whose_starter_is_gone_is_cleaned_up_and_ani_starts():
    gone = subprocess.Popen(["true"])
    gone.wait()
    d, env = setup(UP="true", STARTER=str(gone.pid))
    old = d + "/run/ani.AbC123"
    os.makedirs(old + "/model")
    with open(old + "/key", "w") as f:
        f.write("x")
    rc, out = start(dict(env, OLDRUN=old))
    assert rc == 0 and "already open" not in out and "a window that is gone" in out
    assert not os.path.exists(old)                           # the key file does not stay behind
    assert "pod create --name anitest" in calls(d)


def test_the_starter_number_reused_by_another_program_does_not_lock_ani_out():
    other = subprocess.Popen(["sleep", "60"])                # alive, but not run_pod.sh
    try:
        d, env = setup(UP="true", STARTER=str(other.pid))
        rc, out = start(env)
    finally:
        other.kill()
        other.wait()
    assert rc == 0 and "already open" not in out and "pod create --name anitest" in calls(d)


def test_only_anis_own_run_folder_is_ever_removed():
    gone = subprocess.Popen(["true"])
    gone.wait()
    d, env = setup(UP="true", STARTER=str(gone.pid))
    keep = d + "/run/ani.AbC123/../../keep00"
    os.makedirs(d + "/run/ani.AbC123")
    os.makedirs(d + "/keep00/model")
    start(dict(env, OLDRUN=keep))
    assert os.path.isdir(d + "/keep00/model")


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
