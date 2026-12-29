#!/usr/bin/env python3
"""ANI answers "are you the latest version?" itself and asks: update now / always keep me updated / not now
(Phil's acceptance test 2026-12-27, task aeb897b0). The governor's half (selfrestart.py) and the computer's half
(upgrade.sh standing and watch, run_pod.sh after exit code 44).

Nothing here reaches the real ANI: podman is a stand-in that only writes down what it was called with, the settings
file is one in a temporary folder, the pod is called "anitest", and no address is fetched (the look is a stand-in).
    python3 ANI_Linux/support/governor/tests/test_self_update.py
"""
import os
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

REAL_CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "ani", "permissions")
ME = sr.HAVE % "0.3.0"


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return None


REAL_BEFORE = read(REAL_CONF)


def put(folder, name, text):
    with open(os.path.join(folder, name), "w") as f:
        f.write(text)


def got(name):
    text = read(os.path.join(OUT, name))
    return None if text is None else text.strip()


def clear():
    for d in (IN, OUT):
        for n in os.listdir(d):
            os.remove(os.path.join(d, n))


def one(owner=True, saved=True, offer="signed"):
    clear()
    if offer:
        put(IN, "offer", "version=9.9.9\nauto=off\nsigned=%s\n" % ("yes" if offer == "signed" else "no"))
    return sr.Restarter(lambda: owner, lambda: saved, version="0.3.0")


# The governor's half ------------------------------------------------------------------------------------------------
def test_version_questions_are_answered_by_the_governor():
    for t in ("are you the latest version?", "Are you the latest version", "ANI, are you the newest version?",
              "what version are you?", "which version are you running?", "what is your version?",
              "is this the latest version?", "do you have the latest version?", "are you up to date?",
              "are you up-to-date?", "do you need an update?", "is there an update for you?",
              "can you check for updates?", "update yourself"):
        assert sr.wanted(t) == "update", t


def test_questions_about_other_things_go_to_the_model():
    for t in ("is this the latest version of Firefox?", "what version of python is this?", "are you the latest model?",
              "what is the latest version of Ubuntu?", "are you updated on the news?", "do you have the latest news?",
              "is there an update for my phone?", "is this the latest?", "are you current on events?",
              "stop updating yourself on the news every hour", "what is the latest?"):
        assert sr.wanted(t) == "", t


def test_newer_signed_version_gives_the_version_and_the_three_way_question():
    r = one()
    said = r.command("are you the latest version?")
    assert said == sr.NEW, said
    for word in ("signed", "update now", "always", "not now"):
        assert word in said, word
    assert "0.3.0" not in said and "9.9.9" not in said      # no numbers unless asked for (Phil 12-29, task 9ef29dbb)
    assert r.pending == "upgrade" and os.listdir(OUT) == []            # asking changes nothing


def test_update_now_upgrades_once_and_sets_nothing():
    for word in ("update now", "yes", "now", "just this once", "ok update", "yes, update now please"):
        r = one()
        r.command("are you the latest version?")
        assert r.answer(word) == (sr.YES, True), word
        assert got("request") == "upgrade" and got("auto") is None, word


def test_always_sets_automatic_upgrades_and_upgrades():
    for word in ("always", "always keep me updated", "always keep yourself updated", "keep me updated",
                 "yes, always", "from now on"):
        r = one()
        r.command("are you the latest version?")
        assert r.answer(word) == (sr.ALWAYS + " " + sr.YES, True), word
        assert got("auto") == "on" and got("request") == "upgrade", word


def test_not_now_changes_nothing():
    for word in ("not now", "no", "later", "not yet", "no thanks", "never", "don't keep me updated"):
        r = one()
        r.command("are you the latest version?")
        assert r.answer(word) == (sr.NO_NEW, False), word
        assert os.listdir(OUT) == [], word


def test_only_the_line_right_after_the_question_counts():
    r = one()
    r.command("are you the latest version?")
    assert r.answer("what is the capital of France?") == (None, False)
    assert r.answer("always") == (None, False) and os.listdir(OUT) == []
    assert one().answer("always keep me updated") == (None, False) and os.listdir(OUT) == []   # nothing was asked


