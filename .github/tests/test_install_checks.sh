#!/bin/sh
# Automated checks: the installer must stop with a friendly message, and change nothing, on the wrong system or
# too-small hardware. Runs anywhere with a POSIX shell; no Podman, network or sudo needed.
#   sh .github/tests/test_install_checks.sh
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
HERE="$ROOT/ANI_Linux/support"
PASS=0; FAIL=0
# The 18+ question (2026-12-24) is answered yes for every case; the cases for the question itself set their own.
export ANI_CONFIRM_ADULT=yes
# The question is off by default (Phil 2026-12-26 23:58); these cases switch it on, the off cases below set their own.
export ANI_ASK_ADULT=1
T=$(cd "$(mktemp -d)" && pwd -P); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/home"
# Fake tools: any call means the installer went past its checks.
for tool in podman sudo brew apt-get dnf pacman usermod secret-tool; do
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
# "VAR=x run ..." with run a shell function: dash drops VAR afterwards, but bash as sh (macOS /bin/sh) keeps it, so
# ANI_PREFLIGHT_ONLY=1 would stop every later install right after its checks. Clear them all here.
unset ANI_PREFLIGHT_ONLY ANI_TEST_BOARD ANI_TEST_UNAME_S ANI_TEST_UNAME_M ANI_TEST_MEM_KB ANI_TEST_DISK_KB

# Layout and naming rules for the download ------------------------------------------------------------------------
check() {  # check <name> <command...> : passes when the command succeeds
  CASE=$1; shift
  if "$@" >/dev/null 2>&1; then PASS=$((PASS+1)); echo "ok   $CASE"; else FAIL=$((FAIL+1)); echo "FAIL $CASE"
    # On CI, show what the launcher printed, so a failure there can be read without a rerun.
    [ -n "${CI:-}" ] && [ -n "${S:-}" ] && [ -f "$S/out" ] && sed 's/^/    out| /' "$S/out" | tail -n 8; fi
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
  grep -q 'NET=""; \[ "${ANI_NETWORK:-}" = none \]' $P && ! grep "podman run --rm" $P | grep -v -q -- "--network none" &&
  grep -q -- '--name "$POD-model" --network "$MODEL_NET"' $P && grep -q '^MODEL_NET=none$' $P &&
  grep -q -- "--host /sock/model.sock" $P && grep -q -- "--log-disable" $P &&
  [ "$(ANI_PRINT_BOX=1 sh $P)" = "net=none ro=1 caps=0 nnp=1 user=65534" ]
}
check "Pod: on the network on purpose; the model is outside it, no network, boxed, on a Unix socket only" no_network
unres_quoted() {  # phone questions still get their folder when the memory volume's path has a space in it
  P=ANI_Linux/support/governor/run_pod.sh
  grep -q '${UNRES:+-v "$UNRES:/memory/unresolved:z"}' $P && ! grep -q 'UNRES="-v ' $P &&
  [ "$(UNRES="/v o l/unresolved"; set -- ${UNRES:+-v "$UNRES:/memory/unresolved:z"}; echo "$#|$2")" = "2|/v o l/unresolved:/memory/unresolved:z" ] &&
  [ "$(UNRES=""; set -- ${UNRES:+-v "$UNRES:/memory/unresolved:z"}; echo "$#")" = 0 ]
}
check "Pod: the API's waiting-questions folder is passed as one quoted mount, so a path with a space works" unres_quoted
starts_pod() {
  grep -q 'exec sh "$GOVDIR/run_pod.sh"' "$HERE/launch.sh" && ! grep -q "ani_chat" "$HERE/launch.sh" &&
  grep -q "GOVDIR='\$GOVDIR'" "$HERE/install.sh" && grep -q 'tr -d .* < "$HERE/launch.sh"' "$HERE/install.sh" &&
  grep -q 'GOV_FILES=$(sh "$HERE/governor/upgrade.sh" files' "$HERE/install.sh" && sh "$HERE/governor/upgrade.sh" files | grep -qx run_pod.sh &&
  grep -q 'podman build .*GOV_IMAGE' "$HERE/install.sh" &&
  grep -q '^Exec=$BIN/ani-chat-window$' "$HERE/install.sh" && grep -q '^  echo "CHAT=.$BIN/ani-chat.*"$' "$HERE/install.sh" &&
  grep -q '"$CHAT"' "$HERE/chat_window.sh"
}
check "Desktop launcher runs ani-chat, which starts governor/run_pod.sh; install builds the governor image" starts_pod

# ANI's memory: the launcher and the key ----------------------------------------------------------------------------
# A stand-in podman that remembers whether a key exists (file key), whether memory files exist (file mem), and what
# the chat should exit with (file rcs, one code per line).
S="$T/state"; mkdir -p "$S" "$T/lbin"
# run_pod.sh keeps the key handover on tmpfs: $XDG_RUNTIME_DIR, else /dev/shm. Linux always has /dev/shm; a Mac
# running these checks does not, so give it a private stand-in (Linux CI still tests the real default).
[ -d /dev/shm ] || [ -n "${XDG_RUNTIME_DIR:-}" ] || { mkdir -m 700 "$T/run"; export XDG_RUNTIME_DIR="$T/run"; }
export ANI_PERMISSIONS_FILE="$S/perms"   # the person's permissions (ani-permissions); never the real one here
cat > "$T/lbin/podman" <<'EOF'
#!/bin/sh
echo "podman $*" >> "$S/calls"
case "$1 $2" in
  "secret inspect") [ -e "$S/key" ] || exit 1; case "$*" in *--showsecret*) cat "$S/key" ;; esac ;;
  "secret create") cat > "$S/key" ;;
  "secret rm") rm -f "$S/key" ;;
  "volume exists") exit 1 ;;
  "pod inspect") [ -e "$S/serverpod" ] && echo 1; exit 0 ;;   # the pod's ani.server label
  "wait ani-api") echo "${WAITRC:-0}" ;;
  "run --rm") case "$*" in
    *" verify-blob "*) [ ! -e "$S/badfile" ] || exit 1 ;;   # cosign's refusal: latest.txt not signed by ANI's release job
    *" verify "*) [ ! -e "$S/unsigned" ] || exit 1 ;;       # cosign's refusal: the image digest is not
    *"--entrypoint cat"*) for a; do last=$a; done; cat "$S/img$last" ;; *"ls /memory"*) [ -e "$S/mem" ] ;; *age-keygen*) echo KEY ;; esac ;;
  "image exists") exit 0 ;;
  "unshare rm") shift; exec "$@" ;;   # the model's socket folder is removed between starts (chown/chmod: no-ops here)
  "run -i"|"run -it")
    [ -e "$S/changeperm" ] && rm -f "$S/changeperm" && echo "internet=on" >> "$ANI_PERMISSIONS_FILE"
    for a in "$@"; do case "$a" in *:/run/secrets/ani-memory-key:ro,z)
      p=${a%%:*}; echo "$p" > "$S/seenpath"; cat "$p" > "$S/seen"; ls -ld "$(dirname "$p")" | cut -c1-10 > "$S/seenmode" ;; esac; done
    if [ -s "$S/rcs" ]; then
      rc=$(head -n 1 "$S/rcs"); sed -i.bak 1d "$S/rcs"
      exit "$rc"; fi; exit 0 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$T/lbin/podman"
# A stand-in keyring: works only when the file krok exists (so by default there is no keyring, and the real one is
# never touched); the stored key is the file kr; krbroken makes "store" lose what it is given.
cat > "$T/lbin/secret-tool" <<'EOF'
#!/bin/sh
echo "secret-tool $*" >> "$S/calls"
[ -e "$S/krok" ] || { echo "no Secret Service" >&2; exit 1; }
case "$1" in
  lookup) [ -s "$S/kr" ] && cat "$S/kr" ;;
  store) if [ -e "$S/krbroken" ]; then cat > /dev/null; else cat > "$S/kr"; fi ;;
  clear) rm -f "$S/kr" ;;
esac
EOF
chmod +x "$T/lbin/secret-tool"
launch() {  # launch <key yes|no> <memory yes|no> <chat exit codes...> ; leaves the calls in $S/calls
  rm -f "$S/calls" "$S/key" "$S/mem" "$S/rcs" "$S/seen" "$S/seenpath" "$S/out"
  [ "$1" = yes ] && : > "$S/key"; [ "$2" = yes ] && : > "$S/mem"; shift 2
  for rc in "$@"; do echo "$rc" >> "$S/rcs"; done
  S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf VOLUME=ani-models MEMORY=ani-memory KEYNAME=ani-memory-key \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/test GOVDIR="$HERE/governor" sh "$HERE/launch.sh" </dev/null >"$S/out" 2>&1
}
has() { grep -q -- "$1" "$S/calls"; }
count() { grep -c -- "$1" "$S/calls"; }
GOV="--name ani-governor"
# The key: a private tmpfs at /run/secrets first (the boxed, read-only governor needs a mountpoint, ce7e7d1), then the secret.
KEYARGS="--tmpfs /run/secrets:size=64k,mode=0700 --secret ani-memory-key,target=ani-memory-key"
first_run() { launch no no && has "secret create ani-memory-key" && has "volume create ani-memory" &&
  has "pod create --name ani" && has "run -d --name ani-model --network none .*-v ani-models:/models:ro .* serve -m .*/models/.* model.gguf" &&
  has "run -i --rm --pod ani $GOV .*-v ani-memory:/memory $KEYARGS localhost/ani-governor:latest"; }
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
place() { launch yes yes && has "-e ANI_ZONE=[A-Za-z0-9_/+-]* "; }
check "The time zone's name is passed to the chat (help lines for the right country)" place
pod_cleanup() { launch yes yes && [ "$(count "pod rm -f ani")" -ge 2 ]; }
check "The pod is removed before it starts and again when the chat closes" pod_cleanup
no_govdir() {
  out=$(PATH="$T/lbin:$PATH" GOVDIR="$T/nowhere" sh "$HERE/launch.sh" </dev/null 2>&1); rc=$?
  [ "$rc" = 1 ] && printf '%s' "$out" | grep -q "Start_ANI" && printf '%s' "$out" | grep -q "memory is kept"
}
check "Governor files missing: one plain line, nothing is started" no_govdir

# Permissions (task 0150a93e): set by the person with ani-permissions (governor/permissions.sh), read by run_pod.sh.
# Always with the stand-in podman: with the real one, these lines stopped an ANI Chat that was open on this computer and
# removed its owner's standing internet permission (2026-12-27).
perm() { env S="$S" PATH="$T/lbin:$PATH" sh "$HERE/governor/permissions.sh" "$@"; }   # a function, not a string: a space in PATH or a folder name must not split it (gonk ea2a3a48)
perm_mounts() { rm -f "$S/perms"; mkdir -p "$T/docs" "$T/My Notes"
  perm allow files "$T/docs" && perm allow files "$T/My Notes" && perm revoke internet && launch yes yes &&
  has "-e ANI_PERMISSIONS=internet=off files=on " && has "-v $T/docs:/files/docs:ro" &&
  has "-v $T/My Notes:/files/My_Notes:ro" && has "label=disable"; }
check "Permissions file: internet off goes to the governor, each allowed folder is mounted read-only at /files" perm_mounts
perm_none() { rm -f "$S/perms"; launch yes yes && has "-e ANI_PERMISSIONS=internet=off files=off " && ! has "/files/"; }
check "No permissions set: internet off, files off, no folder mounted (off by default, DECISIONS 12-18 16:03)" perm_none
perm_env() { rm -f "$S/perms"; perm allow files "$T/docs" >/dev/null && ANI_PERMISSIONS="internet=off" launch yes yes &&
  has "-e ANI_PERMISSIONS=internet=off " && ! has "/files/"; }
check "ANI_PERMISSIONS (test switch) overrides the permissions file" perm_env
perm_restart() { rm -f "$S/perms"; : > "$S/changeperm"; launch yes yes 143 && [ "$(count "$GOV")" = 2 ] &&
  grep -q "new permissions" "$S/out" && has "-e ANI_PERMISSIONS=internet=on"; }
check "Chat stopped by ani-permissions after a change: ANI starts again with the new permissions" perm_restart
perm_norestart() { rm -f "$S/perms" "$S/changeperm"; launch yes yes 143; [ $? = 143 ] && [ "$(count "$GOV")" = 1 ]; }
check "Chat stopped with no permission change: no restart, the code is passed on" perm_norestart
perm_installed() { sh "$HERE/governor/upgrade.sh" files | grep -qx permissions.sh && grep -q 'BIN/ani-permissions' "$HERE/install.sh" &&
  grep -q 'local/bin/ani-permissions' "$HERE/uninstall.sh" && grep -q 'ani/permissions"' "$HERE/uninstall.sh" &&
  grep -q 'upgrade.sh permissions.sh' "$HERE/uninstall.sh" && sh "$HERE/governor/upgrade.sh" publish | grep -q '^file governor/permissions.sh '; }
