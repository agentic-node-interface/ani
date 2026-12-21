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
for f in install.sh uninstall.sh launch.sh ani_chat.sh ani_chat.py get_model.sh get_age.sh; do
  check "Mac copy of $f is identical to the Linux one" same ANI_Linux/support/$f ANI_Mac/support/$f
done
for f in ani_chat.sh ani_chat.py get_model.sh get_age.sh; do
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
no_network() {
  grep -q -- "--network none" ANI_Linux/support/install.sh && ! grep "podman run" ANI_Linux/support/launch.sh | grep -v -q -- "--network none" &&
  grep -q '"--host", "127.0.0.1"' ANI_Linux/support/ani_chat.py && grep -q "DEVNULL" ANI_Linux/support/ani_chat.py
}
check "Chat hides the engine's start-up text and every container the launcher starts has no network" no_network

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
  "run -i"|"run -it")
    if [ -s "$S/rcs" ]; then
      rc=$(head -n 1 "$S/rcs"); sed -i.bak 1d "$S/rcs"
      [ "$rc" = 43 ] && rm -f "$S/mem"   # the real chat erases the memory files before it exits with 43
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
    sh "$HERE/launch.sh" </dev/null >/dev/null 2>&1
}
has() { grep -q -- "$1" "$S/calls"; }
count() { grep -c -- "$1" "$S/calls"; }
first_run() { launch no no && has "secret create ani-memory-key" && has "volume create ani-memory" &&
  has "run -i --rm --network none .*-v ani-models:/models:ro -v ani-memory:/memory --secret ani-memory-key,target=ani-memory-key .*ani_chat.sh model.gguf"; }
check "First run: ANI's key is made, and the chat gets the memory volume and the key" first_run
key_lost() { launch no yes && ! has "secret create" && ! has "age-keygen" && ! has "--secret" && has "ani_chat.sh"; }
check "Memory files but no key: no new key is made, the chat still opens" key_lost
normal() { launch yes yes && ! has "secret create" && ! has "secret rm" && has "--secret ani-memory-key,target=ani-memory-key" && [ "$(count ani_chat.sh)" = 1 ]; }
check "Key and memory both there: nothing is made or removed, one chat" normal
forgot() { launch yes yes 43 && has "secret rm ani-memory-key" && has "secret create ani-memory-key" && [ "$(count ani_chat.sh)" = 2 ]; }
check "Forget everything (chat exit 43): the old key is removed, a new one made, the chat opens again" forgot
again() { launch yes no 42 && ! has "secret rm" && [ "$(count ani_chat.sh)" = 2 ]; }
check "Start again (chat exit 42): the chat opens again, the key stays" again
passes_exit() { launch yes yes 7; [ $? = 7 ]; }
check "Any other exit code is passed on" passes_exit
zone() { launch yes yes && has "-e TZ=LOC-\{0,1\}[0-9][0-9]:[0-9][0-9] "; }
check "The local time offset is passed to the chat" zone

uninstall_memory() {
  rm -f "$T/calls"; mkdir -p "$T/home2"
  out=$(HOME="$T/home2" PATH="$T/bin:$PATH" sh "$HERE/uninstall.sh" 2>&1)
  printf '%s' "$out" | grep -q "memory of your chats" && grep -q "podman volume rm -f ani-memory" "$T/calls" &&
    grep -q "podman secret rm ani-memory-key" "$T/calls"
}
check "Uninstall says it removes ANI's memory, then removes the memory volume and the key" uninstall_memory
# Uninstall removes only what the installer recorded in its "created" file (Mac: Podman VM; --purge: Podman).
mac_uninstall() {  # mac_uninstall <created lines or ""> <uninstall args...> ; output in $out, calls in $T/calls
  made=$1; shift
  rm -rf "$T/calls" "$T/home3"; mkdir -p "$T/home3/Library/Logs/ANI"
  [ -n "$made" ] && printf '%s\n' $made > "$T/home3/Library/Logs/ANI/created"
  out=$(ANI_TEST_UNAME_S=Darwin HOME="$T/home3" PATH="$T/bin:$PATH" sh "$HERE/uninstall.sh" "$@" 2>&1)
  return 0   # the fake podman says every part is still there, so the exit code is 1 here
}
vm_made() { mac_uninstall vm && grep -q "podman machine rm -f" "$T/calls" && ! grep -q "brew" "$T/calls" &&
  [ ! -e "$T/home3/Library/Logs/ANI/created" ]; }
check "Mac uninstall removes the Podman VM the installer created, and keeps Podman" vm_made
vm_before() { mac_uninstall "" && ! grep -q "podman machine rm" "$T/calls" && grep -q "podman machine stop" "$T/calls"; }
check "Mac uninstall leaves a Podman VM that was there before ANI (stopped again, not removed)" vm_before
purge_keeps() { mac_uninstall "" --purge && ! grep -q "brew uninstall" "$T/calls" &&
  ! grep -q "podman machine rm" "$T/calls" && printf '%s' "$out" | grep -q "so it stays"; }
check "Mac --purge keeps a Podman that was there before ANI" purge_keeps
purge_made() { mac_uninstall "podman vm" --purge && grep -q "brew uninstall podman" "$T/calls" &&
  grep -q "podman machine rm -f" "$T/calls"; }
check "Mac --purge removes Podman and its VM when the installer installed them" purge_made
records() { grep -q '^  record podman$' "$HERE/install.sh" && grep -q '^    record vm$' "$HERE/install.sh" &&
  grep -q 'mkdir -p "$DEST/Desktop"' "$HERE/install.sh"; }
check "Installer records Podman and the VM when it creates them, and makes the Mac Desktop folder" records
installer_memory() {
  grep -q 'get_age.sh' "$HERE/install.sh" && grep -q 'AGE_SHA_AMD64="[0-9a-f]\{64\}"' "$HERE/install.sh" &&
  grep -q 'get_age.sh' "$ROOT/ANI_Windows/support/install.ps1" && grep -q 'launch.ps1' "$ROOT/ANI_Windows/support/install.ps1" &&
  [ "$(grep -o '[0-9a-f]\{64\}' "$HERE/install.sh" | sort | tr -d '\n')" = "$(grep -o '[0-9a-f]\{64\}' "$ROOT/ANI_Windows/support/install.ps1" | sort | tr -d '\n')" ]
}
check "Linux/Mac and Windows installers fetch the same checked files (model and age)" installer_memory
no_passphrase() { ! grep -r -i -q "passphrase" ANI_Linux ANI_Mac ANI_Windows; }
check "Nobody is asked for a passphrase" no_passphrase
if command -v python3 >/dev/null 2>&1; then
  CASE="ANI's memory: file format, the three start-up cases, forget everything (test_memory.py)"
  if python3 "$ROOT/.github/tests/test_memory.py" > "$T/mem.out" 2>&1; then PASS=$((PASS+1)); echo "ok   $CASE ($(tail -n 1 "$T/mem.out"))"
  else FAIL=$((FAIL+1)); echo "FAIL $CASE"; sed 's/^/    /' "$T/mem.out"; fi
fi

echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