def test_a_version_that_is_not_signed_is_never_always():
    r = one(offer="built")
    assert r.command("are you the latest version?") == sr.NEW_BUILT
    assert "always" not in sr.NEW_BUILT
    assert r.answer("always") == (sr.ALWAYS_SIGNED_ONLY + " " + sr.YES, True)
    assert got("auto") is None and got("request") == "upgrade"
    clear()                                 # an offer from a computer's side that does not say "signed": not signed
    put(IN, "offer", "version=9.9.9\nauto=off\n")
    assert sr.offer() == ("9.9.9", False, False)


def test_unsaved_chat_stops_the_restart_but_always_is_kept():
    r = one(saved=False)
    r.command("are you the latest version?")
    assert r.answer("always") == (sr.ALWAYS + " " + sr.UNSAVED, False)
    assert got("auto") == "on" and got("request") is None


def test_newest_and_cannot_check_leave_the_number_out():
    r = one(offer="")
    said = r.command("are you the latest version?", say=lambda _t: None, wait=0.1)        # nobody answers the look
    assert said == sr.UNKNOWN and got("check") == "" and r.pending == ""

    class Clock:                                            # the computer's side answers while ANI waits
        monotonic = staticmethod(time.monotonic)
        word = "newest"

        @classmethod
        def sleep(cls, _s):
            put(IN, "checked", "123 7 %s\n" % cls.word)
    real, sr.time = sr.time, Clock
    try:
        r = one(offer="")
        assert r.command("are you the latest version?", say=lambda _t: None, wait=5) == sr.NEWEST == "I'm up to date."
        r = one(offer="")                                   # asked for the number: it is said
        assert r.command("what version are you?", say=lambda _t: None, wait=5) == ME + " " + sr.NEWEST
        Clock.word = "unknown"                              # the internet is off: the look could not tell
        r = one(offer="")
        assert r.command("are you the latest version?", say=lambda _t: None, wait=5) == sr.UNKNOWN
        assert r.pending == ""
    finally:
        sr.time = real


def test_no_computer_side_and_other_callers():
    r = one(offer="")
    out = os.environ.pop("ANI_RESTART_OUT")
    try:
        assert r.command("are you the latest version?") == sr.UNKNOWN
        assert r.command("which version is ani running?") == ME + " " + sr.UNKNOWN
        assert r.command("restart yourself") is None
    finally:
        os.environ["ANI_RESTART_OUT"] = out
    assert sr.away_answer("are you the latest version?", "0.3.0") == sr.CHAT_ONLY
    assert sr.away_answer("what is your version number?", "0.3.0") == ME + " " + sr.CHAT_ONLY
    assert sr.away_answer("restart yourself", "0.3.0") == sr.NOT_HERE
    assert sr.away_answer("always keep yourself updated", "0.3.0") == sr.NOT_HERE
    assert sr.have("") == sr.HAVE_NONE and sr.have("1.0; rm") == sr.HAVE_NONE and sr.have(None) == sr.HAVE_NONE


def test_only_an_explicit_ask_says_the_number():
    for t in ("what version are you?", "which version is ani running", "what is your version number",
              "what's your version?", "which version of you is this?"):
        assert sr.asks_version(t) and sr.wanted(t) == "update", t
    for t in ("are you the latest version?", "update yourself", "is there a new version of you?",
              "are you up to date", "do you need an update?", "check for updates"):
        assert not sr.asks_version(t), t
    r = one()                                               # a newer version, asked for the number: both are said
    assert r.command("what version are you?") == ME + " " + sr.NEW
    for text in (sr.NEW, sr.NEW_BUILT, sr.NEW_NOT_OWNER, sr.AUTO_NOW, sr.NEWEST, sr.UNKNOWN, sr.CHAT_ONLY):
        assert "%s" not in text, text


def test_someone_who_is_not_the_owner_is_told_but_never_asked():
    r = one(owner=False)
    assert r.command("are you the latest version?") == sr.NEW_NOT_OWNER
    assert r.pending == "" and r.answer("always") == (None, False)
    assert r.command("always keep yourself updated") == sr.OWNER_ONLY
    r.pending = "upgrade"                   # the owner was asked, then /user changed who is speaking
    r.signed = True
    assert r.answer("always") == (sr.OWNER_ONLY, False)
    assert os.listdir(OUT) == []