check "Install puts ani-permissions in place; upgrade carries it; uninstall removes it and its settings" perm_installed
users_installed() { sh "$HERE/governor/upgrade.sh" files | grep -qx users.sh && sh "$HERE/governor/upgrade.sh" files | grep -qx users_tool.py &&
  grep -q 'BIN/ani-users' "$HERE/install.sh" && grep -q 'local/bin/ani-users' "$HERE/uninstall.sh"; }
check "Install puts ani-users in place (users.sh + users_tool.py in the image); uninstall removes it" users_installed
pair_installed() { sh "$HERE/governor/upgrade.sh" files | grep -qx pair.sh && sh "$HERE/governor/upgrade.sh" files | grep -qx pair_tool.py &&
  grep -q 'BIN/ani-pair' "$HERE/install.sh" && grep -q 'local/bin/ani-pair' "$HERE/uninstall.sh" && grep -q 'B/ani-pair' "$HERE/launch.sh"; }
check "Install puts ani-pair in place (pair.sh + pair_tool.py in the image); an upgrade adds it; uninstall removes it" pair_installed
# ONE file list (dio, 12-18: publish listed 10 files while the Containerfile COPYs 14 + tools/, so every in-place
# upgrade's build failed). The list comes from the Containerfile; every COPY entry, every file run_pod.sh uses from its
# own folder, and nothing else missing, is in it, in publish, and in what install.sh and the uninstaller use.
one_list() {
  L="$T/files.list"; sh "$HERE/governor/upgrade.sh" files > "$L" || return 1
  for f in $(sed -n 's/^COPY  *\(.*\)  *[^ ]*$/\1/p' "$HERE/governor/Containerfile"); do
    case "$f" in */) for g in "$HERE/governor/$f"*; do grep -qx "$f${g##*/}" "$L" || return 1; done ;;
      *) grep -qx "$f" "$L" || return 1 ;; esac; done
  for f in $(grep -o '"\$HERE/[A-Za-z_][A-Za-z0-9_./]*"' "$HERE/governor/run_pod.sh" | sed 's/"\$HERE\///; s/"$//' | sort -u); do
    grep -qx "$f" "$L" || return 1; done
  while read -r f; do [ -f "$HERE/governor/$f" ] || return 1; done < "$L"
  [ "$(sh "$HERE/governor/upgrade.sh" publish | sed -n 's/^file governor\/\([^ ]*\) .*/\1/p')" = "$(cat "$L")" ] &&
  grep -q 'files.txt' "$HERE/install.sh" && grep -q "files.txt" "$HERE/uninstall.sh"
}
check "One file list: every Containerfile COPY entry and run_pod.sh file is installed, published and uninstalled" one_list
# SIGNING-V1 item 6 (Phil 12-24 13:31): the version-file URL is fixed; no environment setting can point an install
# at another source.
fixed_url() { ! grep -q 'ANI_UPDATE_URL' "$HERE/governor/upgrade.sh" &&
  grep -q '^URL=https://raw.githubusercontent.com/agentic-node-interface/ani/main/ANI_Linux/support/latest.txt ' "$HERE/governor/upgrade.sh"; }
check "The upgrade's version-file URL is fixed: upgrade.sh reads no ANI_UPDATE_URL override" fixed_url

