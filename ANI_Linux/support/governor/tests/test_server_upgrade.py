#!/usr/bin/env python3
"""A server keeps itself current (task 4b7a9496): server_upgrade.sh decides when, upgrade.sh still checks and installs.
Signed versions only, only with automatic upgrades on, never by locking a memory that is open or losing a question held
in RAM; a version that never answers is put back. Nothing here reaches the real ANI or the network: podman and (where
said) upgrade.sh are stand-ins that write down what they were called with.
    python3 ANI_Linux/support/governor/tests/test_server_upgrade.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
SUPPORT = os.path.dirname(GOV)
T = tempfile.mkdtemp()
OLD = "IMAGE='img:1'; FILE='old.gguf'; VOLUME='v'; MEMORY='m'; KEYNAME='k'\nGOV_IMAGE='localhost/g:latest'; GOVDIR='%s'\n"
NEW = "IMAGE='img:2'; FILE='new.gguf'; VOLUME='v'; MEMORY='m'; KEYNAME='k'\nGOV_IMAGE='localhost/g:latest'; GOVDIR='%s'\n"


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def put(path, text, mode=None):
    with open(path, "w") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


PODMAN = r"""#!/bin/sh
echo "podman $*" >> "$CALLS"
case "$*" in
  "container exists "*) [ -e "$D/apiup" ]; exit $? ;;
  "logs "*) cat "$D/apilog" 2>/dev/null; exit 0 ;;
  "stop "*) : > "$D/stopped"; exit 0 ;;
  "wait "*) i=0; while [ ! -e "$D/stopped" ] && [ $i -lt 300 ]; do i=$((i+1)); sleep 0.1; done; rm -f "$D/stopped"; echo 137; exit 0 ;;
  "unshare "*) shift; case "$1" in chown) ;; *) "$@" ;; esac ;;
  "inspect "*) echo false ;;
  "pod inspect "*|"pod exists "*|"secret inspect "*) exit 1 ;;      # no pod yet, no key in Podman's store
esac
exit 0
"""
# A stand-in upgrade.sh. SAYS is what `look` prints (not LOOK: run_pod.sh has a variable of that name); CHECK/APPLY/BACK are the exit codes; an upgrade (10) and a put-back
# (0) rewrite the chat launcher, as the real one does.
UPGRADE = r"""echo "upgrade $* signed_only=${ANI_SIGNED_ONLY:-} upgraded=${ANI_UPGRADED:-}" >> "$CALLS"
case $1 in
  look) [ -z "$SAYS" ] || echo "$SAYS" ;;
  check) [ "${CHECK:-0}" != 10 ] || cp "$D/chat.new" "$2"; exit "${CHECK:-0}" ;;
  apply) [ "${APPLY:-0}" != 10 ] || cp "$D/chat.new" "$2"; exit "${APPLY:-0}" ;;
  back) [ "${BACK:-0}" != 0 ] || { cp "$D/chat.old" "$2"; rm -f "$GOVDIR.previous/unproven"; }; exit "${BACK:-0}" ;;