def test_automatic_on_and_off_from_the_chat():
    for line, word, said in (("always keep yourself updated", "on", sr.ALWAYS),
                             ("update yourself automatically", "on", sr.ALWAYS),
                             ("turn on automatic updates", "on", sr.ALWAYS),
                             ("stop automatic updates", "off", sr.ALWAYS_OFF),
                             ("turn off automatic updates", "off", sr.ALWAYS_OFF),
                             ("stop updating yourself", "off", sr.ALWAYS_OFF),
                             ("don't update yourself automatically", "off", sr.ALWAYS_OFF)):
        r = one(offer="")
        assert r.command(line) == said, line
        assert got("auto") == word and got("request") is None, line
    assert "stop automatic updates" in sr.ALWAYS and sr.wanted("stop automatic updates") == "auto"


# The computer's half ------------------------------------------------------------------------------------------------
PODMAN = r"""#!/bin/sh
echo "podman $*" >> "$CALLS"
case "$*" in
  "unshare "*) shift; case "$1" in chown) ;; *) "$@" ;; esac ;;
  "inspect "*) echo false ;;
  "exec "*|"container exists "*|"pod inspect "*|"pod exists "*) exit 1 ;;
  "run "*" --rm --pod "*) n=$(cat "$D/n" 2>/dev/null || echo 0); echo $((n+1)) > "$D/n"
     out=$(printf '%s\n' "$*" | tr ' ' '\n' | sed -n 's|^\(/.*/restart/out\):/restart/out:z$|\1|p')
     [ "$n" = 0 ] || exit 0
     if [ -n "$CHANGE" ]; then f="$XDG_CONFIG_HOME/ani/permissions"; sed 's/^upgrades=.*/upgrades=on/' "$f" > "$f.new" && cat "$f.new" > "$f" && rm -f "$f.new"; exit 129; fi
     [ -z "$ASK" ] || echo "$ASK" > "$out/request"
     [ -z "$AUTO" ] || echo "$AUTO" > "$out/auto"
     exit 44 ;;
esac
exit 0
"""
CONF_TEXT = "# ANI permissions. Change them with: ani-permissions\ninternet=on\nfiles=off\nvoice=off\nupgrades=%s\n"


def box():
    """A folder with a stand-in podman first on PATH, its own settings file, and the environment to use them."""
    d = tempfile.mkdtemp(dir=T)
    os.makedirs(d + "/bin")
    os.makedirs(d + "/run", mode=0o700)
    os.makedirs(d + "/config/ani", mode=0o700)
    put(d + "/bin", "podman", PODMAN)
    os.chmod(d + "/bin/podman", 0o755)
    put(d, "calls", "")
    env = dict(os.environ, PATH=d + "/bin:" + os.environ["PATH"], CALLS=d + "/calls", D=d, HOME=d, ASK="", AUTO="", CHANGE="",
               XDG_RUNTIME_DIR=d + "/run", XDG_CONFIG_HOME=d + "/config", ANI_NO_KEYRING="1", ANI_EVENT_CHECK="0",
               POD="anitest", MEMORY="anitest-memory", ANI_LAUNCHER=d + "/ani-chat")
    for k in ("ANI_PERMISSIONS_FILE", "ANI_PERMISSIONS_LOG", "GOVDIR"):
        env.pop(k, None)
    return d, env


def conf(d, upgrades=None):
    if upgrades is not None:
        put(d + "/config/ani", "permissions", CONF_TEXT % upgrades)
        os.chmod(d + "/config/ani/permissions", 0o600)
    return read(d + "/config/ani/permissions")


def standing(d, env, word, link=False):
    os.makedirs(d + "/out", exist_ok=True)
    if link:
        put(d, "elsewhere", word)
        os.symlink(d + "/elsewhere", d + "/out/auto")
    else:
        put(d + "/out", "auto", word)
    return subprocess.run(["sh", GOV + "/upgrade.sh", "standing", d + "/out"], env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=60)


def test_standing_sets_only_the_upgrades_line():
    d, env = box()
    conf(d, "off")
    p = standing(d, env, "on\n")
    assert p.returncode == 0 and conf(d) == CONF_TEXT % "on", (p, conf(d))
    assert not os.path.exists(d + "/out/auto")              # read once
    p = standing(d, env, "off\n")
    assert p.returncode == 0 and conf(d) == CONF_TEXT % "off", (p, conf(d))
    calls = read(d + "/calls")
    for word in (" stop", " rm", " kill", " pull", " run", "prune"):   # the open chat is never touched for this
        assert word not in calls, calls