# In-place upgrade (task b0da54ee): the launcher looks for a newer ANI, offers it with one yes, and on yes builds the
# new governor and starts the new pod on the same memory volume and key. A stand-in curl serves file:// URLs.
cat > "$T/lbin/curl" <<'EOF'
#!/bin/sh
echo "curl $*" >> "$S/calls"
[ -e "$S/offline" ] && exit 7
out=""; url=""
while [ $# -gt 0 ]; do case "$1" in -o) out=$2; shift ;; -*) ;; *) url=$1 ;; esac; shift; done
# upgrade.sh fetches the one fixed version-file URL (and its .sigstore.json beside it); here they are served from the
# test's published copy.
case "$url" in https://raw.githubusercontent.com/agentic-node-interface/ani/main/ANI_Linux/support/latest.txt*|\
    https://raw.githubusercontent.com/agentic-node-interface/ani/main/ANI_Linux/support/fresh.txt*)
  url="file://$PUB/${url##*/}" ;; esac
f=${url#file://}; [ -f "$f" ] || exit 22
if [ -n "$out" ]; then cp "$f" "$out"; else cat "$f"; fi
EOF
chmod +x "$T/lbin/curl"
PUB="$T/pub"; INST="$T/inst"; ENGINE=$(sed -n 's/^ *"model": *"\([^"]*@sha256:[0-9a-f]\{64\}\)".*/\1/p' "$HERE/governor/manifest.json" | head -n 1)
publish() {  # publish <version> : a newer ANI, served from $PUB
  rm -rf "$PUB"; mkdir -p "$PUB/governor"
  for f in $(sh "$HERE/governor/upgrade.sh" files); do mkdir -p "$PUB/governor/$(dirname "$f")"; cp "$HERE/governor/$f" "$PUB/governor/$f"; done
  cp "$HERE/launch.sh" "$HERE/install.sh" "$PUB/"
  sed -i.bak "s/\"version\": *\"[0-9.]*\"/\"version\": \"$1\"/" "$PUB/governor/manifest.json"; rm -f "$PUB/governor/manifest.json.bak"
  sh "$PUB/governor/upgrade.sh" publish | sed "s|^base=.*|base=file://$PUB/|" > "$PUB/latest.txt"
}
installed() {  # a fresh install of this download, launcher written the way install.sh writes it
  rm -rf "$INST"; mkdir -p "$INST/gov"
  for f in $(sh "$HERE/governor/upgrade.sh" files); do mkdir -p "$INST/gov/$(dirname "$f")"; cp "$HERE/governor/$f" "$INST/gov/$f"; done
  { echo '#!/bin/sh'
    echo "IMAGE='$ENGINE'; FILE='model.gguf'; VOLUME='ani-models'; MEMORY='ani-memory'; KEYNAME='ani-memory-key'"
    echo "GOV_IMAGE='localhost/ani-governor:latest'; GOVDIR='$INST/gov'"
    cat "$HERE/launch.sh"; } > "$INST/ani-chat"; chmod +x "$INST/ani-chat"
}
upgrade() {  # upgrade <answer|-> [tty] : runs the installed launcher; key and memory exist; output in $S/out
  rm -f "$S/calls" "$S/rcs"; : > "$S/key"; : > "$S/mem"
  if [ "$1" = - ]; then in=/dev/null; else printf '%s\n' "$1" > "$S/in"; in="$S/in"; fi
  # ANI_EVENT_CHECK=0: no background watcher, which outlived the run and printed into the next case's output on CI.
  S="$S" PUB="$PUB" PATH="$T/lbin:$PATH" ANI_TEST_TTY=${2-1} ANI_EVENT_CHECK=0 ANI_ASK_UPGRADE="${ASKUP-terminal}" \
    sh "$INST/ani-chat" < "$in" > "$S/out" 2>&1
}
ver() { sed -n 's/.*"version": *"\([0-9.]*\)".*/\1/p' "$INST/gov/manifest.json"; }
CURV=$(sed -n 's/.*"version": *"\([0-9.]*\)".*/\1/p' "$HERE/governor/manifest.json")
memory_kept() { ! has "secret rm" && ! has "secret create" && ! has "volume rm" && ! has "age-keygen" &&
  has "-v ani-memory:/memory $KEYARGS"; }
up_yes() {
  publish 9.9.9; installed; upgrade yes || return 1
  grep -q "newer version of ANI" "$S/out" && grep -q "upgraded to 9.9.9" "$S/out" && [ "$(ver)" = 9.9.9 ] &&
  has "build -q -t localhost/ani-governor:9.9.9" && has "tag localhost/ani-governor:9.9.9 localhost/ani-governor:latest" &&
  has "pod rm -f ani" && [ "$(count "$GOV")" = 1 ] && memory_kept && ! has "get_model" && ! has "pull" &&
  grep -q "^IMAGE='$ENGINE'; FILE='model.gguf'; VOLUME='ani-models'; MEMORY='ani-memory'; KEYNAME='ani-memory-key'$" "$INST/ani-chat" &&
  grep -q "GOVDIR='$INST/gov'" "$INST/ani-chat" && grep -qx upgrade.sh "$INST/gov/files.txt" &&
  grep -qx tools/web_search.toml "$INST/gov/files.txt" && cmp -s "$INST/gov/tools/web_search.toml" "$HERE/governor/tools/web_search.toml" &&
  cmp -s "$INST/gov/searxng/settings.yml" "$HERE/governor/searxng/settings.yml" && cmp -s "$INST/gov/situation.py" "$HERE/governor/situation.py"
}
check "Upgrade offered, yes: new governor built, new pod on the same memory and key, model not fetched again" up_yes
up_no() { publish 9.9.9; installed; upgrade "" && grep -q "newer version of ANI" "$S/out" && [ "$(ver)" = "$CURV" ] &&
  ! has "build" && ! has "tag " && [ "$(count "$GOV")" = 1 ] && memory_kept; }
check "Upgrade offered, declined: nothing changes, the current version starts" up_no
up_offline() { publish 9.9.9; installed; : > "$S/offline"; upgrade yes; rc=$?; rm -f "$S/offline"
  [ $rc = 0 ] && [ ! -s "$S/out" ] && has "curl" && ! has "build" && [ "$(ver)" = "$CURV" ] && [ "$(count "$GOV")" = 1 ] && memory_kept; }
check "Offline: no message at all, the current version starts" up_offline
up_same() { publish "$CURV"; installed; upgrade yes && [ ! -s "$S/out" ] && ! has "build" && [ "$(count "$GOV")" = 1 ]; }
check "Same version published: nothing is offered" up_same
up_notty() { publish 9.9.9; installed; upgrade yes "" && ! grep -q "newer version" "$S/out" && ! has "build" && [ "$(ver)" = "$CURV" ]; }
check "Nobody at the keyboard: nothing is offered, the chat starts" up_notty
up_chat() { publish 9.9.9; installed; ASKUP=chat upgrade yes && [ ! -s "$S/out" ] && has "curl" && ! has "build" && ! has "tag " &&
  [ "$(ver)" = "$CURV" ] && [ "$(count "$GOV")" = 1 ] && memory_kept; }
check "At the start nothing is asked in the terminal: the current version starts, the chat makes the offer" up_chat
up_bad() { publish 9.9.9; echo "# changed" >> "$PUB/governor/gate.py"; installed; upgrade yes &&
  grep -q "did not work, nothing was changed" "$S/out" && ! has "build" && [ "$(ver)" = "$CURV" ] &&
  cmp -s "$INST/gov/gate.py" "$HERE/governor/gate.py" && [ "$(count "$GOV")" = 1 ] && memory_kept; }
check "A download that fails its checksum: nothing changes, the current version starts" up_bad
up_model() { publish 9.9.9; echo "model model.gguf new-model.gguf https://example.invalid/new-model.gguf $(printf %064d 0) 123" >> "$PUB/latest.txt"
  installed; upgrade yes && has "get_model.sh" && has "FILE=new-model.gguf" && grep -q "FILE='new-model.gguf'" "$INST/ani-chat" &&
  has "run -d --name ani-model .* serve -m .*/models/.* new-model.gguf -c 4096$" && memory_kept; }   # boxed model: file passed as \$1 (6a19751), then its settings
check "A version with a new model: only then is the model fetched, and the launcher uses it" up_model
Z64=$(printf %064d 0); P1=ani-Q4_K_M-00001-of-00002.gguf; P2=ani-Q4_K_M-00002-of-00002.gguf
R=https://github.com/agentic-node-interface/ani/releases/download/v9.9.9
up_model2() { publish 9.9.9
  echo "model model.gguf old-style.gguf https://example.invalid/old-style.gguf $Z64 1" >> "$PUB/latest.txt"
  echo "model2 model.gguf $P1 $R/$P1 $Z64 123 $P2 $R/$P2 $Z64 456" >> "$PUB/latest.txt"
  installed; upgrade yes && has "FILE=$P1 -e URL=$R/$P1 -e SHA=$Z64 -e SIZE=123 -e MORE=$P2 $R/$P2 $Z64 456" &&
  ! has "old-style.gguf" && grep -q "FILE='$P1'" "$INST/ani-chat" &&
  has "run -d --name ani-model .* serve -m .*/models/.* $P1 -c 4096$" && memory_kept; }
check "A split model (model2 line, parts under GitHub's 2 GiB limit): every part fetched, the launcher uses part 1" up_model2
up_model2_bad() { for extra in "$P2 $R/$P2 $Z64" "../$P2 $R/$P2 $Z64 456" "$P2 $R/$P2 nothex! 456"; do publish 9.9.9
    echo "model2 model.gguf $P1 $R/$P1 $Z64 123 $extra" >> "$PUB/latest.txt"
    installed; upgrade yes; ! has "get_model.sh" && grep -q "FILE='model.gguf'" "$INST/ani-chat" && [ "$(ver)" = "$CURV" ] || return 1; done; }
check "A malformed model2 line (missing word, a path, a bad checksum): nothing changes, the current version starts" up_model2_bad
gm_parts() { for d in ANI_Mac ANI_Windows; do cmp -s "$HERE/get_model.sh" "$ROOT/$d/support/get_model.sh" || return 1; done
  grep -q -- '-e MORE="$MORE"' "$HERE/install.sh" && grep -q -- '-e MORE="$MORE"' "$ROOT/ANI_Mac/support/install.sh" &&
  grep -q -- '-e "MORE=$More"' "$ROOT/ANI_Windows/support/install.ps1"; }
check "Split models: one get_model.sh for Linux, Mac and Windows, and every installer passes MORE to it" gm_parts
# A model reused from an earlier install is checked like a download (gonk 2026-12-30): a damaged earlier copy is
# downloaded again, never kept. get_model.sh runs here with /models and /old pointed at folders, and a stand-in wget.
gm_old() {  # gm_old <old contents or ""> ; prints nothing, leaves $GM/m/model.gguf and $GM/calls
  GM="$T/gm"; rm -rf "$GM"; mkdir -p "$GM/m" "$GM/o" "$GM/bin"
  sed -e "s|/models|$GM/m|g" -e "s|/old/|$GM/o/|g" "$HERE/get_model.sh" > "$GM/get_model.sh"
  printf 'good model\n' > "$GM/good"; [ -n "$1" ] && printf '%s\n' "$1" > "$GM/o/model.gguf"
  printf '#!/bin/sh\necho "wget $*" >> "%s/calls"\nwhile [ $# -gt 1 ]; do [ "$1" = -O ] && cp "%s/good" "$2"; shift; done\n' "$GM" "$GM" > "$GM/bin/wget"
  command -v sha256sum >/dev/null 2>&1 || printf '#!/bin/sh\nexec shasum -a 256 "$@"\n' > "$GM/bin/sha256sum"
  chmod +x "$GM/bin/"*
  FILE=model.gguf URL=https://example.invalid/m SHA="$(if command -v sha256sum >/dev/null 2>&1; then sha256sum < "$GM/good"; else shasum -a 256 < "$GM/good"; fi | cut -d" " -f1)" SIZE=11 MORE="" PATH="$GM/bin:$PATH" \
    sh "$GM/get_model.sh" > "$GM/out" 2>&1; }
gm_old_good() { gm_old "good model" && cmp -s "$GM/good" "$GM/m/model.gguf" && [ ! -e "$GM/calls" ] && [ ! -e "$GM/m/model.gguf.part" ]; }
gm_old_bad() { gm_old "cut sho" && cmp -s "$GM/good" "$GM/m/model.gguf" && grep -q "^wget " "$GM/calls" && grep -q "did not check out" "$GM/out"; }
check "Model from an earlier install, intact: reused, nothing downloaded" gm_old_good
check "Model from an earlier install, damaged: not kept, a fresh copy is downloaded and checked" gm_old_bad
up_engine() { publish 9.9.9; sed -i.bak 's|^image=.*|image=ghcr.io/ggml-org/llama.cpp:light-b99999|' "$PUB/latest.txt"; installed; upgrade yes &&
  has "pull -q ghcr.io/ggml-org/llama.cpp:light-b99999" && grep -q "IMAGE='ghcr.io/ggml-org/llama.cpp:light-b99999'" "$INST/ani-chat"; }
check "A version with a new chat engine: the engine image is pulled and used" up_engine
# Signed releases (task 316a27b4, SIGNING-V1.md): pulled by digest, files checked against release.txt in the image.
GREF="ghcr.io/agentic-node-interface/ani-governor@sha256:$(printf %064d 7)"
FXS="$HERE/governor/tests/fixtures"   # stand-in bundles: a "certificate" holding only ANI's repository + owner ids
spublish() {  # spublish <version> [image version] : a signed release; the stand-in image holds its release.txt + manifest
  publish "$1"; echo "governor=$GREF" >> "$PUB/latest.txt"; cp "$FXS/stand-in-ani-ids.sigstore.json" "$PUB/latest.txt.sigstore.json"
  rm -rf "$S/img"; mkdir -p "$S/img/governor"; sh "$PUB/governor/upgrade.sh" release > "$S/img/governor/release.txt"
  sed "s/\"version\": *\"[0-9.]*\"/\"version\": \"${2:-$1}\"/" "$PUB/governor/manifest.json" > "$S/img/governor/manifest.json"
  rm -f "$S/unsigned" "$S/badfile"
}
COSIGN=$(sed -n 's/^ *"cosign": *"\([^"]*@sha256:[0-9a-f]\{64\}\)".*/\1/p' "$HERE/governor/manifest.json" | head -n 1)
IDFLAGS="--certificate-identity-regexp $(sh "$HERE/governor/ani_verify.sh" identity) --certificate-oidc-issuer https://token.actions.githubusercontent.com --certificate-github-workflow-repository=agentic-node-interface/ani --certificate-github-workflow-trigger=push"
# The pinned cosign checked latest.txt, then the digest, with ANI's release job as the only signer, before the pull.
verified_first() {
  b=$(grep -n -F -- " $COSIGN verify-blob --bundle /in/bundle $IDFLAGS /in/blob" "$S/calls" | head -n 1 | cut -d: -f1)
  i=$(grep -n -F -- " $COSIGN verify $IDFLAGS $GREF" "$S/calls" | head -n 1 | cut -d: -f1)
  p=$(grep -n -F -- "pull -q $GREF" "$S/calls" | head -n 1 | cut -d: -f1)
  [ -n "$COSIGN" ] && [ -n "$b" ] && [ -n "$i" ] && [ -n "$p" ] && [ "$b" -lt "$i" ] && [ "$i" -lt "$p" ]
}
s_yes() { spublish 9.9.9; installed; upgrade yes || return 1
  grep -q "upgraded to 9.9.9" "$S/out" && [ "$(ver)" = 9.9.9 ] && has "pull -q $GREF" && ! has "build" && verified_first &&
  has "tag $GREF localhost/ani-governor:9.9.9" && has "tag localhost/ani-governor:9.9.9 localhost/ani-governor:latest" &&
  has "run --rm --network none --entrypoint cat $GREF /governor/release.txt" && grep -qx release.txt "$INST/gov/files.txt" &&
  cmp -s "$INST/gov/release.txt" "$S/img/governor/release.txt" && cmp -s "$INST/gov/run_pod.sh" "$HERE/governor/run_pod.sh" && memory_kept; }
check "Signed release: the governor is pulled by digest, never built; files checked against the image's release.txt" s_yes
s_refused() { spublish 9.9.9; : > "$S/unsigned"; installed; upgrade yes; rm -f "$S/unsigned"
  grep -q "did not work, nothing was changed" "$S/out" && [ "$(ver)" = "$CURV" ] && ! has "tag " && ! has "pull" &&
  [ "$(count "$GOV")" = 1 ] && memory_kept; }
check "Signed release whose image ANI's release job did not sign: never pulled, nothing changes" s_refused
s_badfile() { spublish 9.9.9; : > "$S/badfile"; installed; upgrade yes; rm -f "$S/badfile"
  [ ! -s "$S/out" ] && has "verify-blob" && ! has "pull" && ! has " verify --" && [ "$(ver)" = "$CURV" ]; }
check "Signed release whose latest.txt ANI's release job did not sign: nothing is offered" s_badfile
s_nobundle() { spublish 9.9.9; rm -f "$PUB/latest.txt.sigstore.json"; installed; upgrade yes
  [ ! -s "$S/out" ] && ! has " verify" && ! has "pull" && [ "$(ver)" = "$CURV" ]; }
check "Signed release with no signature file beside latest.txt: nothing is offered" s_nobundle
s_tampered() { spublish 9.9.9; echo "# changed" >> "$PUB/governor/run_pod.sh"
  sed -i.bak "s|^file governor/run_pod.sh .*|file governor/run_pod.sh $(sha256sum "$PUB/governor/run_pod.sh" | cut -d' ' -f1)|" "$PUB/latest.txt"
  installed; upgrade yes && grep -q "did not work, nothing was changed" "$S/out" && [ "$(ver)" = "$CURV" ] &&
  cmp -s "$INST/gov/run_pod.sh" "$HERE/governor/run_pod.sh" && ! has "tag "; }
check "Signed release: a host file changed on the server, with its hash changed in latest.txt too, is refused" s_tampered
s_older() { spublish 9.9.9 0.0.1; installed; upgrade yes && grep -q "did not work" "$S/out" && [ "$(ver)" = "$CURV" ] && ! has "tag "; }
check "Signed release: latest.txt naming an older signed image as a newer version is refused" s_older
s_untrusted() { spublish 9.9.9; installed; rm -f "$INST/gov/ani_verify.sh"; upgrade yes && [ ! -s "$S/out" ] && ! has "pull" && [ "$(ver)" = "$CURV" ] || return 1
  spublish 9.9.9; installed; sed -i.bak '/"cosign":/d' "$INST/gov/manifest.json"; upgrade yes && [ ! -s "$S/out" ] && ! has "pull" && ! has " verify"; }
check "Signed release on an install that cannot check a signature (no checker, or no pinned cosign): not offered" s_untrusted
s_nounsigned() { publish 9.9.9; installed; echo "$GREF" > "$INST/gov/governor.ref"; upgrade yes
  [ ! -s "$S/out" ] && ! has "build" && [ "$(ver)" = "$CURV" ]; }
check "A signed install is never offered an unsigned (built) upgrade" s_nounsigned
s_badref() { for r in "ghcr.io/someone/ani-governor@sha256:$(printf %064d 7)" "ghcr.io/agentic-node-interface/ani-governor:latest" \
    "ghcr.io/agentic-node-interface/ani-governor@sha256:$(printf %063d 7)" "ghcr.io/agentic-node-interface/ani-governor@sha256:$(printf %063dZ 7)"; do
    spublish 9.9.9; sed -i.bak "s|^governor=.*|governor=$r|" "$PUB/latest.txt"; installed; upgrade yes
    [ ! -s "$S/out" ] && ! has "pull" && [ "$(ver)" = "$CURV" ] || return 1; done; }
check "governor= naming another repository, a tag, or a malformed digest: nothing is offered" s_badref
s_ref() { spublish 9.9.9; installed; upgrade yes && [ "$(cat "$INST/gov/governor.ref")" = "$GREF" ] &&
  rm -f "$INST/gov.previous/unproven" && publish 9.9.10 && upgrade yes && [ "$(ver)" = 9.9.9 ] && [ "$(cat "$INST/gov/governor.ref")" = "$GREF" ] &&
  rm -f "$INST/gov/governor.ref" && upgrade yes && [ "$(ver)" = 9.9.10 ] && [ ! -e "$INST/gov/governor.ref" ]; }
check "Signed upgrade records its digest (governor.ref) for run_pod.sh and then refuses a built upgrade; a built install's upgrade leaves no governor.ref" s_ref
# The signer is fixed in ani_verify.sh: ANI's release workflow file, in ANI's repository, on a version tag only.
signer() {
  id=$(sh "$HERE/governor/ani_verify.sh" identity); W="https://github.com/agentic-node-interface/ani/.github/workflows/sign-governor.yml"
  [ -f "$ROOT/.github/workflows/sign-governor.yml" ] && [ "$(sh "$HERE/governor/ani_verify.sh" issuer)" = "https://token.actions.githubusercontent.com" ] &&
  # The job's repository and trigger are pinned too, and the workflow can never be called from another repository.
  grep -qx 'REPO="agentic-node-interface/ani"' "$HERE/governor/ani_verify.sh" && grep -qx 'TRIGGER="push"' "$HERE/governor/ani_verify.sh" &&
  [ "$(grep -c ' \$PINS ' "$HERE/governor/ani_verify.sh")" = 2 ] && ! grep -q workflow_call "$ROOT/.github/workflows/sign-governor.yml" &&
  for ok in "$W@refs/tags/v0.3.0" "$W@refs/tags/v12.0"; do printf '%s\n' "$ok" | grep -qE "$id" || return 1; done
  for bad in "$W@refs/heads/main" "$W@refs/tags/v1.0-rc1" "$W@refs/tags/v1.0 x" "x$W@refs/tags/v1.0" "$W@refs/pull/3/merge" \
      "https://github.com/agentic-node-interface/ani-fork/.github/workflows/sign-governor.yml@refs/tags/v1.0" \
      "https://github.com/agentic-node-interfaceX/ani/.github/workflows/sign-governor.yml@refs/tags/v1.0" \
      "https://githubXcom/agentic-node-interface/ani/.github/workflows/sign-governor.yml@refs/tags/v1.0" \
      "https://github.com/agentic-node-interface/ani/.github/workflows/tests.yml@refs/tags/v1.0" \
      "https://github.com/phillipabell/ani/.github/workflows/sign-governor.yml@refs/tags/v1.0"; do
    ! printf '%s\n' "$bad" | grep -qE "$id" || { echo "accepted: $bad"; return 1; }; done
  # No way in from outside: the script reads no environment variable for the signer, the scope or cosign.
  ! grep -n '\${*ANI_\|\${[A-Z_]*:-' "$HERE/governor/ani_verify.sh" | grep -q . &&
  ! sh "$HERE/governor/ani_verify.sh" image "ghcr.io/someone/ani-governor@sha256:$(printf %064d 7)" 2>/dev/null &&
  ! S="$S" PATH="$T/lbin:$PATH" sh "$HERE/governor/ani_verify.sh" blob "$T/none" "$T/none" 2>/dev/null
}
check "ani_verify.sh: the only signer accepted is ANI's release workflow on a version tag, run in ANI's repository by a tag push (no branch, fork, look-alike, other workflow or workflow_call)" signer
# GitHub's numeric repository and owner ids are pinned too (a deleted account's name can be taken; its ids cannot).
# The stand-in cosign accepts every bundle here, so only ani_verify.sh's own certificate check decides.
ids_pin() { V="$HERE/governor/ani_verify.sh"; f="$T/ids-blob"; echo x > "$f"
  [ "$(sh "$V" ids)" = "1491804007 371576362" ] &&
  [ "$(gh_ids)" = "$(sh "$V" ids)" ] &&
  for ok in stand-in-ani-ids stand-in-chain-ani-ids; do
    S="$S" PATH="$T/lbin:$PATH" sh "$V" blob "$f" "$FXS/$ok.sigstore.json" 2>/dev/null || { echo "refused: $ok"; return 1; }; done &&
  for bad in signed-by-gitsign-release-job stand-in-other-owner stand-in-longer-repo-id stand-in-two-certs; do
    ! S="$S" PATH="$T/lbin:$PATH" sh "$V" blob "$f" "$FXS/$bad.sigstore.json" 2>/dev/null || { echo "accepted: $bad"; return 1; }; done &&
  echo '{"stand-in": "bundle"}' > "$T/nocert.json" && ! S="$S" PATH="$T/lbin:$PATH" sh "$V" blob "$f" "$T/nocert.json" 2>/dev/null
}
# The ids in ani_verify.sh are the live repository's, when the GitHub API can be asked (offline: the fixed values only).
gh_ids() { r=$(curl -fsS --max-time 10 https://api.github.com/repos/agentic-node-interface/ani 2>/dev/null) || { sh "$HERE/governor/ani_verify.sh" ids; return; }
  printf '%s' "$r" | tr -d ' \n' | sed -n 's/^{"id":\([0-9]*\),.*"owner":{"login":"[^"]*","id":\([0-9]*\),.*/\1 \2/p'; }
check "ani_verify.sh: a signed latest.txt is accepted only from ANI's own GitHub repository and owner ids (one certificate; another project's real release bundle, a look-alike owner id or a longer repository id refused)" ids_pin
# Freeze protection (SIGNING-V1 item 4): ani_verify.sh fresh prints the newest trusted signing time (the certificate's
# notBefore) of latest.txt, or of a fresh.txt naming latest.txt's sha256 signed by the weekly job (another identity).
FRID=$(sh "$HERE/governor/ani_verify.sh" fresh-identity)
sha_of() { if command -v sha256sum >/dev/null 2>&1; then sha256sum < "$1" | cut -d' ' -f1; else shasum -a 256 < "$1" | cut -d' ' -f1; fi; }
fresh_time() { V="$HERE/governor/ani_verify.sh"; f="$T/fl"; echo latest > "$f"
  L="$FXS/stand-in-ani-ids.sigstore.json"; FB="$FXS/stand-in-fresh-ani-ids.sigstore.json"
  fr() { S="$S" PATH="$T/lbin:$PATH" sh "$V" fresh "$@" 2>/dev/null; }
  rm -f "$S/calls" "$S/badfile"; echo "latest_sha256=$(sha_of "$f")" > "$T/fr"; echo "latest_sha256=$(printf %064d 1)" > "$T/frx"
  [ "$(fr "$f" "$L")" = 1797768000 ] || { echo "latest.txt's own time"; return 1; }
  [ "$(fr "$f" "$L" "$T/fr" "$FB")" = 1797999420 ] || { echo "fresh.txt's newer time"; return 1; }
  grep -q -F -- " verify-blob --bundle /in/bundle --certificate-identity-regexp $FRID --certificate-oidc-issuer https://token.actions.githubusercontent.com --certificate-github-workflow-repository=agentic-node-interface/ani --certificate-github-workflow-trigger=schedule /in/blob" "$S/calls" || { echo "fresh signer flags"; return 1; }
  [ "$(fr "$f" "$L" "$T/frx" "$FB")" = 1797768000 ] || { echo "fresh.txt for another latest.txt trusted"; return 1; }
  for bad in signed-by-gitsign-release-job stand-in-other-owner stand-in-two-certs; do
    [ "$(fr "$f" "$L" "$T/fr" "$FXS/$bad.sigstore.json")" = 1797768000 ] || { echo "trusted fresh bundle: $bad"; return 1; }; done
  [ "$(fr "$f" "$L" "$T/none" "$FB")" = 1797768000 ] &&
  ! fr "$f" "$FXS/signed-by-gitsign-release-job.sigstore.json" "$T/fr" "$FB" &&
  : > "$S/badfile" && ! fr "$f" "$L" "$T/fr" "$FB"; r=$?; rm -f "$S/badfile"; return $r
}
check "Freeze protection: ani_verify.sh fresh gives latest.txt's signing time, or a newer one from a fresh.txt that names latest.txt's sha256 and is signed by the weekly job (another latest.txt, another project or owner, two certificates: ignored; latest.txt refused: refused)" fresh_time
fresh_signer() { W="https://github.com/agentic-node-interface/ani/.github/workflows/freshness.yml"; Y="$ROOT/.github/workflows/freshness.yml"
  R="https://github.com/agentic-node-interface/ani/.github/workflows/sign-governor.yml"
  [ -f "$Y" ] && ! grep -q 'workflow_call\|workflow_dispatch\|pull_request' "$Y" && grep -q '^  schedule:' "$Y" &&
  grep -qx 'FRESH_TRIGGER="schedule"' "$HERE/governor/ani_verify.sh" && [ "$(grep -c ' \$FPINS ' "$HERE/governor/ani_verify.sh")" = 1 ] &&
  printf '%s\n' "$W@refs/heads/main" | grep -qE "$FRID" &&
  for bad in "$W@refs/heads/mainx" "$W@refs/heads/dev" "$W@refs/tags/v1.0" "$R@refs/heads/main" "x$W@refs/heads/main" \
      "https://github.com/agentic-node-interface/ani-fork/.github/workflows/freshness.yml@refs/heads/main"; do
    ! printf '%s\n' "$bad" | grep -qE "$FRID" || { echo "accepted: $bad"; return 1; }; done &&
  # the weekly job can never pass for the release job
  ! printf '%s\n' "$W@refs/heads/main" | grep -qE "$(sh "$HERE/governor/ani_verify.sh" identity)" &&
  ! printf '%s\n' "$R@refs/tags/v1.0" | grep -qE "$FRID"
}
check "Freeze protection: the weekly fresh.txt signer is freshness.yml on main, started by its schedule only, and the two signers never stand in for each other" fresh_signer
# ANI restarts itself into a new version (task 1aa8882e): upgrade.sh look / apply / watch / trial, run_pod.sh after 44.
usr() { # usr <args> : upgrade.sh as run_pod.sh runs it, outside the launcher
  rm -f "$S/calls"
  S="$S" PUB="$PUB" PATH="$T/lbin:$PATH" GOVDIR="$INST/gov" IMAGE="$ENGINE" FILE=model.gguf VOLUME=ani-models MEMORY=ani-memory \
    KEYNAME=ani-memory-key ANI_PERMISSIONS_FILE="$INST/permissions" ANI_QUIET_TRIES=0 \
    sh "$INST/gov/upgrade.sh" "$@" < /dev/null > "$S/out" 2>&1
}
PREV="$INST/gov.previous"
sr_look() { publish 9.9.9; installed; usr look "$INST/ani-chat"; [ "$(cat "$S/out")" = "9.9.9 built" ] && [ "$(ver)" = "$CURV" ] && ! has "build" || { echo "built: $(cat "$S/out")"; return 1; }
  publish "$CURV"; usr look "$INST/ani-chat"; [ "$(cat "$S/out")" = newest ] || { echo "newest: $(cat "$S/out")"; return 1; }
  : > "$S/offline"; usr look "$INST/ani-chat"; rm -f "$S/offline"; [ ! -s "$S/out" ] || { echo offline; return 1; }
  spublish 9.9.9; usr look "$INST/ani-chat"; [ "$(cat "$S/out")" = "9.9.9 signed" ] && ! has "pull -q $GREF" || { echo "signed: $(cat "$S/out")"; return 1; }
  : > "$S/badfile"; usr look "$INST/ani-chat"; rm -f "$S/badfile"; [ ! -s "$S/out" ]; }
check "Self-restart: look says which newer version there is (signed or built), newest, or nothing when it cannot tell; installs nothing" sr_look
sr_apply() { publish 9.9.9; installed; usr apply "$INST/ani-chat"; [ $? = 10 ] && [ "$(ver)" = 9.9.9 ] && ! grep -q "Type yes" "$S/out" &&
  [ "$(cat "$PREV/unproven")" = 9.9.9 ] && grep -q "\"version\": *\"$CURV\"" "$PREV/manifest.json" && cmp -s "$PREV/gate.py" "$HERE/governor/gate.py" &&
  ! has "volume rm" && ! has "secret " && [ ! -e "$INST/permissions" ]; }
check "Self-restart: apply upgrades with no second question, keeps the version before it, touches no memory, key or permission" sr_apply
sr_applybad() { publish 9.9.9; echo "# changed" >> "$PUB/governor/gate.py"; installed; usr apply "$INST/ani-chat"; [ $? = 0 ] && [ "$(ver)" = "$CURV" ] &&
  grep -q "nothing was changed" "$S/out" && [ ! -e "$PREV/unproven" ] && ! has "pod rm"; }
check "Self-restart: apply with a changed file: nothing is changed and the open pod is not stopped" sr_applybad
sr_back() { publish 9.9.9; installed; cp "$INST/ani-chat" "$S/chat.before"; usr apply "$INST/ani-chat"
  printf '#!/bin/sh\nexit 1\n' > "$INST/gov/run_pod.sh"                       # the new version cannot start
  echo "123 456" > "$INST/gov/fresh.seen"
  S="$S" PUB="$PUB" PATH="$T/lbin:$PATH" GOVDIR="$INST/gov" ANI_EVENT_CHECK=0 ANI_CONFIRM_ADULT=yes \
    sh "$PREV/upgrade.sh" trial "$INST/ani-chat" < /dev/null > "$S/out" 2>&1
  grep -q "could not start" "$S/out" && grep -q "is back" "$S/out" && [ "$(ver)" = "$CURV" ] && cmp -s "$INST/ani-chat" "$S/chat.before" &&
  cmp -s "$INST/gov/run_pod.sh" "$HERE/governor/run_pod.sh" && [ ! -e "$PREV/unproven" ] && [ "$(cat "$INST/gov/fresh.seen")" = "123 456" ] &&
  [ ! -e "$INST/gov/unproven" ] && [ ! -e "$INST/gov/launcher" ] && has "run .*--pod ani --name ani-governor" && ! has "volume rm" || { cat "$S/out"; return 1; }
  usr look "$INST/ani-chat"; [ ! -s "$S/out" ] || return 1                    # not offered again ...
  publish 9.9.10; usr look "$INST/ani-chat"; [ "$(cat "$S/out")" = "9.9.10 built" ]; }   # ... the next one is
check "Self-restart: a new version that cannot start: the one before is back (files, launcher, image) and starts; that version is not offered again" sr_back
sr_closed() { publish 9.9.9; installed; usr apply "$INST/ani-chat"
  for r in 0 3 129 130; do printf '#!/bin/sh\nexit %s\n' $r > "$INST/gov/run_pod.sh"
    S="$S" PATH="$T/lbin:$PATH" GOVDIR="$INST/gov" ANI_CONFIRM_ADULT=yes sh "$PREV/upgrade.sh" trial "$INST/ani-chat" < /dev/null > "$S/out" 2>&1
    [ $? = $r ] && [ "$(ver)" = 9.9.9 ] && [ -e "$PREV/unproven" ] || return 1; done; }
check "Self-restart: a window closed before the new version was up is not taken for a broken version" sr_closed
sr_auto() { spublish 9.9.9; installed; printf 'upgrades=on\n' > "$INST/permissions"; chmod 600 "$INST/permissions"
  ANI_PERMISSIONS_FILE="$INST/permissions" upgrade - ""; grep -q "automatic upgrades are on" "$S/out" && [ "$(ver)" = 9.9.9 ] || { cat "$S/out"; return 1; }
  publish 9.9.9; installed; printf 'upgrades=on\n' > "$INST/permissions"; chmod 600 "$INST/permissions"
  ANI_PERMISSIONS_FILE="$INST/permissions" upgrade - ""; [ "$(ver)" = "$CURV" ]; }
check "Automatic upgrades on: a signed version is installed without asking; an unsigned one never is" sr_auto
sr_watch() { w=$1; want=$2; mkdir -p "$S/ri" "$S/ro"; rm -f "$S/ri/"* "$S/ro/"*; : > "$S/ro/check"; : > "$S/ro/ready"; : > "$PREV.x"
  mkdir -p "$PREV"; echo 1 > "$PREV/unproven"
  S="$S" PUB="$PUB" PATH="$T/lbin:$PATH" GOVDIR="$INST/gov" IMAGE="$ENGINE" FILE=model.gguf ANI_PERMISSIONS_FILE="$INST/permissions" \
    ANI_RESTART_IN="$S/ri" ANI_RESTART_OUT="$S/ro" ANI_WATCH_STEP=1 sh "$INST/gov/upgrade.sh" watch "$INST/ani-chat" </dev/null >/dev/null 2>&1 &
  p=$!; i=0; while [ ! -f "$S/ri/checked" ] && [ $i -lt 20 ]; do i=$((i+1)); sleep 1; done; kill $p 2>/dev/null; wait $p 2>/dev/null
  rm -f "$PREV.x"; grep -q " $w\$" "$S/ri/checked" && [ ! -e "$PREV/unproven" ] && [ "$(cat "$S/ri/offer" 2>/dev/null | tr '\n' ' ')" = "$want" ]; }
sr_watches() { publish 9.9.9; installed; printf 'upgrades=on\n' > "$INST/permissions"; chmod 600 "$INST/permissions"
  sr_watch newer "version=9.9.9 auto=off signed=no " || return 1                # built from files: always asked
  spublish 9.9.9; installed; sr_watch newer "version=9.9.9 auto=off signed=yes " || return 1   # no setting: asked
  printf 'upgrades=on\n' > "$INST/permissions"; chmod 600 "$INST/permissions"; sr_watch newer "version=9.9.9 auto=on signed=yes " || return 1
  publish "$CURV"; installed; sr_watch newest ""; }
check "Self-restart: the watcher tells the governor of a newer version, automatic only when signed and allowed, and notes that this one works" sr_watches
sr_un() { grep -q 'governor.\$d' "$HERE/uninstall.sh" && grep -q 'rm -f "$GOVDIR/skip"' "$HERE/uninstall.sh"; }
check "Uninstall removes the kept version and the skip note" sr_un

# A stand-in latest.txt bundle signed NOW (notBefore = this minute), so the upgrade cases do not depend on the date.
now_bundle() { t=$(date -u +%y%m%d%H%M%S)Z
  c=$({ printf '\060\036\027\015%s\027\015%s' "$t" "$t"; printf %s MAAwGgYKKwYBBAGDvzABDwQMDAoxNDkxODA0MDA3MBkGCisGAQQBg78wAREECwwJMzcxNTc2MzYy | base64 -d; } | base64 | tr -d '\n')
  printf '{"verificationMaterial":{"certificate":{"rawBytes":"%s"}}}\n' "$c" > "$PUB/latest.txt.sigstore.json"; }
seen_set() { n=$(date +%s); echo "$((n - $1 * 86400)) $((n - $2 * 86400))" > "$INST/gov/fresh.seen"; }
seen_age() { set -- $(cat "$INST/gov/fresh.seen"); echo $(( ($(date +%s) - $1) / 86400 )); }
s_fresh() { spublish "$CURV"; now_bundle; installed; echo "$GREF" > "$INST/gov/governor.ref"
  # checked today, 40 days since anything vouched: no check (once a day), the notice
  seen_set 40 0; upgrade - && grep -q "could not confirm for 40 days" "$S/out" && ! has "verify-blob" || { echo "notice"; return 1; }
  # offline: the same notice, nothing recorded
  seen_set 40 2; : > "$S/offline"; upgrade -; rm -f "$S/offline"
  grep -q "could not confirm for 40 days" "$S/out" && [ "$(seen_age)" = 40 ] || { echo "offline"; return 1; }
  # signature refused: nothing recorded, the notice
  : > "$S/badfile"; upgrade -; rm -f "$S/badfile"
  grep -q "could not confirm for 40 days" "$S/out" && [ "$(seen_age)" = 40 ] || { echo "refused"; return 1; }
  # checked two days ago: the check runs with the installed checker, the version file signed now is recorded, no notice
  upgrade - && has "verify-blob" && [ "$(seen_age)" = 0 ] && ! grep -q "could not confirm" "$S/out" || { echo "recorded"; return 1; }
  # an older vouched time never replaces a newer one
  n=$(date +%s); echo "$((n + 86400)) $((n - 2 * 86400))" > "$INST/gov/fresh.seen"; upgrade - &&
  [ "$(cut -d' ' -f1 "$INST/gov/fresh.seen")" = "$((n + 86400))" ] || { echo "older replaced newer"; return 1; }
  # a built install (no governor.ref) is never told this
  rm -f "$INST/gov/governor.ref"; seen_set 40 0; upgrade - && ! grep -q "could not confirm" "$S/out"
}
check "Freeze protection: a signed install says so at every start once nothing has vouched for 40 days (offline or signature refused too), checks at most once a day, records the newest vouched time only" s_fresh
pod_ref() { G="$HERE/governor"
  grep -q 'GREF=$(cat "$HERE"/governor.ref' "$G/run_pod.sh" && grep -q 'ghcr.io/agentic-node-interface/ani-governor@sha256:\*) { podman pull -q "$GREF" && podman tag "$GREF" "$GOV_IMAGE"; }' "$G/run_pod.sh"; }
check "run_pod.sh: a missing governor image of a signed install is pulled by its digest again, never built" pod_ref
# Signed install (tasks 316a27b4, 73ad8dae): latest.txt in the download names the signed governor; install.sh has
# ani_verify.sh check latest.txt and the digest (pinned cosign), pulls by digest, never builds, and checks every file
# of the download against release.txt inside the image before installing anything. Podman's settings stay untouched.
H3="$T/home3"; CFG3="$H3/.config/containers"; G3="$H3/.local/share/ani/governor"
sdownload() {  # sdownload [image version] : this version as a signed download in $PUB
  spublish "$CURV" "${1:-$CURV}"
  for f in uninstall.sh get_model.sh get_age.sh ani_chat.sh ani_chat.py chat_window.sh; do cp "$HERE/$f" "$PUB/"; done
}
sinstall() {  # runs the download's install.sh against the stand-in podman; HOME and DEST are $H3; output in $S/out
  [ -n "${KEEP_HOME:-}" ] || { rm -rf "$H3"; mkdir -p "$H3"; }; rm -f "$S/calls"   # KEEP_HOME=1: install again over it
  [ -n "${PRE_ADULT:-}" ] && mkdir -p "$H3/.config/ani" && echo confirmed=yes > "$H3/.config/ani/adult-confirmed"
  [ -n "${PRE_ASK:-}" ] && mkdir -p "$H3/.config/ani" && : > "$H3/.config/ani/ask-adult"
  HOME="$H3" S="$S" PATH="$T/lbin:$T/bin:$PATH" ANI_TEST_DEST="$H3" ANI_TEST_UNAME_S=Linux ANI_TEST_UNAME_M=x86_64 \
    ANI_CONFIRM_ADULT="${ADULT-yes}" ANI_ASK_ADULT="${ASK-1}" ANI_TEST_TTY="${TTYF:-$T/no-tty}" \
    ANI_TEST_MEM_KB=$BIG ANI_TEST_DISK_KB=$DISK ANI_TEST_BOARD= sh "$PUB/install.sh" < /dev/null > "$S/out" 2>&1
}
si_yes() { sdownload; sinstall || return 1
  grep -q "Ready. ANI is installed." "$S/out" && has "pull -q $GREF" && ! has "build" && has "pull -q $COSIGN" && verified_first &&
  has "tag $GREF localhost/ani-governor:latest" && [ "$(cat "$G3/governor.ref")" = "$GREF" ] &&
  cmp -s "$G3/release.txt" "$S/img/governor/release.txt" && grep -qx ani_verify.sh "$G3/files.txt" && [ ! -e "$CFG3" ]; }
check "Signed install: latest.txt and the digest checked by the pinned cosign, then pulled by digest and tagged, never built; Podman's settings untouched" si_yes
si_refused() { sdownload; : > "$S/unsigned"; sinstall; rc=$?; rm -f "$S/unsigned"
  [ "$rc" = 1 ] && grep -q "does not carry ANI's signature" "$S/out" && ! has "pull -q $GREF" && ! has "tag " && [ ! -e "$G3" ]; }
check "Signed install whose image ANI's release job did not sign: stops before the pull, nothing of ANI installed" si_refused
si_badfile() { sdownload; : > "$S/badfile"; sinstall; rc=$?; rm -f "$S/badfile"
  [ "$rc" = 1 ] && grep -q "does not carry ANI's signature" "$S/out" && ! has " verify --" && ! has "pull -q $GREF" && [ ! -e "$G3" ]; }
check "Signed install whose latest.txt ANI's release job did not sign: stops, nothing of ANI installed" si_badfile
si_tampered() { sdownload; echo "# changed" >> "$PUB/governor/run_pod.sh"; sinstall; rc=$?
  [ "$rc" = 1 ] && grep -q "does not match ANI's signed release (governor/run_pod.sh)" "$S/out" && ! has "tag " && [ ! -e "$G3" ]; }
check "Signed install: a download file that differs from the signed release.txt stops the install" si_tampered
si_launch() { sdownload; echo "# changed" >> "$PUB/launch.sh"; sinstall; [ $? = 1 ] && grep -q "(launch.sh)" "$S/out"; }
check "Signed install: launch.sh is checked too" si_launch
si_version() { sdownload 0.0.1; sinstall; [ $? = 1 ] && grep -q "not the version" "$S/out" && ! has "tag "; }
check "Signed install: an image of another version than the download is refused" si_version
si_nokey() { sdownload; rm -f "$PUB/latest.txt.sigstore.json"; sinstall; [ $? = 3 ] && grep -q "needed to check ANI's signature" "$S/out" &&
  grep -q "Nothing was changed" "$S/out" && [ ! -e "$S/calls" ] || return 1
  sdownload; sed -i.bak '/"cosign":/d' "$PUB/governor/manifest.json"; sinstall; [ $? = 3 ] && grep -q "needed to check ANI's signature" "$S/out" && [ ! -e "$S/calls" ]; }
check "Signed release without its signature file or without the pinned cosign: stops before changing anything (fail closed)" si_nokey
si_badref() { for r in "ghcr.io/someone/ani-governor@sha256:$(printf %064d 7)" "ghcr.io/agentic-node-interface/ani-governor:latest" \
    "ghcr.io/agentic-node-interface/ani-governor@sha256:$(printf %063d 7)" "ghcr.io/agentic-node-interface/ani-governor@sha256:$(printf %063dZ 7)"; do
    sdownload; sed -i.bak "s|^governor=.*|governor=$r|" "$PUB/latest.txt"; sinstall
    [ $? = 3 ] && grep -q "not ANI's signed release" "$S/out" && [ ! -e "$S/calls" ] || return 1; done; }
check "governor= naming another repository, a tag, or a malformed digest: the install stops, nothing changed" si_badref
si_dev() { sdownload; sed -i.bak '/^governor=/d' "$PUB/latest.txt"; sinstall || return 1
  has "build -q -t localhost/ani-governor:latest" && ! has "pull -q ghcr.io/agentic-node-interface" && [ ! -e "$G3/governor.ref" ] && [ ! -e "$CFG3" ]; }
check "No signed release named (development download): built here as before, Podman's settings untouched" si_dev
si_uninstall() { sdownload; sinstall || return 1
  HOME="$H3" S="$S" PATH="$T/lbin:$T/bin:$PATH" sh "$PUB/uninstall.sh" > "$S/out" 2>&1
  [ ! -e "$G3" ] && [ ! -e "$CFG3" ] && has "rmi $COSIGN"; }
check "Uninstall after a signed install: the governor files and the pinned cosign image are removed, Podman's settings never touched" si_uninstall
# Installing again keeps a copy of the governor it replaces (task 30da149b), the newest ANI_KEEP_BACKUPS (3), and says so.
A3="$H3/.local/share/ani"; L3="$H3/state/install.log"   # ANI_TEST_DEST puts the log in DEST/state
copies() { ls -d "$A3"/governor-backup-*-20*T* 2>/dev/null; }   # the installer's own copies only
HAND="governor-backup-20261230-pre-0.3.4 governor-backup-mine"   # made by hand (trailblazer has the first): never touched
si_backup() { sdownload; sinstall || return 1
  [ -z "$(copies)" ] || { echo "a copy on a first install"; return 1; }
  echo old > "$G3/marker"; KEEP_HOME=1 sinstall; rc=$?; [ "$rc" = 0 ] || { echo "reinstall rc $rc"; return 1; }
  B1=$(copies); [ "$(echo "$B1" | wc -l)" = 1 ] || { echo "copies: $B1"; return 1; }
  case "$B1" in "$A3/governor-backup-$CURV-20"[0-9][0-9]*T*) ;; *) echo "name $B1"; return 1 ;; esac
  [ "$(cat "$B1/marker")" = old ] && [ -f "$B1/run_pod.sh" ] && [ -f "$B1/files.txt" ] || { echo "copy incomplete"; return 1; }
  grep -qF "kept a copy of the governor already installed (version $CURV) in $B1" "$L3" || { echo "not in the log"; return 1; }
  for h in $HAND; do mkdir -p "$A3/$h" && echo mine > "$A3/$h/note"; done
  for i in 1 2 3; do KEEP_HOME=1 sinstall || return 1; done
  [ "$(copies | wc -l)" = 3 ] && [ ! -e "$B1" ] && grep -qF "removed an older governor copy, $B1" "$L3" || { echo "kept: $(copies)"; return 1; }
  rm -f "$G3/marker"   # not ANI's file: the uninstaller leaves unknown files, and with them the folder
  HOME="$H3" S="$S" PATH="$T/lbin:$T/bin:$PATH" sh "$PUB/uninstall.sh" > "$S/out" 2>&1
  [ -z "$(copies)" ] && [ ! -e "$G3" ] || { echo "uninstall left: $(copies)"; return 1; }
  for h in $HAND; do [ "$(cat "$A3/$h/note" 2>/dev/null)" = mine ] || { echo "hand copy $h removed"; return 1; }; done; }
check "Install over an earlier ANI: a copy of the old governor is kept as governor-backup-<version>-<time> and named in the log, the newest 3 kept, uninstall removes them; copies made by hand under other names are never touched" si_backup
si_backup_fail() { sdownload; sinstall || return 1
  echo old > "$G3/marker"; cp "$G3/run_pod.sh" "$S/run_pod.before"; echo "# old" >> "$G3/run_pod.sh"; chmod a-w "$A3"
  KEEP_HOME=1 sinstall; rc=$?; chmod u+w "$A3"
  [ "$rc" = 1 ] && grep -q "could not keep a copy of the version already installed, so nothing was replaced" "$S/out" &&
    tail -n 1 "$G3/run_pod.sh" | grep -qx "# old" && [ -z "$(copies)" ]; }
check "Install over an earlier ANI where the copy cannot be made: stops before replacing anything" si_backup_fail
si_backup_retry() { sdownload; sinstall || return 1
  sed -i.bak 's/"version": *"[0-9.]*"/"version": "0.0.1"/' "$G3/manifest.json"; rm -f "$G3/manifest.json.bak"
  for i in 1 2 3 4 5; do KEEP_HOME=1 sinstall || return 1; done
  [ "$(copies | grep -c "/governor-backup-0.0.1-")" = 1 ] && [ "$(copies | wc -l)" = 4 ] || { echo "kept: $(copies)"; return 1; }; }
check "Install of a new version tried again and again: the copy of the version before it is never the one removed" si_backup_retry
# 18 or older (Phil 2026-12-24, task e4e794b8): asked once before anything changes, the answer kept on this computer.
AF3="$H3/.config/ani/adult-confirmed"
adult_install() {  # adult_install <answer typed, or "-" for no keyboard> : sinstall with the question really asked
  rm -f "$S/tty"; TTYF=""; [ "$1" = - ] || { printf '%s\n' "$1" > "$S/tty"; TTYF="$S/tty"; }
  sdownload; sed -i.bak '/^governor=/d' "$PUB/latest.txt"; ADULT=""; sinstall; rc=$?; ADULT=yes; TTYF=""; return $rc; }
ad_yes() { adult_install yes || return 1
  grep -q "Are you 18 or older?" "$S/tty" && grep -qx confirmed=yes "$AF3" && grep -qx how=asked "$AF3" &&
  grep -q "^when=20" "$AF3" && grep -q "Ready. ANI is installed." "$S/out"; }
check "18+: the installer asks 'Are you 18 or older?'; yes installs and keeps the answer on this computer" ad_yes
ad_no() { adult_install no; [ $? = 3 ] && grep -q "adults only (18 or older), so it was not installed" "$S/out" &&
  grep -q "Nothing was changed" "$S/out" && [ ! -e "$S/calls" ] && [ ! -e "$AF3" ] && [ ! -e "$G3" ]; }
check "18+: no stops the install before anything changes, and nothing is recorded" ad_no
ad_nokbd() { adult_install -; [ $? = 3 ] && grep -q "could not be asked here" "$S/out" && grep -q ANI_CONFIRM_ADULT=yes "$S/out" &&
  [ ! -e "$S/calls" ] && [ ! -e "$AF3" ]; }
check "18+: with no keyboard to ask on, the install stops (never assumed yes) and says how a script answers it" ad_nokbd
ad_env() { sdownload; sed -i.bak '/^governor=/d' "$PUB/latest.txt"; sinstall && grep -qx how=env "$AF3"; }
check "18+: ANI_CONFIRM_ADULT=yes answers for a script, recorded as such" ad_env
ad_once() { PRE_ADULT=1; adult_install -; rc=$?; PRE_ADULT=""; [ "$rc" = 0 ] && [ ! -e "$S/tty" ] && grep -q "Ready. ANI is installed." "$S/out"; }
check "18+: asked once; an install again (or an upgrade) with the answer kept does not ask again" ad_once
ad_launch() {  # an install from before the question: the launcher asks once, before any pod starts
  H5="$T/home5"; rm -rf "$H5" "$S/calls"; mkdir -p "$H5"
  for a in no - yes; do rm -f "$S/tty"; TT="$T/no-tty"; [ "$a" = - ] || { printf '%s\n' "$a" > "$S/tty"; TT="$S/tty"; }
    HOME="$H5" ANI_CONFIRM_ADULT= ANI_TEST_TTY="$TT" S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf VOLUME=ani-models \
      MEMORY=ani-memory KEYNAME=ani-memory-key DBUS_SESSION_BUS_ADDRESS=unix:path=/test GOVDIR="$HERE/governor" \
      sh "$HERE/launch.sh" </dev/null >"$S/out" 2>&1; rc=$?
    case "$a" in
      no) [ "$rc" = 3 ] && grep -q "adults only (18 or older)" "$S/out" && [ ! -e "$S/calls" ] && [ ! -e "$H5/.config/ani/adult-confirmed" ] || return 1 ;;
      -) [ "$rc" = 3 ] && grep -q "Open ANI once in a terminal" "$S/out" && [ ! -e "$S/calls" ] || return 1 ;;
      yes) grep -q "Are you 18 or older?" "$S/tty" && grep -qx how=asked "$H5/.config/ani/adult-confirmed" && has "pod create" || return 1 ;;
    esac; done; }
