#!/bin/sh
# ANI permissions tool. Runs OUTSIDE the pod, by the person, never by ANI. Install puts it in place as the
# `ani-permissions` program.
#
#   ani-permissions show                    what ANI is allowed to do, and which folders it may read
#   ani-permissions allow internet          ANI may use the internet (the default)
#   ani-permissions revoke internet         ANI may not use the internet
#   ani-permissions allow files FOLDER      ANI may read FOLDER (read-only); give it once per folder
#   ani-permissions revoke files [FOLDER]   take one folder back, or all of them
#
# The settings file (ANI_PERMISSIONS_FILE, default ~/.config/ani/permissions) holds plain lines, read as text and
# never run (never sourced, never eval'd): internet=on|off, files=on|off, folder=/absolute/path. Those three keys are
# the whole list. Any other line (another key, a value that is not on/off, a folder that is not an absolute path or has
# a colon or comma in it) is ignored and named on stderr; the next change rewrites the file without it.
# The file is written with mode 0600. Found readable or writable by others, it is set back to 0600 and that is said
# on stderr (SECURITY-LAYER-V1.md part 2). run_pod.sh reads it at every start, through this tool.
# If the chat is open when something changes, this tool stops the chat's governor and run_pod.sh starts ANI again
# with the new settings. ANI's memory is not touched.
CONF=${ANI_PERMISSIONS_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/ani/permissions}
POD=${POD:-ani}
NAMES="internet files computer"

