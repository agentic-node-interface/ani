#!/bin/sh
# Automated checks: the installer must stop with a friendly message, and change nothing, on the wrong system or
# too-small hardware. Runs anywhere with a POSIX shell; no Podman, network or sudo needed.
#   sh .github/tests/test_install_checks.sh
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
HERE="$ROOT/ANI_Linux/support"
PASS=0; FAIL=0
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/home"
# Fake tools: any call means the installer went past its checks.
for tool in podman sudo brew apt-get dnf pacman usermod; do
  printf '#!/bin/sh\necho "%s $*" >> "%s/calls"\n' "$tool" "$T" > "$T/bin/$tool"; chmod +x "$T/bin/$tool"
done

run() {  # run <expect_rc> <expect_text> <install args...> ; env comes from the caller
  exp_rc=$1; exp_txt=$2; shift 2
  rm -f "$T/calls"
  out=$(HOME="$T/home" PATH="$T/bin:$PATH" sh "$HERE/install.sh" "$@" 2>&1); rc=$?
  ok=1
  [ "$rc" = "$exp_rc" ] || { ok=0; echo "  exit $rc, expected $exp_rc"; }
  printf '%s' "$out" | grep -q "$exp_txt" || { ok=0; echo "  missing text: $exp_txt"; }
  if [ "$exp_rc" = 3 ]; then
    [ ! -e "$T/calls" ] || { ok=0; echo "  changed something: $(cat "$T/calls")"; }
    [ -z "$(ls -A "$T/home")" ] || { ok=0; echo "  wrote files in HOME"; }
    printf '%s' "$out" | grep -q "Nothing was changed" || { ok=0; echo "  no 'Nothing was changed' line"; }
  fi
  # A missing Raspberry Pi board file must never leak an error onto the screen.
  if printf '%s' "$out" | grep -q -i "cannot open\|no such file"; then ok=0; echo "  leaked an error line"; fi
  if [ $ok = 1 ]; then PASS=$((PASS+1)); echo "ok   $CASE"; else FAIL=$((FAIL+1)); echo "FAIL $CASE"; echo "$out" | sed 's/^/    /'; fi
}
BIG=16000000; DISK=50000000

CASE="Linux installer run on Windows (Git Bash)"
ANI_TEST_UNAME_S=MINGW64_NT-10.0 ANI_TEST_UNAME_M=x86_64 ANI_TEST_MEM_KB=$BIG ANI_TEST_DISK_KB=$DISK run 3 "looks like Windows"
CASE="Linux installer run on Cygwin"
ANI_TEST_UNAME_S=CYGWIN_NT-10.0 ANI_TEST_UNAME_M=x86_64 ANI_TEST_MEM_KB=$BIG ANI_TEST_DISK_KB=$DISK run 3 "Start_ANI.cmd"
CASE="Unknown system (FreeBSD)"
ANI_TEST_UNAME_S=FreeBSD ANI_TEST_UNAME_M=amd64 ANI_TEST_MEM_KB=$BIG ANI_TEST_DISK_KB=$DISK run 3 "looks like FreeBSD"
CASE="Raspberry Pi 2 (32-bit ARM, 1 GB)"
ANI_TEST_UNAME_S=Linux ANI_TEST_UNAME_M=armv7l ANI_TEST_MEM_KB=1000000 ANI_TEST_DISK_KB=$DISK run 3 "32-bit processor" --small
CASE="64-bit board with 2 GB"
ANI_TEST_UNAME_S=Linux ANI_TEST_UNAME_M=aarch64 ANI_TEST_MEM_KB=1900000 ANI_TEST_DISK_KB=$DISK run 3 "at least 4 GB" --small
CASE="Raspberry Pi 4 4 GB without --small: warns, switches to the small model, does not refuse"
ANI_PREFLIGHT_ONLY=1 ANI_TEST_BOARD="Raspberry Pi 4 Model B Rev 1.4" ANI_TEST_UNAME_S=Linux ANI_TEST_UNAME_M=aarch64 ANI_TEST_MEM_KB=3880000 ANI_TEST_DISK_KB=$DISK run 0 "Gemma 3 1B (small)"
CASE="Raspberry Pi 4 8 GB: slow-device warning, standard model"
ANI_PREFLIGHT_ONLY=1 ANI_TEST_BOARD="Raspberry Pi 4 Model B Rev 1.5" ANI_TEST_UNAME_S=Linux ANI_TEST_UNAME_M=aarch64 ANI_TEST_MEM_KB=7800000 ANI_TEST_DISK_KB=$DISK run 0 "Raspberry Pi 5 is recommended"
CASE="Too little disk"
ANI_TEST_UNAME_S=Linux ANI_TEST_UNAME_M=x86_64 ANI_TEST_MEM_KB=$BIG ANI_TEST_DISK_KB=1000000 run 3 "free disk space"
CASE="Raspberry Pi 4 4 GB with --small passes the checks"
ANI_PREFLIGHT_ONLY=1 ANI_TEST_BOARD= ANI_TEST_UNAME_S=Linux ANI_TEST_UNAME_M=aarch64 ANI_TEST_MEM_KB=3880000 ANI_TEST_DISK_KB=$DISK run 0 "Checks passed" --small
CASE="Mac 16 GB passes the checks"
ANI_PREFLIGHT_ONLY=1 ANI_TEST_UNAME_S=Darwin ANI_TEST_UNAME_M=arm64 ANI_TEST_MEM_KB=$BIG ANI_TEST_BOARD= ANI_TEST_DISK_KB=$DISK run 0 "Gemma 3n E2B"