esac
exit 0
"""
CONF_TEXT = "# ANI permissions. Change them with: ani-permissions\ninternet=on\nfiles=off\nvoice=off\nupgrades=%s\n"


def box(upgrades="on", real_upgrade=False):
    """A server's folders: gov (a copy of the governor's files), gov.previous, ani-chat, ani-server, a stand-in podman."""
    d = tempfile.mkdtemp(dir=T)
    for sub in ("bin", "run", "config/ani", "gov.previous", "unlock"):
        os.makedirs(os.path.join(d, sub), mode=0o700)
    shutil.copytree(GOV, d + "/gov", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    if not real_upgrade:
        put(d + "/gov/upgrade.sh", UPGRADE)
    shutil.copy(d + "/gov/upgrade.sh", d + "/gov.previous/upgrade.sh")
    shutil.copy(d + "/gov/server_upgrade.sh", d + "/gov.previous/server_upgrade.sh")
    put(d + "/bin/podman", PODMAN, 0o755)
    put(d + "/calls", "")
    gd = d + "/gov"
    put(d + "/chat.old", "#!/bin/sh\n" + OLD % gd + "echo chat\n")
    put(d + "/chat.new", "#!/bin/sh\n" + NEW % gd + "echo chat\n")
    put(d + "/ani-chat", read(d + "/chat.old"), 0o755)
    put(d + "/ani-server", "#!/bin/sh\n# made by server.sh\n" + OLD % gd + "export IMAGE FILE\necho server\n", 0o755)
    put(d + "/config/ani/permissions", CONF_TEXT % upgrades, 0o600)
    env = dict(os.environ, PATH=d + "/bin:" + os.environ["PATH"], CALLS=d + "/calls", D=d, HOME=d, GOVDIR=gd,
               XDG_RUNTIME_DIR=d + "/run", XDG_CONFIG_HOME=d + "/config", POD="anitest", SAYS="", ANI_QUIET_TRIES="1")
    for k in ("ANI_PERMISSIONS_FILE", "ANI_PERMISSIONS_LOG", "ANI_UPGRADED", "ANI_SIGNED_ONLY", "CHECK", "APPLY", "BACK"):
        env.pop(k, None)
    return d, env


def su(d, env, *args, prev=False, timeout=60, **more):
    script = d + ("/gov.previous" if prev else "/gov") + "/server_upgrade.sh"
    return subprocess.run(["sh", script] + list(args), env=dict(env, **more), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=timeout)


def calls(d):
    return read(d + "/calls")


# start: before ANI starts -------------------------------------------------------------------------------------------
def test_start_with_nothing_newer_changes_nothing_and_asks_only_for_signed():
    d, env = box()
    before = read(d + "/ani-server")
    p = su(d, env, "start", d + "/ani-server", d + "/ani-chat")
    assert p.returncode == 0 and read(d + "/ani-server") == before, (p.returncode, p.stdout, p.stderr)
    assert "upgrade check %s/ani-chat signed_only=1" % d in calls(d), calls(d)


def test_start_installs_and_brings_ani_servers_settings_up_to_date():
    d, env = box()
    put(d + "/gov.previous/server-tries", "2\n")            # left from an earlier version: a new one counts afresh
    p = su(d, env, "start", d + "/ani-server", d + "/ani-chat", CHECK="10")
    text = read(d + "/ani-server")
    assert p.returncode == 10, (p.returncode, p.stdout, p.stderr)
    assert "FILE='new.gguf'" in text and "old.gguf" not in text and "IMAGE='img:2'" in text, text
    assert text.startswith("#!/bin/sh\n# made by server.sh\n") and text.endswith("export IMAGE FILE\necho server\n"), text
    assert os.access(d + "/ani-server", os.X_OK) and not os.path.exists(d + "/ani-server.new")
    assert not os.path.exists(d + "/gov.previous/server-tries")


def test_start_right_after_an_upgrade_does_not_look_again():
    d, env = box()
    p = su(d, env, "start", d + "/ani-server", d + "/ani-chat", ANI_UPGRADED="1", CHECK="10")
    assert p.returncode == 0 and "upgrade check" not in calls(d), calls(d)


def test_stale_settings_alone_are_brought_up_to_date_first():
    d, env = box()
    shutil.copy(d + "/chat.new", d + "/ani-chat")           # upgraded while ANI ran (run_pod.sh, then ani-server again)
    p = su(d, env, "start", d + "/ani-server", d + "/ani-chat")
    assert p.returncode == 10 and "new.gguf" in read(d + "/ani-server") and "upgrade check" not in calls(d), calls(d)
    p = su(d, env, "start", d + "/ani-server", d + "/ani-chat")          # the second start goes on as usual
    assert p.returncode == 0 and "upgrade check" in calls(d)


def test_a_linked_or_odd_ani_server_is_left_alone():
    d, env = box()
    shutil.copy(d + "/chat.new", d + "/ani-chat")
    os.rename(d + "/ani-server", d + "/real-server")
    os.symlink(d + "/real-server", d + "/ani-server")
    before = read(d + "/real-server")
    p = su(d, env, "start", d + "/ani-server", d + "/ani-chat", ANI_UPGRADED="1")
    assert p.returncode == 0 and read(d + "/real-server") == before
    d, env = box()
    shutil.copy(d + "/chat.new", d + "/ani-chat")
    put(d + "/ani-server", "#!/bin/sh\necho no settings here\n", 0o755)
    p = su(d, env, "start", d + "/ani-server", d + "/ani-chat", ANI_UPGRADED="1")
    assert p.returncode == 0 and read(d + "/ani-server") == "#!/bin/sh\necho no settings here\n"


# trial: a version just installed that has not answered yet ------------------------------------------------------------
def test_trial_gives_two_starts_then_puts_the_older_version_back():
    d, env = box()
    shutil.copy(d + "/chat.new", d + "/ani-chat")
    put(d + "/ani-server", read(d + "/ani-server").replace("img:1", "img:2").replace("old.gguf", "new.gguf"), 0o755)
    put(d + "/gov.previous/unproven", "9.9.9\n")
    for n in ("1", "2"):
        p = su(d, env, "trial", d + "/ani-server", d + "/ani-chat", prev=True)
        assert p.returncode == 0 and read(d + "/gov.previous/server-tries").strip() == n, (n, p.stdout, p.stderr)
        assert "upgrade back" not in calls(d)
    p = su(d, env, "trial", d + "/ani-server", d + "/ani-chat", prev=True)
    assert p.returncode == 10 and "upgrade back %s/ani-chat" % d in calls(d), (p.returncode, p.stdout, calls(d))
    assert "9.9.9" in p.stdout and "is back" in p.stdout and "memory is kept" in p.stdout, p.stdout
    assert "old.gguf" in read(d + "/ani-server") and not os.path.exists(d + "/gov.previous/server-tries")


def test_trial_that_cannot_put_back_says_so_and_lets_ani_start():
    d, env = box()
    put(d + "/gov.previous/unproven", "9.9.9\n")
    put(d + "/gov.previous/server-tries", "2\n")
    p = su(d, env, "trial", d + "/ani-server", d + "/ani-chat", prev=True, BACK="1")
    assert p.returncode == 0 and "could not be put back" in p.stdout and "install line" in p.stdout, p.stdout
    assert not os.path.exists(d + "/gov.previous/server-tries")


def test_trial_with_a_proven_version_does_nothing():
    d, env = box()
    p = su(d, env, "trial", d + "/ani-server", d + "/ani-chat", prev=True)
    assert p.returncode == 0 and calls(d) == "" and not os.path.exists(d + "/gov.previous/server-tries")


# watch: while ANI runs ----------------------------------------------------------------------------------------------
def watch(d, env, unlock=True, seconds=1.5, **more):
    put(d + "/apiup", "")
    args = ["watch", d + "/ani-chat", d + "/flag"] + ([d + "/unlock"] if unlock else [])
    e = dict(env, ANI_LOOK_FIRST="0", ANI_LOOK_EVERY="0.3", **more)
    w = subprocess.Popen(["sh", d + "/gov/server_upgrade.sh"] + args, env=e, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        out, _ = w.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        w.kill()
        out, _ = w.communicate()
        return None, out
    return w.returncode, out


def test_watch_installs_when_memory_is_locked_and_nothing_is_held():
    d, env = box()
    rc, out = watch(d, env, seconds=20, SAYS="9.9.9 signed")
    c = calls(d)
    assert rc == 0 and read(d + "/flag").strip() == "9.9.9" and "podman stop -t 3 anitest-api" in c, (rc, out, c)
    assert c.index("upgrade quiet") < c.index("podman stop"), c
    assert "installing the newer version of ANI (9.9.9)" in out


def test_watch_never_locks_an_open_memory_and_says_so_once():
    d, env = box()
    put(d + "/unlock/key", "AGE-SECRET-KEY-1" + "Q" * 58)
    rc, out = watch(d, env, SAYS="9.9.9 signed")
    assert rc is None and not os.path.exists(d + "/flag") and "podman stop" not in calls(d), (rc, out, calls(d))
    assert calls(d).count("upgrade look") >= 2 and out.count("a newer version of ANI (9.9.9) is ready") == 1, out
    assert "systemctl --user restart ani" in out and "your own device opens it again" in out


def test_watch_never_loses_a_question_held_in_ram():
    d, env = box()
    put(d + "/unlock/held", "")                      # the API's file: a question is held (podman logs say nothing)
    rc, out = watch(d, env, SAYS="9.9.9 signed")
    assert rc is None and not os.path.exists(d + "/flag") and "podman stop" not in calls(d), (rc, out, calls(d))
    assert out.count("is ready") == 1 and "podman logs" not in calls(d), calls(d)


def test_watch_goes_by_the_held_file_not_the_api_messages():
    d, env = box()                                   # the line said once, its turns saved since: nothing is held
    put(d + "/apilog", "ANI API: questions cannot be saved to memory right now (OSError); they are held and written "
        "when memory works\n")
    rc, out = watch(d, env, seconds=20, SAYS="9.9.9 signed")
    assert rc == 0 and read(d + "/flag").strip() == "9.9.9" and "podman logs" not in calls(d), (rc, out, calls(d))


def test_watch_takes_nothing_unsigned_and_nothing_with_automatic_off():
    d, env = box()
    rc, out = watch(d, env, SAYS="9.9.9 built")
    assert rc is None and not os.path.exists(d + "/flag") and out == "" and "podman stop" not in calls(d), (out, calls(d))
    d, env = box(upgrades="off")
    rc, out = watch(d, env, SAYS="9.9.9 signed")
    assert rc is None and not os.path.exists(d + "/flag") and out == "" and "podman stop" not in calls(d), (out, calls(d))
    d, env = box()
    rc, out = watch(d, env, SAYS="newest")
    assert rc is None and not os.path.exists(d + "/flag") and out == ""


def test_watch_with_the_key_on_the_server_installs_at_once():
    d, env = box()                                   # an earlier ANI's key in Podman's store: memory opens by itself
    rc, out = watch(d, env, unlock=False, seconds=20, SAYS="9.9.9 signed")
    assert rc == 0 and read(d + "/flag").strip() == "9.9.9", (rc, out)


def test_watch_ends_when_the_api_is_gone():
    d, env = box()
    put(d + "/apiup", "")
    os.remove(d + "/apiup")
    e = dict(env, ANI_LOOK_FIRST="0", ANI_LOOK_EVERY="0.3", SAYS="9.9.9 signed")
    p = subprocess.run(["sh", d + "/gov/server_upgrade.sh", "watch", d + "/ani-chat", d + "/flag", d + "/unlock"], env=e,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    assert p.returncode == 0 and not os.path.exists(d + "/flag") and "upgrade look" not in calls(d)


# run_pod.sh in server mode ------------------------------------------------------------------------------------------
def run_pod(apply_rc, look="9.9.9 signed"):
    d, env = box()
    put(d + "/ani-server", '#!/bin/sh\necho "ani-server again upgraded=${ANI_UPGRADED:-}" >> "$CALLS"\n', 0o755)
    env.update(ANI_SERVER="1", ANI_NO_KEYRING="1", ANI_KEY_MODE="person", ANI_EVENT_CHECK="0", MEMORY="anitest-memory",
               IMAGE="img", FILE="model.gguf", VOLUME="v", KEYNAME="k", ANI_LAUNCHER=d + "/ani-chat",
               ANI_SERVER_SELF=d + "/ani-server", ANI_LOOK_FIRST="0", ANI_LOOK_EVERY="30", SAYS=look,
               APPLY=str(apply_rc))
    put(d + "/apiup", "")
    p = subprocess.Popen(["sh", d + "/gov/run_pod.sh"], env=env, stdin=subprocess.DEVNULL, stdout=open(d + "/out", "w"),
                         stderr=subprocess.STDOUT)       # a file: run_pod's helpers would hold a pipe open
    return d, p


def test_run_pod_installs_what_its_watcher_found_and_starts_ani_server_again():
    d, p = run_pod(10)
    p.wait(timeout=60)
    out, c = read(d + "/out"), calls(d)
    assert "upgrade apply %s/ani-chat signed_only=1" % d in c and "ani-server again" in c, (out, c)
    assert c.index("podman stop -t 3 anitest-api") < c.index("upgrade apply") < c.index("ani-server again"), c
    assert "memory is locked until your own device opens it" in out and "installing the newer version" in out, out
    assert not [n for n in os.listdir(d + "/run") if n.startswith("ani.")], os.listdir(d + "/run")   # RAM folder gone


def test_run_pod_goes_on_as_it_was_when_nothing_was_installed():
    d, p = run_pod(0)
    try:
        for _ in range(300):
            if calls(d).count("--name anitest-api") >= 2:
                break
            time.sleep(0.1)
        c = calls(d)
        assert "upgrade apply" in c and c.count("--name anitest-api") >= 2 and "ani-server again" not in c, c
    finally:
        p.terminate()
        p.wait(timeout=30)


def test_run_pod_without_ani_server_has_no_watcher():
    d, env = box()
    env.update(ANI_SERVER="1", ANI_NO_KEYRING="1", ANI_KEY_MODE="person", ANI_EVENT_CHECK="0", MEMORY="anitest-memory",
               IMAGE="img", FILE="model.gguf", VOLUME="v", KEYNAME="k", SAYS="9.9.9 signed", ANI_LOOK_FIRST="0")
    env.pop("ANI_LAUNCHER", None)
    env.pop("ANI_SERVER_SELF", None)
    put(d + "/stopped", "")                                  # the API "stops" at once
    p = subprocess.run(["sh", d + "/gov/run_pod.sh"], env=env, stdin=subprocess.DEVNULL, stdout=open(d + "/out", "w"),
                       stderr=subprocess.STDOUT, timeout=60)
    assert "upgrade" not in calls(d) and "--name anitest-api" in calls(d), calls(d)


# A slow computer (task 7071979f): the API runs from `run --name anitest-api` until `wait` returns; the model's socket
# appears when the test makes D/sock, and a question is answered only once it makes D/answers.
SLOW_PODMAN = PODMAN.replace('case "$*" in\n', r"""case "$*" in
  "run "*"--name anitest-api "*) : > "$D/apirunning"; exit 0 ;;
  "inspect -f {{.State.Running}} anitest-api") [ -e "$D/apirunning" ] && echo true || echo false; exit 0 ;;
  "exec anitest-api test -S "*) [ -e "$D/sock" ]; exit $? ;;
  "exec anitest-api python3 "*) echo ask >> "$D/asks"; [ -e "$D/answers" ]; exit $? ;;
  "wait "*) i=0; while [ ! -e "$D/stopped" ] && [ $i -lt 300 ]; do i=$((i+1)); sleep 0.1; done
            rm -f "$D/stopped" "$D/apirunning"; echo 137; exit 0 ;;
