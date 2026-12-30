#!/bin/sh
# ANI permissions tool. Runs OUTSIDE the pod, by the person, never by ANI. Install puts it in place as the
# `ani-permissions` program.
#
#   ani-permissions show                    what ANI is allowed to do, which folders it may read, and its box
#   ani-permissions allow internet          ANI may use the internet (off until the person allows it)
#   ani-permissions revoke internet         ANI may not use the internet; also takes back any internet permission
#                                           the person gave ANI in the chat (once / standing, grants.py)
#   ani-permissions allow voice             ANI may hear and speak (off until the person allows it)
#   ani-permissions revoke voice            ANI may not hear or speak
#   ani-permissions allow upgrades          ANI may install its own signed new versions without asking, and restart
#                                           itself to use them (off: it asks each time). Also set in the chat: "always"
#   ani-permissions revoke upgrades         ANI asks before every upgrade
#   ani-permissions allow files FOLDER      ANI may read FOLDER (read-only); give it once per folder
#   ani-permissions revoke files [FOLDER]   take one folder back, or all of them
#
# The settings file (ANI_PERMISSIONS_FILE, default ~/.config/ani/permissions) is plain key=value text, read line by
# line and never run. Only these keys count (SECURITY-LAYER-V1.md part 2):
#   internet=on|off   files=on|off   voice=on|off   upgrades=on|off   folder=/absolute/path (one line per folder)
# Anything else (another key, a bad value, a line with no "=") is ignored and written to permissions.log next to
# the file. The file must be the person's own and mode 0600: a wider mode is set back to 0600 (and logged); a file
# owned by someone else is not read at all (everything off, logged). Everything is OFF by default (Phil, 2026-12-18).
# run_pod.sh reads the settings at every start. If the chat is open when something changes, this tool stops the
# chat's governor and run_pod.sh starts ANI again with the new settings. ANI's memory is not touched.
HERE=$(cd "$(dirname "$0")" && pwd)
CONF=${ANI_PERMISSIONS_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/ani/permissions}
LOG=${ANI_PERMISSIONS_LOG:-$(dirname "$CONF")/permissions.log}
POD=${POD:-ani}
MEMORY=${MEMORY:-ani-memory}
NAMES="internet files voice upgrades computer"

log() {
  msg=$(printf '%s' "$1" | tr -cd '[:print:]' | cut -c1-160)
  mkdir -p "$(dirname "$LOG")" 2>/dev/null && printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$msg" >> "$LOG" 2>/dev/null
  echo "ani-permissions: $msg" >&2
}