CASE="This machine, real values: the checks print no error line"
ANI_PREFLIGHT_ONLY=1 ANI_TEST_MEM_KB=$BIG ANI_TEST_DISK_KB=$DISK run 0 "Checks passed"

# Layout and naming rules for the download ------------------------------------------------------------------------
check() {  # check <name> <command...> : passes when the command succeeds
  CASE=$1; shift
  if "$@" >/dev/null 2>&1; then PASS=$((PASS+1)); echo "ok   $CASE"; else FAIL=$((FAIL+1)); echo "FAIL $CASE"; fi
}
cd "$ROOT" || exit 1
same() { cmp -s "$1" "$2"; }
# install.sh, uninstall.sh and launch.sh differ on purpose: Linux starts the governor pod, Mac still runs the older
# single-container chat until it gets the pod too (task 725b7c93).
for f in ani_chat.sh ani_chat.py get_model.sh get_age.sh; do
  check "Mac copy of $f is identical to the Linux one" same ANI_Linux/support/$f ANI_Mac/support/$f
done
for f in ani_chat.sh ani_chat.py get_model.sh get_age.sh; do
  check "Windows copy of $f is identical to the Linux one" same ANI_Linux/support/$f ANI_Windows/support/$f
done
start_same() { grep -v 'GOVDIR=\|before the governor pod' ANI_Linux/Start_ANI.sh | cmp -s - ANI_Mac/Start_ANI.command; }
check "Start_ANI is the same on Linux and Mac, apart from the Linux-only governor pod check" start_same
check "Uninstall_ANI is the same file on Linux and Mac" same ANI_Linux/Uninstall_ANI.sh ANI_Mac/Uninstall_ANI.command
top_level() { [ "$(LC_ALL=C ls | tr '\n' ' ')" = "ANI_Linux ANI_Mac ANI_Windows LICENSE README.md " ]; }
check "Top level shows only the three folders, LICENSE and README" top_level
folders() {
  [ "$(LC_ALL=C ls ANI_Linux | tr '\n' ' ')" = "Start_ANI.sh Uninstall_ANI.sh support " ] &&
  [ "$(LC_ALL=C ls ANI_Mac | tr '\n' ' ')" = "Start_ANI.command Uninstall_ANI.command support " ] &&
  [ "$(LC_ALL=C ls ANI_Windows | tr '\n' ' ')" = "Start_ANI.cmd Uninstall_ANI.cmd support " ]
}
check "Each folder shows one Start file, one Uninstall file and support" folders
clean_names() { ! find . -path ./.git -prune -o -print | grep -q '[ ()]'; }
check "No spaces or parentheses in any file name" clean_names
no_internal() { ! grep -r -i -q "thal""amus" --exclude-dir=.git .; }
check "No internal project names in the download" no_internal
no_network() {
  P=ANI_Linux/support/governor/run_pod.sh
  grep -q -- "--network none" ANI_Linux/support/install.sh && ! grep "podman run --rm" $P | grep -v -q -- "--network none" &&
  grep -q -- "--host 127.0.0.1" $P && ! grep -q -- " -p [0-9]\|--publish" $P && grep -q -- "--log-disable" $P
}
check "Pod: the model listens on the pod's loopback only, no published port, helpers have no network" no_network
starts_pod() {
  grep -q 'exec sh "$GOVDIR/run_pod.sh"' "$HERE/launch.sh" && ! grep -q "ani_chat" "$HERE/launch.sh" &&
  grep -q "GOVDIR='\$GOVDIR'" "$HERE/install.sh" && grep -q 'tr -d .* < "$HERE/launch.sh"' "$HERE/install.sh" &&
  grep -q 'GOV_FILES=.*run_pod.sh' "$HERE/install.sh" && grep -q 'podman build .*GOV_IMAGE' "$HERE/install.sh" &&
  grep -q '^Exec=$BIN/ani-chat$' "$HERE/install.sh"
}
check "Desktop launcher runs ani-chat, which starts governor/run_pod.sh; install builds the governor image" starts_pod