def test_standing_believes_only_the_two_words():
    d, env = box()
    conf(d, "off")
    for bad in ("", "yes\n", "on; touch %s/x\n" % T, "allow internet\n", "internet\n", "ON\n", "on off\n",
                "\non\n", "x" * 5000):
        p = standing(d, env, bad)
        assert p.returncode == 1 and conf(d) == CONF_TEXT % "off", (bad, p)
        assert not os.path.exists(d + "/out/auto")
    p = standing(d, env, "on\n", link=True)                 # a link planted in the folder leads nowhere
    assert p.returncode == 1 and conf(d) == CONF_TEXT % "off" and read(d + "/elsewhere") == "on\n"
    assert not os.path.exists(T + "/x") and read(d + "/calls") == ""
    p = subprocess.run(["sh", GOV + "/upgrade.sh", "standing", d + "/no-such-folder"], env=env, capture_output=True)
    assert p.returncode == 1


LOOK = '#!/bin/sh\n# stand-in: the look gives what the test says, no address is fetched\n' \
       'case $1 in look) cat "$GOVDIR/look"; exit 0 ;; esac\nexit 0\n'


def wait_for(fn, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.1)
    return False


def test_watch_tells_the_governor_signed_and_takes_always_while_the_chat_is_open():
    d, env = box()
    conf(d, "off")
    gov = d + "/gov"
    os.makedirs(gov)
    put(gov, "upgrade.sh", LOOK)
    put(gov, "look", "9.9.9 signed\n")
    shutil.copy(GOV + "/permissions.sh", gov + "/permissions.sh")
    os.makedirs(d + "/in")
    os.makedirs(d + "/out")
    env.update(GOVDIR=gov, ANI_RESTART_IN=d + "/in", ANI_RESTART_OUT=d + "/out", ANI_WATCH_STEP="0.2")
    w = subprocess.Popen(["sh", GOV + "/upgrade.sh", "watch", d + "/ani-chat"], env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        put(d + "/out", "check", "\n")                      # "are you the latest version?"
        assert wait_for(lambda: read(d + "/in/offer") == "version=9.9.9\nauto=off\nsigned=yes\n"), read(d + "/in/offer")
        assert wait_for(lambda: (read(d + "/in/checked") or "").strip().endswith(" newer"))
        put(d + "/out", "auto", "on\n")                     # "always keep me updated"
        assert wait_for(lambda: read(d + "/in/offer") == "version=9.9.9\nauto=on\nsigned=yes\n"), read(d + "/in/offer")
        assert conf(d) == CONF_TEXT % "on"
        put(d + "/out", "auto", "off\n")                    # "stop automatic updates"
        assert wait_for(lambda: read(d + "/in/offer") == "version=9.9.9\nauto=off\nsigned=yes\n"), read(d + "/in/offer")
        assert conf(d) == CONF_TEXT % "off"
    finally:
        w.kill()
        w.wait()
    # A version built from files is never automatic, whatever the setting says.
    conf(d, "on")
    put(gov, "look", "9.9.9 built\n")
    for n in os.listdir(d + "/in"):
        os.remove(d + "/in/" + n)
    w = subprocess.Popen(["sh", GOV + "/upgrade.sh", "watch", d + "/ani-chat"], env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        put(d + "/out", "check", "\n")
        assert wait_for(lambda: read(d + "/in/offer") == "version=9.9.9\nauto=off\nsigned=no\n"), read(d + "/in/offer")
    finally:
        w.kill()
        w.wait()


def test_watch_looks_as_soon_as_ani_starts():
    # Task cc1a268c: nobody asked and no six hours passed, yet the offer is there for the governor.
    d, env = box()
    conf(d, "off")
    gov = d + "/gov"
    os.makedirs(gov)
    put(gov, "upgrade.sh", LOOK)
    put(gov, "look", "9.9.9 signed\n")
    shutil.copy(GOV + "/permissions.sh", gov + "/permissions.sh")
    os.makedirs(d + "/in")
    os.makedirs(d + "/out")
    env.update(GOVDIR=gov, ANI_RESTART_IN=d + "/in", ANI_RESTART_OUT=d + "/out", ANI_WATCH_STEP="0.2")
    w = subprocess.Popen(["sh", GOV + "/upgrade.sh", "watch", d + "/ani-chat"], env=env, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert wait_for(lambda: read(d + "/in/offer") == "version=9.9.9\nauto=off\nsigned=yes\n"), read(d + "/in/offer")
        assert not os.path.exists(d + "/out/check")
    finally:
        w.kill()
        w.wait()


def run_pod(ask, auto, upgrades="off", change=""):
    d, env = box()
    conf(d, upgrades)
    shutil.copytree(GOV, d + "/gov", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    os.makedirs(d + "/gov.previous")
    shutil.copy(GOV + "/upgrade.sh", d + "/real_upgrade.sh")
    # A stand-in upgrade.sh: says what it was called with; "standing" is the real one; "apply" reports an upgrade.
    put(d + "/gov", "upgrade.sh", 'echo "upgrade $*" >> "$CALLS"\ncase $1 in\n  standing) cp "$D/real_upgrade.sh" '
        '"$(dirname "$0")/standing.sh"; sh "$(dirname "$0")/standing.sh" "$@"; exit $? ;;\n  apply) echo "upgrades='
        '$(sh "$(dirname "$0")/permissions.sh" upgrades)" >> "$CALLS"; exit 10 ;;\nesac\nexit 0\n')
    put(d + "/gov.previous", "upgrade.sh", 'echo "previous $* upgraded=$ANI_UPGRADED" >> "$CALLS"\nexit 0\n')
    env.update(ASK=ask, AUTO=auto, CHANGE=change)
    p = subprocess.run(["sh", d + "/gov/run_pod.sh"], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, timeout=60)
    return p.returncode, read(d + "/calls"), d


def test_run_pod_sets_always_before_it_upgrades():
    rc, calls, d = run_pod("upgrade", "on")
    assert rc == 0 and conf(d) == CONF_TEXT % "on", (rc, calls)
    assert "upgrade standing %s/run" % d in calls and "upgrades=on" in calls, calls
    assert calls.index("upgrade standing") < calls.index("upgrade apply") < calls.index("previous trial"), calls


def test_run_pod_update_now_leaves_the_setting_alone():
    rc, calls, d = run_pod("upgrade", "")
    assert rc == 0 and conf(d) == CONF_TEXT % "off" and "upgrades=off" in calls and "previous trial" in calls, calls


def test_run_pod_a_changed_upgrades_line_is_no_reason_to_start_again():
    # "Always" set by the watcher while the chat was open, then the window is closed: ANI stays closed.
    rc, calls, d = run_pod("", "", change="1")
    assert rc == 129 and conf(d) == CONF_TEXT % "on" and calls.count("--rm --pod anitest") == 1, (rc, calls)
    rc, calls, d = run_pod("restart", "on")                 # one restart was asked for: two starts, not three
    assert rc == 0 and conf(d) == CONF_TEXT % "on" and calls.count("--rm --pod anitest") == 2, calls
    assert "apply" not in calls
    rc, calls, d = run_pod("restart", "allow internet")     # any other word changes nothing
    assert conf(d) == CONF_TEXT % "off" and calls.count("--rm --pod anitest") == 2, calls


def test_the_fixed_address_and_the_signature_check_are_as_they_were():
    text = read(GOV + "/upgrade.sh")
    assert text.count("\nURL=https://raw.githubusercontent.com/agentic-node-interface/ani/main/ANI_Linux/support/latest.txt ") == 1
    assert "${URL:-" not in text and "ANI_UPGRADE_URL" not in text and "ANI_URL" not in text
    assert 'sh "$VERIFY" image "$GREF" >/dev/null 2>&1 || no' in text
    assert 'sh "$VERIFY" blob "$W/latest.txt" "$W/latest.txt.sigstore.json" >/dev/null 2>&1 || exit 0' in text
    assert 'if [ "$MODE" = check ] && [ -n "$GREF" ] && automatic; then' in text   # automatic: signed versions only


def test_the_real_settings_file_was_never_touched():
    assert read(REAL_CONF) == REAL_BEFORE


if __name__ == "__main__":
    passed = failed = 0
    tests = sorted((n, f) for n, f in globals().items() if n.startswith("test_") and callable(f))
    tests.sort(key=lambda nf: nf[0] == "test_the_real_settings_file_was_never_touched")        # that one last
    for name, fn in tests:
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