# Read the settings file into INTERNET FILES VOICE FOLDERS. Text only: nothing in it is ever run.
INTERNET=off; FILES=off; VOICE=off; UPGRADES=off; FOLDERS=""
load() {
  [ -e "$CONF" ] || return 0
  if [ ! -f "$CONF" ] || [ ! -O "$CONF" ]; then
    log "$CONF is not a file you own: ignored, everything stays off"; return 0
  fi
  mode=$(stat -c %a "$CONF" 2>/dev/null || stat -f %Lp "$CONF" 2>/dev/null)
  if [ "$mode" != 600 ]; then
    chmod 600 "$CONF" && log "$CONF had mode $mode; set to 600"
  fi
  n=0
  while IFS= read -r l || [ -n "$l" ]; do
    n=$((n+1))
    case "$l" in ''|'#'*) continue ;; *=*) ;; *) log "line $n: not key=value, ignored"; continue ;; esac
    k=${l%%=*}; v=${l#*=}
    case "$k" in
      internet|files|voice|upgrades)
        case "$v" in on|off) ;; *) log "line $n: $k must be on or off, ignored"; continue ;; esac
        case "$k" in internet) INTERNET=$v ;; files) FILES=$v ;; voice) VOICE=$v ;; upgrades) UPGRADES=$v ;; esac ;;
      folder)
        case "$v" in
          /*[:,]*|/*"$(printf '\t')"*) log "line $n: folder name with a colon, comma or tab, ignored" ;;
          /*) FOLDERS="$FOLDERS$v
" ;;
          *) log "line $n: folder must be an absolute path, ignored" ;;
        esac ;;
      *) log "line $n: unknown key '$(printf '%s' "$k" | cut -c1-40)', ignored" ;;
    esac
  done < "$CONF"
}
load

folders() { printf '%s' "$FOLDERS" | awk 'NF && !seen[$0]++'; }
# write the current INTERNET FILES VOICE, then the folder lines from stdin. Always mode 0600.
write() {
  (umask 077; mkdir -p "$(dirname "$CONF")") || exit 1
  ( umask 077
    { echo "# ANI permissions. Change them with: ani-permissions"
      echo "internet=$INTERNET"; echo "files=$FILES"; echo "voice=$VOICE"; echo "upgrades=$UPGRADES"; sed '/^$/d; s/^/folder=/'; } > "$CONF.new" ) &&
    chmod 600 "$CONF.new" && mv "$CONF.new" "$CONF"
}
files() { [ "$FILES" = on ] && [ -n "$(folders)" ] && echo on || echo off; }
line() { echo "[permissions: internet=$INTERNET files=$(files) computer=off]"; }

# The model's box (part 1), from the running model container if ANI is open, else from run_pod.sh's own settings
# (what the next start will use). Never a fixed string: a box that is not closed is shown as not closed.
containment() {
  st=$(podman inspect -f '{{.State.Running}}|{{.HostConfig.NetworkMode}}|{{.HostConfig.ReadonlyRootfs}}|{{len .EffectiveCaps}}|{{.HostConfig.SecurityOpt}}|{{.Config.User}}' "$POD-model" 2>/dev/null)
  case "$st" in
    true\|*)
      where="ANI is open; read from the running model container"
      IFS='|' read -r _ net ro caps sec user <<EOF
$st
EOF
      case "$ro" in true) ro=1 ;; *) ro=0 ;; esac
      case "$sec" in *no-new-privileges*) nnp=1 ;; *) nnp=0 ;; esac ;;
    *)
      where="ANI is not open; what its next start uses"
      box=$(ANI_PRINT_BOX=1 sh "$HERE/run_pod.sh" 2>/dev/null)
      case "$box" in net=*) ;; *) echo "Containment: unknown (run_pod.sh not found next to this tool)"; return ;; esac
      net=; ro=; caps=; nnp=; user=
      for kv in $box; do
        case "$kv" in net=*) net=${kv#net=} ;; ro=*) ro=${kv#ro=} ;; caps=*) caps=${kv#caps=} ;;
          nnp=*) nnp=${kv#nnp=} ;; user=*) user=${kv#user=} ;; esac
      done ;;
  esac
  [ "$net" = none ] && n="no network" || n="HAS NETWORK ($net)"
  [ "$ro" = 1 ] && r="read-only" || r="WRITABLE"
  [ "$caps" = 0 ] && c="no capabilities" || c="HAS CAPABILITIES ($caps)"
  [ "$nnp" = 1 ] && p="no new privileges" || p="CAN GAIN PRIVILEGES"
  case "${user%%:*}" in ''|0|root) u="RUNS AS ROOT" ;; *) u="not root" ;; esac
  echo "Containment ($where):"
  echo "  model: $n, $r, $c, $p, $u"
}

# Internet permission given in the chat (grants.py) is kept in ANI's memory volume, per person. This tool only
# reads it (show) and removes it (revoke internet): it is never run and never written from here.
grants_file() {
  mp=$(podman volume inspect --format '{{.Mountpoint}}' "$MEMORY" 2>/dev/null)
  case "$mp" in /*) echo "$mp/internet-grants.json" ;; esac
}
chat_standing() {
  g=$(grants_file); [ -n "$g" ] || return 1
  podman unshare cat "$g" 2>/dev/null | grep -q '"internet": *"standing"'
}
clear_chat_grants() {
  g=$(grants_file); [ -n "$g" ] || return 0
  podman unshare rm -f "$g" 2>/dev/null || log "could not remove the internet permission given in the chat ($g)"
}

# The first line says what holds now. A standing permission given in the chat turns the internet on even where this
# computer's own setting is off, so "internet=off" above "standing permission" read as off (Phil 2026-12-29 15:00:
# "It says the internet was off, but I thought we had already given it permission.", task fbc976ad).
show() {
  if [ "$INTERNET" = off ] && chat_standing; then
    echo "[permissions: internet=on files=$(files) computer=off]"
    echo "internet: on, by standing permission in the chat (take it back: ani-permissions revoke internet)"
  else
    line
  fi
  echo "voice (hear and speak): $VOICE"
  echo "upgrades without asking (signed versions only): $UPGRADES"
  if [ "$(files)" = on ]; then echo "Folders ANI may read:"; folders | sed 's/^/  /'; fi
  containment
}

restart() {
  if podman container exists "$POD-governor" 2>/dev/null; then
    echo "ANI is open: restarting it with the new permissions."
    podman stop -t 3 "$POD-governor" >/dev/null 2>&1
  elif [ "$(podman pod inspect --format '{{index .Labels "ani.server"}}' "$POD" 2>/dev/null)" = 1 ]; then
    # Server mode (SERVER.md): no chat window; stopping the API makes run_pod.sh start ANI again the same way.
    echo "ANI is running as a server: restarting it with the new permissions."
    podman stop -t 3 "$POD-api" >/dev/null 2>&1
  fi
}

case "${1:-show}" in
  show) show; exit 0 ;;
  settings) echo "internet=$INTERNET files=$(files)"; exit 0 ;;          # for run_pod.sh
  folders) [ "$(files)" = on ] && folders; exit 0 ;;                       # for run_pod.sh
  upgrades) echo "$UPGRADES"; exit 0 ;;                                    # for upgrade.sh
  voice) echo "$VOICE"; exit 0 ;;                                          # for the launcher (voice is not built yet)
  allow|revoke) ;;
  *) echo "Use: ani-permissions show | allow internet | revoke internet | allow voice | revoke voice | allow upgrades | revoke upgrades | allow files FOLDER | revoke files [FOLDER]"
     exit 2 ;;
esac
act=$1; what=${2:-}; arg=${3:-}

case "$act $what" in
  "allow internet") INTERNET=on; FILES=$(files); folders | write ;;
  "revoke internet") INTERNET=off; FILES=$(files); folders | write; clear_chat_grants ;;
  "allow voice") VOICE=on; FILES=$(files); folders | write ;;
  "revoke voice") VOICE=off; FILES=$(files); folders | write ;;
  "allow upgrades") UPGRADES=on; FILES=$(files); folders | write ;;
  "revoke upgrades") UPGRADES=off; FILES=$(files); folders | write ;;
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
    FILES=on; { folders | grep -vxF "$dir"; echo "$dir"; } | write
    echo "ANI may now read $dir (it can't change anything in it)." ;;
  "revoke files")
    if [ -n "$arg" ]; then
      dir=$(cd "$arg" 2>/dev/null && pwd -P) || dir=$arg
      folders | grep -qxF "$dir" || { echo "ANI was not allowed to read $arg."; exit 1; }
      left=$(folders | grep -vxF "$dir")
      if [ -n "$left" ]; then FILES=on; echo "$left" | write; else FILES=off; write < /dev/null; fi
    else
      FILES=off; write < /dev/null
    fi ;;
  "allow computer") echo "This version of ANI can't do things on your computer, so there is nothing to allow."; exit 1 ;;
  "revoke computer") echo "ANI can't do things on your computer. It is already off." ; show; exit 0 ;;
  *) echo "ANI has no permission called '$what'. The permissions are: $NAMES"; exit 2 ;;
esac
load_after_write() { INTERNET=off; FILES=off; VOICE=off; UPGRADES=off; FOLDERS=""; load; }
load_after_write
show
[ "$what" = upgrades ] || restart      # read by upgrade.sh each time it looks: no restart needed
exit 0
