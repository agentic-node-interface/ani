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
for f in install.sh uninstall.sh ani_chat.sh get_model.sh; do
  check "Mac copy of $f is identical to the Linux one" same ANI_Linux/support/$f ANI_Mac/support/$f
done
for f in ani_chat.sh get_model.sh; do
  check "Windows copy of $f is identical to the Linux one" same ANI_Linux/support/$f ANI_Windows/support/$f
done
check "Start_ANI is the same file on Linux and Mac" same ANI_Linux/Start_ANI.sh ANI_Mac/Start_ANI.command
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
no_banner_flags() { grep -q -- "--simple-io" ANI_Linux/support/ani_chat.sh && grep -q -- "--network none" ANI_Linux/support/install.sh; }
check "Chat hides the engine's start-up text and runs without network" no_banner_flags

echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