# ANI's memory: the launcher and the key ----------------------------------------------------------------------------
# A stand-in podman that remembers whether a key exists (file key), whether memory files exist (file mem), and what
# the chat should exit with (file rcs, one code per line).
S="$T/state"; mkdir -p "$S" "$T/lbin"
cat > "$T/lbin/podman" <<'EOF'
#!/bin/sh
echo "podman $*" >> "$S/calls"
case "$1 $2" in
  "secret inspect") [ -e "$S/key" ] ;;
  "secret create") cat > /dev/null; : > "$S/key" ;;
  "secret rm") rm -f "$S/key" ;;
  "volume exists") exit 1 ;;
  "run --rm") case "$*" in *"ls /memory"*) [ -e "$S/mem" ] ;; *age-keygen*) echo KEY ;; esac ;;
  "image exists") exit 0 ;;
  "run -i"|"run -it")
    if [ -s "$S/rcs" ]; then
      rc=$(head -n 1 "$S/rcs"); sed -i.bak 1d "$S/rcs"
      exit "$rc"; fi; exit 0 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$T/lbin/podman"
launch() {  # launch <key yes|no> <memory yes|no> <chat exit codes...> ; leaves the calls in $S/calls
  rm -f "$S/calls" "$S/key" "$S/mem" "$S/rcs"
  [ "$1" = yes ] && : > "$S/key"; [ "$2" = yes ] && : > "$S/mem"; shift 2
  for rc in "$@"; do echo "$rc" >> "$S/rcs"; done
  S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf VOLUME=ani-models MEMORY=ani-memory KEYNAME=ani-memory-key \
    GOVDIR="$HERE/governor" sh "$HERE/launch.sh" </dev/null >/dev/null 2>&1
}
has() { grep -q -- "$1" "$S/calls"; }
count() { grep -c -- "$1" "$S/calls"; }
GOV="--name ani-governor"
first_run() { launch no no && has "secret create ani-memory-key" && has "volume create ani-memory" &&
  has "pod create --name ani" && has "run -d --pod ani --name ani-model -v ani-models:/models:ro .* serve -m /models/model.gguf" &&
  has "run -i --rm --pod ani $GOV .*-v ani-memory:/memory --secret ani-memory-key,target=ani-memory-key localhost/ani-governor:latest"; }
