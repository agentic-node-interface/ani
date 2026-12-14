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
# never run: internet=on|off, files=on|off, folder=/absolute/path. run_pod.sh reads it at every start.
# If the chat is open when something changes, this tool stops the chat's governor and run_pod.sh starts ANI again
# with the new settings. ANI's memory is not touched.
CONF=${ANI_PERMISSIONS_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/ani/permissions}
POD=${POD:-ani}
NAMES="internet files computer"

get() { sed -n "s/^$1=//p" "$CONF" 2>/dev/null | tail -n 1; }
folders() { sed -n 's/^folder=//p' "$CONF" 2>/dev/null; }
# write INTERNET FILES, then the folder lines from stdin
write() {
  mkdir -p "$(dirname "$CONF")" || exit 1
  { echo "# ANI permissions. Change them with: ani-permissions"
    echo "internet=$1"; echo "files=$2"; sed 's/^/folder=/'; } > "$CONF.new" && mv "$CONF.new" "$CONF"
}
internet() { v=$(get internet); [ "$v" = off ] && echo off || echo on; }
files() { [ "$(get files)" = on ] && [ -n "$(folders)" ] && echo on || echo off; }
line() { echo "[permissions: internet=$(internet) files=$(files) computer=off]"; }

show() {
  line
  if [ "$(files)" = on ]; then echo "Folders ANI may read:"; folders | sed 's/^/  /'; fi
}

restart() {
  if podman container exists "$POD-governor" 2>/dev/null; then
    echo "ANI is open: restarting it with the new permissions."
    podman stop -t 3 "$POD-governor" >/dev/null 2>&1
  fi
}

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
show
restart
exit 0