check "18+: an install from before the question is asked once by the launcher; no or no keyboard opens nothing" ad_launch
starting_line() {  # task e4ad8a7c (was be09ca24): the banner, once, in a terminal only, after the 18+ answer and before the slow steps
  n=$(grep -nF "printf '\\n  ANI - Agentic Node Interface.\\n\\n'" "$HERE/launch.sh" | cut -d: -f1)
  a=$(grep -n 'Are you 18 or older?' "$HERE/launch.sh" | tail -1 | cut -d: -f1)
  u=$(grep -n 'upgrade.sh" check' "$HERE/launch.sh" | head -1 | cut -d: -f1)
  m=$(grep -n 'podman machine start' "$HERE/launch.sh" | head -1 | cut -d: -f1)
  [ -n "$n" ] && [ "$n" -gt "$a" ] && [ "$n" -lt "$u" ] && [ "$n" -lt "$m" ] &&
  grep -q '\[ -t 1 \] && \[ -z "${ANI_BANNER_SHOWN:-}" \]' "$HERE/launch.sh" &&
  ! grep -q "Starting ANI\|Agentic Node Interface" "$S/out"; }   # $S/out: the launcher runs just above, with its output in a file
check "Launcher draws the banner once in a terminal, before the upgrade check and the pod; never into a file; no \"Starting ANI...\"" starting_line
mac_starting_line() {  # the same banner in the Mac launcher (tasks 65eee17d, e4ad8a7c): after the 18+ answer, before the Podman VM
  L="$ROOT/ANI_Mac/support/launch.sh"
  n=$(grep -nF "printf '\\n  ANI - Agentic Node Interface.\\n\\n'" "$L" | cut -d: -f1)
  a=$(grep -n 'Are you 18 or older?' "$L" | tail -1 | cut -d: -f1)
  m=$(grep -n 'podman machine start' "$L" | head -1 | cut -d: -f1)
  [ -n "$n" ] && [ -n "$a" ] && [ -n "$m" ] && [ "$n" -gt "$a" ] && [ "$n" -lt "$m" ] &&
  [ "$(grep -c 'Starting ANI\.\.\.' "$L")" = 0 ] &&
  grep -q '\[ -t 1 \] && \[ -z "${ANI_BANNER_SHOWN:-}" \]' "$L"; }