""", 1)


def slow_run_pod():
    d, env = box()
    put(d + "/bin/podman", SLOW_PODMAN, 0o755)
    put(d + "/ani-server", '#!/bin/sh\necho "ani-server again" >> "$CALLS"\n', 0o755)
    put(d + "/gov.previous/unproven", "9.9.9\n")
    put(d + "/gov.previous/server-tries", "2\n")
    env.update(ANI_SERVER="1", ANI_NO_KEYRING="1", ANI_KEY_MODE="person", ANI_EVENT_CHECK="0", MEMORY="anitest-memory",
               IMAGE="img", FILE="model.gguf", VOLUME="v", KEYNAME="k", ANI_SOCK_EVERY="0.1", ANI_PROOF_EVERY="0.1")
    for k in ("ANI_LAUNCHER", "ANI_SERVER_SELF"):
        env.pop(k, None)                                     # no watcher: only the proof is under test
    p = subprocess.Popen(["sh", d + "/gov/run_pod.sh"], env=env, stdin=subprocess.DEVNULL, stdout=open(d + "/out", "w"),
                         stderr=subprocess.STDOUT)
    return d, p


def until(cond, seconds=20):
    for _ in range(int(seconds * 10)):
        if cond():
            return True
        time.sleep(0.1)
    return False


def test_a_slow_model_load_still_proves_the_new_version():
    d, p = slow_run_pod()
    try:
        assert until(lambda: os.path.exists(d + "/apirunning")), read(d + "/out")
        time.sleep(1.5)                                      # loading: no socket yet (the old wait gave up after 5 min)
        assert os.path.exists(d + "/gov.previous/unproven") and not os.path.exists(d + "/asks")
        put(d + "/sock", "")
        assert until(lambda: (read(d + "/asks") or "").count("ask") >= 3), read(d + "/asks")   # socket up, no answer yet
        assert os.path.exists(d + "/gov.previous/unproven")
        put(d + "/answers", "")
        assert until(lambda: not os.path.exists(d + "/gov.previous/unproven")), read(d + "/out")
        assert not os.path.exists(d + "/gov.previous/server-tries")
    finally:
        put(d + "/stopped", "")
        p.wait(timeout=30)


def test_a_start_that_stops_before_any_answer_still_counts():
    d, p = slow_run_pod()
    assert until(lambda: os.path.exists(d + "/apirunning")), read(d + "/out")
    put(d + "/sock", "")
    assert until(lambda: os.path.exists(d + "/asks")), read(d + "/out")
    put(d + "/stopped", "")                                  # the API stops without having answered
    p.wait(timeout=30)
    time.sleep(0.5)                                          # the proof's own loop notices and ends
    n = (read(d + "/asks") or "").count("ask")
    time.sleep(0.5)
    assert (read(d + "/asks") or "").count("ask") == n, "the proof kept asking after the API stopped"
    assert read(d + "/gov.previous/unproven") == "9.9.9\n" and read(d + "/gov.previous/server-tries") == "2\n"


# upgrade.sh itself --------------------------------------------------------------------------------------------------
def test_back_puts_the_version_before_this_one_back():
    d, env = box(real_upgrade=True)
    gd, prev = d + "/gov", d + "/gov.previous"
    shutil.rmtree(prev)
    shutil.copytree(gd, prev)
    put(prev + "/marker", "old\n")
    put(prev + "/launcher", read(d + "/chat.old"))
    put(prev + "/unproven", "9.9.9\n")
    shutil.copy(d + "/chat.new", d + "/ani-chat")
    p = subprocess.run(["sh", prev + "/upgrade.sh", "back", d + "/ani-chat"], env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, (p.stdout, p.stderr)
    assert read(gd + "/marker") == "old\n" and read(gd + "/skip").strip() == "9.9.9", os.listdir(gd)
    assert read(d + "/ani-chat") == read(d + "/chat.old") and not os.path.exists(prev + "/unproven")
    shutil.rmtree(prev)                                      # nothing kept: nothing to put back, and it says so (1)
    p = subprocess.run(["sh", gd + "/upgrade.sh", "back", d + "/ani-chat"], env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 1


def test_upgrade_sh_carries_the_servers_file_and_the_signed_only_rule():
    text = read(GOV + "/upgrade.sh")
    files = subprocess.run(["sh", GOV + "/upgrade.sh", "files"], capture_output=True, text=True).stdout.split()
    assert "server_upgrade.sh" in files and "server_key.sh" in files
    assert 'elif [ -n "${ANI_SIGNED_ONLY:-}" ]; then exit 0' in text
    # the signed-only exit comes before anything is offered or installed
    assert text.index("ANI_SIGNED_ONLY") < text.index('if [ "$MODE" = look ]') < text.index("Upgrading ANI."), "order"


# server.sh: what it writes into ani-server ----------------------------------------------------------------------------
def ani_server_tail(d):
    """The lines server.sh puts at the end of ani-server, made by running its own echo lines."""
    src = read(SUPPORT + "/server.sh")
    block = src[src.index('  echo "SELF='):src.index("} > \"$BIN/ani-server\"")]
    assert block.count("echo ") == 6, block
    return subprocess.run(["sh", "-c", 'BIN="$1"\n' + block, "sh", d], capture_output=True, text=True).stdout


def test_ani_server_looks_before_it_starts_and_tells_run_pod_who_it_is():
    d, env = box()
    gd = d + "/gov"
    tail = ani_server_tail(d)
    assert "SELF='%s/ani-server'; CHAT='%s/ani-chat'" % (d, d) in tail, tail
    put(gd + "/run_pod.sh", 'echo "run_pod launcher=$ANI_LAUNCHER self=$ANI_SERVER_SELF file=$FILE" >> "$CALLS"\n')
    put(d + "/ani-server", "#!/bin/sh\n" + OLD % gd + "export IMAGE FILE VOLUME MEMORY KEYNAME GOV_IMAGE GOVDIR\n" + tail, 0o755)
    e = {k: v for k, v in env.items() if k != "GOVDIR"}
    p = subprocess.run([d + "/ani-server"], env=e, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    c = calls(d)
    assert "upgrade check" in c and "run_pod launcher=%s/ani-chat self=%s/ani-server file=old.gguf" % (d, d) in c, (c, p.stderr)
    # A newer signed version at the start: installed, settings brought up to date, started again as the new one.
    put(d + "/calls", "")
    p = subprocess.run([d + "/ani-server"], env=dict(e, CHECK="10"), stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=60)
    c = calls(d)
    assert c.count("upgrade check") == 1 and "file=new.gguf" in c and c.count("run_pod") == 1, (c, p.stderr)
    # That version never answers: two starts, then the older one is back and runs.
    put(d + "/gov.previous/unproven", "9.9.9\n")
    for n in (1, 2, 3):
        put(d + "/calls", "")
        p = subprocess.run([d + "/ani-server"], env=e, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        c = calls(d)
        assert c.count("run_pod") == 1, (n, c, p.stderr)
        assert ("upgrade back" in c) == (n == 3) and ("file=old.gguf" in c) == (n == 3), (n, c)


def test_the_guide_says_how_and_what_it_never_does():
    doc = read(SUPPORT + "/SERVER.md")
    assert "ani-permissions allow upgrades" in doc and "ani-permissions revoke upgrades" in doc
    assert "never\n  restarts for a new version while your memory is open" in doc or \
        "never restarts for a new version while your memory is open" in re.sub(r"\s+", " ", doc)


if __name__ == "__main__":
    passed = failed = 0
    for name, fn in sorted((n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)):
        try:
            fn()
            passed += 1
            print("ok   " + name)
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print("FAIL %s   %s: %s" % (name, type(exc).__name__, str(exc)[:1500]))
    shutil.rmtree(T, ignore_errors=True)
    print("\n%d passed, %d failed" % (passed, failed))
    sys.exit(1 if failed else 0)