say() { echo "ani-permissions: $*" >&2; }
# The file is the person's alone: 0600. A looser mode (someone else could read or change what ANI may do) is fixed.
secure() {
  [ -f "$CONF" ] || return 0
  case "$(ls -ld "$CONF" 2>/dev/null)" in
    -rw-------*|-r--------*) ;;
    *) if chmod 600 "$CONF" 2>/dev/null; then say "$CONF could be read or changed by others; it is now private (0600)."
       else say "WARNING: $CONF can be read or changed by others, and its mode could not be fixed. Run: chmod 600 $CONF"; fi ;;
  esac
}
# The settings that count: known keys with good values, as key=value lines. Text only; nothing in the file is run.
parse() {
  [ -f "$CONF" ] || return 0
  n=0
  while IFS= read -r l || [ -n "$l" ]; do
    n=$((n+1))
    case "$l" in ''|'#'*) continue ;; esac
    case "$l" in
      internet=on|internet=off|files=on|files=off) echo "$l" ;;
      folder=/|folder=*[:,]*) say "ignored line $n of $CONF: ANI can't be given that folder." ;;
      folder=/*) echo "$l" ;;
      *) say "ignored line $n of $CONF: not a setting (the settings are internet=on|off, files=on|off, folder=/path)." ;;
    esac
  done < "$CONF"
}
load() { secure; SETTINGS=$(parse); }
get() { printf '%s\n' "$SETTINGS" | sed -n "s/^$1=//p" | tail -n 1; }
folders() { printf '%s\n' "$SETTINGS" | sed -n 's/^folder=//p'; }
# write INTERNET FILES, then the folder lines from stdin. Private from the start (umask 077): the file is 0600.
write() {
  (umask 077; mkdir -p "$(dirname "$CONF")") || exit 1
  { echo "# ANI permissions. Change them with: ani-permissions"
    echo "internet=$1"; echo "files=$2"; sed 's/^/folder=/'; } | (umask 077; cat > "$CONF.new") &&
    chmod 600 "$CONF.new" && mv "$CONF.new" "$CONF"
}
internet() { v=$(get internet); [ "$v" = off ] && echo off || echo on; }
files() { [ "$(get files)" = on ] && [ -n "$(folders)" ] && echo on || echo off; }
line() { echo "[permissions: internet=$(internet) files=$(files) computer=off]"; }

# The box ANI's model runs in (SECURITY-LAYER-V1.md part 1), so the person sees the box and not only the grants.
# Read from the running model container when ANI is open; otherwise what run_pod.sh sets (--network none, --read-only,
# --cap-drop=all, --user 65534; tests/test_permissions.py checks run_pod.sh still sets each one).
# No podman, or no running model: the configured text. This never fails.
BOXED="no network, read-only, no capabilities, not root"
containment() {
  live=""
  if command -v podman >/dev/null 2>&1; then
    live=$(podman inspect --format '{{.State.Running}}|{{.HostConfig.NetworkMode}}|{{.HostConfig.ReadonlyRootfs}}|{{.EffectiveCaps}}|{{.Config.User}}' \
      "$POD-model" 2>/dev/null | head -n 1)
  fi
  case "$live" in
    'true|'*'|'*'|'*'|'*) ;;
    *) echo "Containment: model: $BOXED (as run_pod.sh sets it; ANI is not open now)"; return 0 ;;
  esac
  IFS='|' read -r _ net ro caps user <<END
$live
END
  if [ "$net" = none ]; then s="no network"; else s="NETWORK: $net"; fi
  if [ "$ro" = true ]; then s="$s, read-only"; else s="$s, WRITABLE"; fi
  case "$caps" in ''|'[]'|'<nil>'|'<no value>') s="$s, no capabilities" ;; *) s="$s, HAS CAPABILITIES" ;; esac
  case "$user" in ''|0|0:*|root|root:*) s="$s, ROOT" ;; *) s="$s, not root" ;; esac
  echo "Containment: model: $s (checked on the open ANI)"
}

show() {
  line
  if [ "$(files)" = on ]; then echo "Folders ANI may read:"; folders | sed 's/^/  /'; fi
  containment
}

restart() {
  if podman container exists "$POD-governor" 2>/dev/null; then
    echo "ANI is open: restarting it with the new permissions."
    podman stop -t 3 "$POD-governor" >/dev/null 2>&1
  fi
}

load
case "${1:-show}" in
  show) show; exit 0 ;;
  settings) echo "internet=$(internet) files=$(files)"; exit 0 ;;          # for run_pod.sh
  folders) [ "$(files)" = on ] && folders; exit 0 ;;                       # for run_pod.sh
  allow|revoke) ;;
  *) echo "Use: ani-permissions show | allow internet | revoke internet | allow files FOLDER | revoke files [FOLDER]"
     exit 2 ;;
esac
act=$1; what=${2:-}; arg=${3:-}

case "$act $what" in
  "allow internet") folders | write on "$(files)" ;;
  "revoke internet") folders | write off "$(files)" ;;
  "allow files")
    [ -n "$arg" ] || { echo "Name the folder, for example: ani-permissions allow files ~/Documents"; exit 2; }
    dir=$(cd "$arg" 2>/dev/null && pwd -P) || { echo "There is no folder called $arg."; exit 1; }
    case "$dir" in
      *[:,]*|*"
"*) echo "ANI can't use a folder whose name has a colon or a comma in it."; exit 1 ;;
    esac
    if [ "$dir" = / ]; then echo "ANI can't be given the whole computer. Name a folder instead."; exit 1; fi
    if [ "$dir" = "$(cd "$HOME" && pwd -P)" ]; then
      echo "That is your whole home folder, with everything in it."
      printf "Type yes to let ANI read all of it: "
      read -r sure || sure=""
      [ "$sure" = yes ] || { echo "Nothing was changed."; exit 1; }
    fi
    { folders | grep -vxF "$dir"; echo "$dir"; } | write "$(internet)" on
    echo "ANI may now read $dir (it can't change anything in it)." ;;
  "revoke files")
    if [ -n "$arg" ]; then
      dir=$(cd "$arg" 2>/dev/null && pwd -P) || dir=$arg
      folders | grep -qxF "$dir" || { echo "ANI was not allowed to read $arg."; exit 1; }
      left=$(folders | grep -vxF "$dir")
      if [ -n "$left" ]; then echo "$left" | write "$(internet)" on; else write "$(internet)" off < /dev/null; fi
    else
      write "$(internet)" off < /dev/null
    fi ;;
  "allow computer") echo "This version of ANI can't do things on your computer, so there is nothing to allow."; exit 1 ;;
  "revoke computer") echo "ANI can't do things on your computer. It is already off." ; show; exit 0 ;;
  *) echo "ANI has no permission called '$what'. The permissions are: $NAMES"; exit 2 ;;
esac
load
show
restart
exit 0