check "Mac launcher draws the banner once in a terminal, after the 18+ answer and before the Podman VM starts" mac_starting_line
# The flag (Phil 2026-12-26 23:58, task ee91bb9e): off by default; ANI_ASK_ADULT or the file ~/.config/ani/ask-adult turns it on.
ad_off() { ASK=""; adult_install no; rc=$?; ASK=1  # "no" would be typed, but nothing asks
  [ "$rc" = 0 ] && grep -q "Ready. ANI is installed." "$S/out" && ! grep -q "18 or older" "$S/tty" "$S/out" && [ ! -e "$AF3" ]; }
check "18+ flag off (the default): the installer does not ask, writes nothing, and installs" ad_off
ad_off_nokbd() { ASK=""; adult_install -; rc=$?; ASK=1; [ "$rc" = 0 ] && grep -q "Ready. ANI is installed." "$S/out" && [ ! -e "$AF3" ]; }
check "18+ flag off: with no keyboard and no ANI_CONFIRM_ADULT the install still goes on" ad_off_nokbd
ad_file() { ASK=""; PRE_ASK=1; adult_install no; rc=$?; ASK=1; PRE_ASK=""
  [ "$rc" = 3 ] && grep -q "Are you 18 or older?" "$S/tty" && grep -q "so it was not installed" "$S/out" && [ ! -e "$AF3" ]; }