check "First run: the launcher starts the pod, ANI's key is made, the governor gets the memory volume and the key" first_run
key_lost() { launch no yes && ! has "secret create" && ! has "age-keygen" && ! has "--secret" && has "$GOV"; }
check "Memory files but no key: no new key is made, the chat still opens" key_lost
normal() { launch yes yes && ! has "secret create" && ! has "secret rm" && ! has "volume rm" &&
  has "--secret ani-memory-key,target=ani-memory-key" && [ "$(count "$GOV")" = 1 ]; }
check "Key and memory both there: nothing is made or removed, one chat" normal
no_wipe() { launch yes yes 43; [ $? = 43 ] && ! has "secret rm" && ! has "volume rm" && [ "$(count "$GOV")" = 1 ]; }
check "Exit 43 is not special any more (no wipe, task c03b3ea8): the key stays, the code is passed on" no_wipe
again() { launch yes no 42 && ! has "secret rm" && ! has "volume rm" && [ "$(count "$GOV")" = 2 ]; }
check "Start again (chat exit 42): the chat opens again, the key stays" again
passes_exit() { launch yes yes 7; [ $? = 7 ]; }
check "Any other exit code is passed on" passes_exit
zone() { launch yes yes && has "-e TZ=LOC-\{0,1\}[0-9][0-9]:[0-9][0-9] "; }
check "The local time offset is passed to the chat" zone
pod_cleanup() { launch yes yes && [ "$(count "pod rm -f ani")" -ge 2 ]; }
check "The pod is removed before it starts and again when the chat closes" pod_cleanup
no_govdir() {
  out=$(PATH="$T/lbin:$PATH" GOVDIR="$T/nowhere" sh "$HERE/launch.sh" </dev/null 2>&1); rc=$?
  [ "$rc" = 1 ] && printf '%s' "$out" | grep -q "Start_ANI" && printf '%s' "$out" | grep -q "memory is kept"
}
check "Governor files missing: one plain line, nothing is started" no_govdir

uninstall_memory() {
  rm -f "$T/calls"; mkdir -p "$T/home2"
  out=$(HOME="$T/home2" PATH="$T/bin:$PATH" sh "$HERE/uninstall.sh" 2>&1)
  printf '%s' "$out" | grep -q "memory of your chats" && grep -q "podman volume rm -f ani-memory" "$T/calls" &&
    grep -q "podman secret rm ani-memory-key" "$T/calls" && grep -q "podman pod rm -f ani" "$T/calls" &&
    grep -q "podman rmi localhost/ani-governor:latest" "$T/calls"
}
check "Uninstall removes the memory volume, the key, any leftover pod and the governor image" uninstall_memory
installer_memory() {
  grep -q 'get_age.sh' "$HERE/install.sh" && grep -q 'AGE_SHA_AMD64="[0-9a-f]\{64\}"' "$HERE/install.sh" &&
  grep -q 'get_age.sh' "$ROOT/ANI_Windows/support/install.ps1" && grep -q 'launch.ps1' "$ROOT/ANI_Windows/support/install.ps1" &&
  [ "$(grep -o '[0-9a-f]\{64\}' "$HERE/install.sh" | sort | tr -d '\n')" = "$(grep -o '[0-9a-f]\{64\}' "$ROOT/ANI_Windows/support/install.ps1" | sort | tr -d '\n')" ]
}
check "Linux/Mac and Windows installers fetch the same checked files (model and age)" installer_memory
no_passphrase() { ! grep -r -i -q "passphrase" ANI_Linux ANI_Mac ANI_Windows; }
check "Nobody is asked for a passphrase" no_passphrase
if command -v python3 >/dev/null 2>&1; then
  CASE="ANI's memory: file format, the three start-up cases, no wipe (test_memory.py)"
  if python3 "$ROOT/.github/tests/test_memory.py" > "$T/mem.out" 2>&1; then PASS=$((PASS+1)); echo "ok   $CASE ($(tail -n 1 "$T/mem.out"))"
  else FAIL=$((FAIL+1)); echo "FAIL $CASE"; sed 's/^/    /' "$T/mem.out"; fi
fi

echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