check "18+ flag on by the file ~/.config/ani/ask-adult: the installer asks, and no stops it" ad_file
ad_zero() { ASK=0; PRE_ASK=1; adult_install no; rc=$?; ASK=1; PRE_ASK=""
  [ "$rc" = 0 ] && ! grep -q "18 or older" "$S/tty" && [ ! -e "$AF3" ]; }
check "18+ flag: ANI_ASK_ADULT=0 turns it off even with the ask-adult file" ad_zero
ad_launch_off() {  # the launcher with the flag off: no question, nothing written, the chat opens
  H5="$T/home5"; rm -rf "$H5" "$S/calls"; mkdir -p "$H5"; printf 'no\n' > "$S/tty"
  HOME="$H5" ANI_ASK_ADULT= ANI_CONFIRM_ADULT= ANI_TEST_TTY="$S/tty" S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf \
    VOLUME=ani-models MEMORY=ani-memory KEYNAME=ani-memory-key DBUS_SESSION_BUS_ADDRESS=unix:path=/test GOVDIR="$HERE/governor" \
    sh "$HERE/launch.sh" </dev/null >"$S/out" 2>&1
  ! grep -q "18 or older" "$S/tty" "$S/out" && [ ! -e "$H5/.config/ani/adult-confirmed" ] && has "pod create" || return 1
  rm -f "$S/calls"; mkdir -p "$H5/.config/ani"; : > "$H5/.config/ani/ask-adult"  # the file switches it on: "no" opens nothing
  HOME="$H5" ANI_ASK_ADULT= ANI_CONFIRM_ADULT= ANI_TEST_TTY="$S/tty" S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf \
    VOLUME=ani-models MEMORY=ani-memory KEYNAME=ani-memory-key DBUS_SESSION_BUS_ADDRESS=unix:path=/test GOVDIR="$HERE/governor" \
    sh "$HERE/launch.sh" </dev/null >"$S/out" 2>&1; [ $? = 3 ] && [ ! -e "$S/calls" ]; }
check "18+ flag in the launcher: off asks nothing and opens the chat; the ask-adult file turns the question back on" ad_launch_off
s_release() { sh "$HERE/governor/upgrade.sh" release | cmp -s - "$HERE/governor/release.txt"; }
check "release.txt matches this download (sh upgrade.sh release > release.txt, then publish > latest.txt)" s_release
# A governor= line is added by the sign job (ANI_GOVERNOR_REF) after CI signs; the rest must match this download.
published() { sh "$HERE/governor/upgrade.sh" publish | cmp -s - "$(grep -v '^governor=' "$HERE/latest.txt" > "$T/lt"; echo "$T/lt")" &&
  { ! grep -q '^governor=' "$HERE/latest.txt" || grep -qx 'governor=ghcr.io/agentic-node-interface/ani-governor@sha256:[0-9a-f]\{64\}' "$HERE/latest.txt"; }; }
check "latest.txt matches this download (sh ANI_Linux/support/governor/upgrade.sh publish > ANI_Linux/support/latest.txt)" published

# The memory key in the desktop keyring (task 5927647a) ------------------------------------------------------------
kr() {  # kr <keyring: ok|broken|none> <keyring key or -> <podman key or -> <memory yes|no>
  rm -f "$S/krok" "$S/krbroken" "$S/kr"
  [ "$1" != none ] && : > "$S/krok"; [ "$1" = broken ] && : > "$S/krbroken"
  k=$2; p=$3; m=$4
  rm -f "$S/calls" "$S/key" "$S/mem" "$S/rcs" "$S/seen" "$S/seenpath" "$S/out"; [ "$m" = yes ] && : > "$S/mem"
  [ "$k" != - ] && printf '%s' "$k" > "$S/kr"; [ "$p" != - ] && printf '%s\n' "$p" > "$S/key"
  S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf VOLUME=ani-models MEMORY=ani-memory KEYNAME=ani-memory-key \
    DBUS_SESSION_BUS_ADDRESS=unix:path=/test GOVDIR="$HERE/governor" sh "$HERE/launch.sh" </dev/null >"$S/out" 2>&1
}
gone() { [ -s "$S/seenpath" ] && [ ! -e "$(cat "$S/seenpath")" ] && [ ! -e "$(dirname "$(cat "$S/seenpath")")" ]; }
no_env_key() { ! grep "name ani-governor" "$S/calls" | grep -q "KEY\|SECRET-KEY"; }
# The keyring holds "b64:" + base64 (one line, task 49236433); krval decodes what the stand-in keyring holds.
krval() { v=$(cat "$S/kr"); case "$v" in b64:*) printf '%s' "${v#b64:}" | base64 -d ;; *) printf 'RAW:%s' "$v" ;; esac; }
kr_first() { kr ok - - no && [ "$(krval)" = KEY ] && ! has "secret create" && ! has "--secret" &&
  [ "$(cat "$S/seen")" = KEY ] && [ "$(cat "$S/seenmode")" = drwx------ ] && gone && no_env_key; }
check "Keyring, first run: key made into the keyring, handed over in a private tmpfs file, deleted after the chat" kr_first
kr_normal() { kr ok K1 - yes && [ "$(cat "$S/seen")" = K1 ] && ! has "age-keygen" && ! has "secret create" && ! has "secret rm" &&
  [ "$(krval)" = K1 ] && gone && no_env_key; }
check "Keyring has the key, memory there: the same key is used, nothing made or removed (old raw entry rewritten one-line)" kr_normal
kr_multiline() { kr ok "$(printf '# created: x\n# public key: age1x\nAGE-SECRET-KEY-1X')" - yes &&
  [ "$(wc -l < "$S/kr")" -eq 0 ] && [ "$(krval)" = "$(printf '# created: x\n# public key: age1x\nAGE-SECRET-KEY-1X')" ] &&
  [ "$(cat "$S/seen")" = "$(printf '# created: x\n# public key: age1x\nAGE-SECRET-KEY-1X')" ] && ! has "age-keygen" && gone; }
check "A multi-line key in the keyring is used and rewritten as ONE line (a raw one breaks a plaintext login.keyring)" kr_multiline
kr_migrate() { kr ok - OLDKEY yes && [ "$(krval)" = OLDKEY ] && has "secret rm ani-memory-key" &&
  [ "$(cat "$S/seen")" = OLDKEY ] && ! has "age-keygen" && ! has "--secret" && gone; }
check "Upgrade from a Podman secret: the key is copied to the keyring, checked, then removed from Podman" kr_migrate
kr_migrate_fail() { kr broken - OLDKEY yes && ! has "secret rm" && [ "$(cat "$S/key")" = OLDKEY ] &&
  has "--secret ani-memory-key,target=ani-memory-key" && ! has "age-keygen"; }
check "Keyring loses the key on the check: the Podman secret is kept and used, no new key" kr_migrate_fail
kr_locked() { kr ok - - yes && ! has "age-keygen" && ! has "secret create" && [ ! -s "$S/kr" ] && [ ! -e "$S/seen" ] &&
  ! has "--secret" && has "name ani-governor"; }
check "Memory files but no key anywhere: no key is made, the chat still opens" kr_locked
kr_headless() { kr none - - no && has "secret create ani-memory-key" && grep -q "no keyring" "$S/out" &&
  has "--secret ani-memory-key,target=ani-memory-key" && [ ! -e "$S/seen" ]; }
check "No keyring (ssh, no secret-tool): one plain line, the key goes to Podman's store as before" kr_headless
kr_headless_kept() { kr none - OLDKEY yes && ! has "secret rm" && ! has "secret create" && has "--secret ani-memory-key,target=ani-memory-key"; }
check "No keyring and a Podman secret: it is used as is, not moved, not removed" kr_headless_kept
kr_nobus() { rm -f "$S/calls"; : > "$S/krok"; rm -f "$S/kr" "$S/key"; : > "$S/mem"
  S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf VOLUME=ani-models MEMORY=ani-memory KEYNAME=ani-memory-key \
    DBUS_SESSION_BUS_ADDRESS= XDG_RUNTIME_DIR=/nonexistent GOVDIR="$HERE/governor" sh "$HERE/launch.sh" </dev/null >/dev/null 2>&1
  ! has "secret-tool"; }
check "No session bus: the keyring is not even tried (no waiting)" kr_nobus

uninstall_memory() {
  rm -f "$T/calls"; mkdir -p "$T/home2"
  out=$(HOME="$T/home2" PATH="$T/bin:$PATH" sh "$HERE/uninstall.sh" 2>&1)
  printf '%s' "$out" | grep -q "memory of your chats" && grep -q "podman volume rm -f ani-memory" "$T/calls" &&
    grep -q "podman secret rm ani-memory-key" "$T/calls" && grep -q "podman pod rm -f ani" "$T/calls" &&
    grep -q "podman rmi localhost/ani-governor:latest" "$T/calls" && grep -q "secret-tool clear app ani key ani-memory-key" "$T/calls"
}
check "Uninstall removes the memory volume, the key (keyring and Podman), any leftover pod and the governor image" uninstall_memory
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
  # Image digests (@sha256:, SIGNING-V1 item 4) are not fetched files: left out here, checked by images_pinned below.
  [ "$(sed 's/@sha256:[0-9a-f]\{64\}//g' "$HERE/install.sh" | grep -o '[0-9a-f]\{64\}' | sort | tr -d '\n')" = "$(sed 's/@sha256:[0-9a-f]\{64\}//g' "$ROOT/ANI_Windows/support/install.ps1" | grep -o '[0-9a-f]\{64\}' | sort | tr -d '\n')" ]
}
check "Linux/Mac and Windows installers fetch the same checked files (model and age)" installer_memory
# Third-party images by digest (SIGNING-V1.md item 4, task 68730721): manifest.json "images" is the one list, so the
# governor's signature covers it. Every image the Linux scripts name is name:tag@sha256:<64 hex> and equals its entry.
images_pinned() {
  G="$HERE/governor"; M="$G/manifest.json"
  pin() { sed -n 's/^ *"'"$1"'": *"\([^"]*@sha256:[0-9a-f]\{64\}\)".*/\1/p' "$M" | head -n 1; }
  for k in model search tailscale helper base cosign; do [ -n "$(pin $k)" ] || return 1; done
  # install.sh and upgrade.sh read the pins from manifest.json themselves (no copy): run their own pin lines.
  grep -E '^(pin\(\) |(IMAGE|HELPER|COSIGN)=\$\(pin )' "$HERE/install.sh" > "$T/ipins.sh" &&
  [ "$(HERE="$HERE" sh -c '. "$1"; echo "$IMAGE|$HELPER|$COSIGN"' sh "$T/ipins.sh")" = "$(pin model)|$(pin helper)|$(pin cosign)" ] &&
  grep -q '^COSIGN=\$(pin cosign)$' "$G/ani_verify.sh" && ! grep -q '@sha256:[0-9a-f]\{64\}' "$G/ani_verify.sh" "$HERE/uninstall.sh" &&
  grep -E '^(pin\(\) |HELPER=\$\(pin )' "$G/upgrade.sh" > "$T/upins.sh" &&
  [ "$(HERE="$G" sh -c '. "$1"; echo "$HELPER"' sh "$T/upins.sh")" = "$(pin helper)" ] &&
  ! grep -q '@sha256:[0-9a-f]\{64\}' "$HERE/install.sh" "$G/upgrade.sh" &&
  [ "$(sed -n 's/^IMAGE="\([^"]*\)".*/\1/p' "$ROOT/ANI_Mac/support/install.sh")" = "$(pin model)" ] &&
  [ "$(sed -n 's/^HELPER="\([^"]*\)".*/\1/p' "$ROOT/ANI_Mac/support/install.sh")" = "$(pin helper)" ] &&
  [ "$(sed -n 's/^\$Image *= *"\([^"]*\)".*/\1/p' "$ROOT/ANI_Windows/support/install.ps1" | tr -d '\r')" = "$(pin model)" ] &&
  [ "$(sed -n 's/^\$Helper *= *"\([^"]*\)".*/\1/p' "$ROOT/ANI_Windows/support/install.ps1" | tr -d '\r')" = "$(pin helper)" ] &&
  [ "$(sed -n 's/^FROM //p' "$G/Containerfile")" = "$(pin base)" ] &&
  grep -q '^image=.*@sha256:' "$HERE/latest.txt" &&
  ! grep -n -E '(docker\.io|ghcr\.io)/[^ "]*:[A-Za-z0-9._-]+(["} ]|$)' "$G/run_pod.sh" "$G/upgrade.sh" "$HERE/install.sh" "$G/Containerfile" | grep -v '@sha256:' | grep -q . &&
  ! grep -q 'searxng:2026\|tailscale:stable}' "$G/run_pod.sh"
}
check "Third-party images are pinned by digest, one list in manifest.json (model, search, tailscale, helper, base, cosign; Mac and Windows installers too)" images_pinned
# run_pod.sh: the default for each image is its pin; a launcher from before the pins (model by tag) gets the pinned one.
pod_pins() {
  G="$HERE/governor"; M="$G/manifest.json"
  pin() { sed -n 's/^ *"'"$1"'": *"\([^"]*@sha256:[0-9a-f]\{64\}\)".*/\1/p' "$M" | head -n 1; }
  head -n "$(grep -n '^TS_IMAGE=' "$G/run_pod.sh" | cut -d: -f1)" "$G/run_pod.sh" > "$T/pins.sh"
  out=$(cd "$G" && env -u IMAGE -u SEARCH_IMAGE -u TS_IMAGE sh -c '. "$1"; echo "$IMAGE|$SEARCH_IMAGE|$TS_IMAGE"' sh "$T/pins.sh")
  [ "$out" = "$(pin model)|$(pin search)|$(pin tailscale)" ] || return 1
  old=$(cd "$G" && IMAGE="$(pin model | sed 's/@sha256:.*//')" sh -c '. "$1"; echo "$IMAGE"' sh "$T/pins.sh")
  [ "$old" = "$(pin model)" ] || return 1
  other=$(cd "$G" && IMAGE=ghcr.io/ggml-org/llama.cpp:light-b99999 sh -c '. "$1"; echo "$IMAGE"' sh "$T/pins.sh")
  [ "$other" = ghcr.io/ggml-org/llama.cpp:light-b99999 ]
}
check "run_pod.sh runs the pinned images; an old launcher's tag-only model name gets its pin" pod_pins
# Server mode (SERVER.md): no chat window, the API and its page run as a service of the person's own user.
server() {  # server <env assignments...> : run_pod.sh in server mode against the stand-in podman
  rm -f "$S/calls" "$S/key" "$S/mem" "$S/out"; : > "$S/key"; : > "$S/mem"
  env S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf VOLUME=ani-models MEMORY=ani-memory KEYNAME=ani-memory-key \
    ANI_NO_KEYRING=1 ANI_SERVER=1 "$@" sh "$HERE/governor/run_pod.sh" </dev/null >"$S/out" 2>&1
}
srv_pod() { server && has "pod create --name ani --label ani.server=1 -p 127.0.0.1:8790:8790" &&
  has "run -d --name ani-model --network none .*--restart on-failure:3 .* model.gguf -c 12288 -np 3 --swa-full" &&
  has "run -d --pod ani --name ani-api .*-v ani-memory:/memory:ro" && has "wait ani-api" &&
  ! has "$GOV" && ! has "ani-discovery .*discovery.py" && grep -q "ANI server: page and API on 127.0.0.1:8790" "$S/out" &&
  [ "$(count "pod rm -f ani")" -ge 2 ]; }
check "Server mode: labelled pod on loopback, model boxed with three slots, API and no chat window, no discovery, cleaned up after" srv_pod
srv_chat_same() { launch yes yes && has "pod create --name ani -p 127.0.0.1:8790:8790" && has "model.gguf -c 4096" &&
  ! has "label ani.server=1" && ! has "restart on-failure" && ! has "wait ani-api"; }
check "Chat mode is unchanged by server mode (loopback API, one slot, no label, no restart rule)" srv_chat_same
srv_bind() {  # task 9735f868: plain HTTP, so only loopback or this computer's OWN Tailscale address is ever published
  mkdir -p "$T/ownbin"; printf '#!/bin/sh\n[ "$1" = ip ] && echo 100.64.0.5\n' > "$T/ownbin/tailscale"; chmod +x "$T/ownbin/tailscale"
  server ANI_API_BIND=100.64.0.5 PATH="$T/ownbin:$T/lbin:$PATH" && has "pod create --name ani --label ani.server=1 -p 100.64.0.5:8790:8790" &&
  server ANI_API_BIND=100.64.0.6 PATH="$T/ownbin:$T/lbin:$PATH" && has "pod create --name ani --label ani.server=1 -p 127.0.0.1:8790:8790" &&
  grep -q "not this computer's own Tailscale address" "$S/out" &&
  server ANI_API_BIND=192.168.1.20 && has "pod create --name ani --label ani.server=1 -p 127.0.0.1:8790:8790" &&
  server ANI_API_BIND=0.0.0.0 && has "pod create --name ani --label ani.server=1 -p 127.0.0.1:8790:8790" &&
  server ANI_API_LAN=1 && has "pod create --name ani --label ani.server=1 -p 127.0.0.1:8790:8790" && grep -q "ANI_API_LAN is no longer used" "$S/out" &&
  ( export ANI_API_LAN=1; launch yes yes ) && has "pod create --name ani -p 127.0.0.1:8790:8790" && ! has "pod create --name ani -p 8790:8790" &&
  server ANI_API_BIND='0.0.0.0;x' && has "pod create --name ani --label ani.server=1 -p 127.0.0.1:8790:8790"; }
check "Server mode: ANI_API_BIND takes only loopback or this computer's own Tailscale address; the home network, a public address, ANI_API_LAN=1 and a non-address all fall back to loopback (chat mode too)" srv_bind
srv_auto() {  # auto: the host's Tailscale address only when an interface really holds it (stand-in tailscale and ip)
  mkdir -p "$T/tsbin"
  printf '#!/bin/sh\n[ "$1 $2" = "ip -4" ] && echo 100.64.0.9\n' > "$T/tsbin/tailscale"
  printf '#!/bin/sh\n[ -e "$S/tsif" ] && echo "    inet 100.64.0.9/32 scope global tailscale0"\nexit 0\n' > "$T/tsbin/ip"
  chmod +x "$T/tsbin/tailscale" "$T/tsbin/ip"
  : > "$S/tsif"; server ANI_API_BIND=auto PATH="$T/tsbin:$T/lbin:$PATH" && has "pod create .* -p 100.64.0.9:8790:8790" || return 1
  rm -f "$S/tsif"; server ANI_API_BIND=auto PATH="$T/tsbin:$T/lbin:$PATH" && has "pod create .* -p 127.0.0.1:8790:8790"; }
check "Server mode, auto: the Tailscale address when an interface holds it, loopback with userspace Tailscale" srv_auto
srv_fail() { server WAITRC=1; [ $? = 1 ]; }
srv_person() {  # task 763be999: the memory key stays with the person; the server keeps none on its disk
  rm -f "$S/calls" "$S/key" "$S/mem" "$S/out"; : > "$S/mem"
  env S="$S" PATH="$T/lbin:$PATH" IMAGE=img FILE=model.gguf VOLUME=ani-models MEMORY=ani-memory KEYNAME=ani-memory-key \
    ANI_NO_KEYRING=1 ANI_SERVER=1 ANI_KEY_MODE=person sh "$HERE/governor/run_pod.sh" </dev/null >"$S/out" 2>&1
  ! has "secret create" && ! has "age-keygen" && ! has "\-\-secret" && ! has "secret-tool" &&
  has "run -d --pod ani --name ani-api .*/run/ani-unlock:z -e ANI_KEY_MODE=person -e ANI_KEY_FILE=/run/ani-unlock/key" &&
  grep -q "memory is locked until your own device opens it" "$S/out" || return 1
  : > "$S/key"; server ANI_KEY_MODE=person && has "\-\-secret ani-memory-key" && grep -q "ani-server key move" "$S/out"; }
check "Server mode keeps the memory key with the person: none made or stored on the server, the API gets a RAM folder to unlock into; an earlier key in Podman's store still works, with a warning" srv_person
check "Server mode: an API that stopped with an error ends the service with that error (systemd starts it again)" srv_fail
srv_guard() { : > "$S/serverpod"; launch yes yes; rc=$?; rm -f "$S/serverpod"
  [ "$rc" = 1 ] && grep -q "running as a server" "$S/out" && ! has "pod rm" && ! has "pod create"; }
check "A chat started while the server runs changes nothing and says how to stop the server" srv_guard
srv_perm() { P="$HERE/governor/permissions.sh"
  grep -q 'ani.server' "$P" && grep -q 'podman stop -t 3 "$POD-api"' "$P"; }
check "ani-permissions restarts a running server with the new settings" srv_perm
srv_root() { out=$(HOME="$T/home" PATH="$T/bin:$PATH" ANI_TEST_UID=0 ANI_TEST_UNAME_S=Linux sh "$HERE/server.sh" 2>&1); rc=$?
  [ "$rc" = 3 ] && printf '%s' "$out" | grep -q "logged in as root" && printf '%s' "$out" | grep -q "Nothing was changed" &&
  [ -z "$(ls -A "$T/home")" ]; }
check "Server installer run as root: friendly message, nothing changed" srv_root
srv_mac() { out=$(HOME="$T/home" PATH="$T/bin:$PATH" ANI_TEST_UNAME_S=Darwin sh "$HERE/server.sh" 2>&1); rc=$?
  [ "$rc" = 3 ] && printf '%s' "$out" | grep -q "Linux servers" && [ -z "$(ls -A "$T/home")" ]; }
check "Server installer on a Mac: friendly message, nothing changed" srv_mac
H4="$T/home4"
srv_install() {  # srv_install <memory kB> <install args...> : server.sh against the stand-in podman; HOME and DEST are $H4
  rm -rf "$H4"; mkdir -p "$H4"; rm -f "$S/calls"; m=$1; shift
  HOME="$H4" S="$S" PATH="$T/lbin:$T/bin:$PATH" ANI_TEST_DEST="$H4" ANI_TEST_UNAME_S=Linux ANI_TEST_UNAME_M=aarch64 ANI_TEST_UID=1000 \
    ANI_TEST_MEM_KB=$m ANI_TEST_DISK_KB=$DISK ANI_TEST_BOARD= sh "$HERE/server.sh" "$@" < /dev/null > "$S/out" 2>&1
}
srv_files() { srv_install $BIG || return 1
  A="$H4/.local/bin/ani-server"; U="$H4/.config/systemd/user/ani.service"
  [ -x "$A" ] && sh -n "$A" && grep -q "^IMAGE='.*FILE='gemma-3n-E2B" "$A" && grep -q "^GOV_IMAGE=.*GOVDIR='$H4/.local/share/ani/governor'" "$A" &&
  grep -q 'ANI_SERVER=1 ANI_NO_KEYRING=1 ANI_KEY_MODE=person ANI_API_BIND="${ANI_API_BIND:-auto}"' "$A" && ! grep -q ANI_MODEL_MEMORY "$A" &&
  [ -f "$H4/.config/ani/key-with-person" ] && grep -q 'server_key.sh' "$A" &&
  grep -q 'exec sh "$GOVDIR/run_pod.sh"' "$A" && grep -q "^SELF='$A'; CHAT='$H4/.local/bin/ani-chat'$" "$A" &&
  grep -q 'sh "$GOVDIR/server_upgrade.sh" start "$SELF" "$CHAT"' "$A" && grep -q 'sh "$P/server_upgrade.sh" trial "$SELF" "$CHAT"' "$A" &&
  [ -f "$H4/.local/share/ani/governor/server_upgrade.sh" ] && grep -q "^ExecStart=$A$" "$U" && grep -q "^WantedBy=default.target$" "$U" &&
  ! grep -q "^User=\|sudo" "$U"; }
check "Server install: ani-server carries this install's settings, keeps the memory key with the person, the unit is the user's own (no root)" srv_files
srv_caps() { srv_install 6000000 && grep -q 'ANI_MODEL_MEMORY:-3500m' "$H4/.local/bin/ani-server" &&
  srv_install 3900000 && grep -q "FILE='gemma-3-1b" "$H4/.local/bin/ani-server" && grep -q 'ANI_MODEL_MEMORY:-2g' "$H4/.local/bin/ani-server"; }
check "Server install: a 6 GB server caps the model at 3500m; a 4 GB server gets the small model capped at 2g" srv_caps
srv_small() { srv_install 2000000; [ $? = 3 ] && grep -q "Nothing was changed" "$S/out" && [ -z "$(ls -A "$H4")" ]; }
check "Server install on a server that is too small: the installer's own message, nothing changed" srv_small
srv_uninstall() { U="$HERE/uninstall.sh"
  grep -q 'systemctl --user disable --now ani.service' "$U" && grep -q 'rm -f "$HOME/.local/bin/ani-server"' "$U" && grep -q 'left="$left service"' "$U"; }
check "Uninstall stops and removes the service and ani-server" srv_uninstall
srv_doc() { D="$HERE/SERVER.md"; L='archive/refs/heads/main.tar.gz | tar xz && sh ani-main/ANI_Linux/support/server.sh'
  grep -q "$L" "$D" && grep -q "$L" README.md && grep -q "ani-pair" "$D" && grep -q "ssh -L 8790:127.0.0.1:8790" "$D" && grep -q -i "tailscale" "$D"; }
check "The server guide and the README give the same one-line install, pairing, and both ways in" srv_doc
no_passphrase() { ! grep -r -i -q "passphrase" ANI_Linux ANI_Mac ANI_Windows; }
check "Nobody is asked for a passphrase" no_passphrase
if command -v python3 >/dev/null 2>&1; then
  CASE="ANI's memory: file format, the three start-up cases, no wipe (test_memory.py)"
  if python3 "$ROOT/.github/tests/test_memory.py" > "$T/mem.out" 2>&1; then PASS=$((PASS+1)); echo "ok   $CASE ($(tail -n 1 "$T/mem.out"))"
  else FAIL=$((FAIL+1)); echo "FAIL $CASE"; sed 's/^/    /' "$T/mem.out"; fi
fi

echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
