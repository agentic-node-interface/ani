#!/bin/sh
# The computer's side of a model server restart (task 6e92c5f1; modelrestart.py is the governor's side).
#
# The model server runs in a box of its own, outside the governor's pod (run_pod.sh, "$POD-model"), so the governor
# cannot restart it. When the cause checks find the model server not answering (and it is not just loading), the
# governor leaves one line in its "out" folder: a request with a random id. This watcher sees it, removes it,
# restarts the model's box and leaves the id and the result in the "in" folder, which the governor can only read.
#
#   sh model_restart.sh watch      POD, MODELCTL_IN and MODELCTL_OUT set by run_pod.sh; stops when killed
#
# The most the governor can cause from here is a restart of the model server, at most once every MIN_GAP seconds.
# The request is read only as a plain file (never through a link) and only as 16 to 32 hex digits; anything else is
# removed and refused, so nothing the governor plants in "out" makes this script read or write another file.
MIN_GAP=${ANI_MODEL_RESTART_GAP:-60}
POLL=${ANI_MODEL_RESTART_POLL:-1}

now() { date +%s; }

answer() {   # id, result: written whole, then moved into place, so the governor never reads half a line
  printf '%s %s\n' "$1" "$2" > "$MODELCTL_IN/.done" && mv -f "$MODELCTL_IN/.done" "$MODELCTL_IN/done"
}

watch() {
  [ -n "$POD" ] && [ -d "$MODELCTL_IN" ] && [ -d "$MODELCTL_OUT" ] || exit 1
  last=0
  while :; do
    req="$MODELCTL_OUT/request"
    if [ -e "$req" ] || [ -L "$req" ]; then
      id=""
      [ -f "$req" ] && [ ! -L "$req" ] && id=$(head -c 64 "$req" | head -n 1)
      rm -f "$req"
      case "$id" in
        ''|*[!0-9a-f]*) id="" ;;
        *) [ ${#id} -ge 16 ] && [ ${#id} -le 32 ] || id="" ;;
      esac
      if [ -n "$id" ]; then
        t=$(now)
        if [ $((t - last)) -lt "$MIN_GAP" ]; then
          answer "$id" "too-soon"
        else
          last=$t
          podman restart -t 5 "$POD-model" >/dev/null 2>&1
          answer "$id" "rc=$?"
        fi
      fi
    fi
    sleep "$POLL"
  done
}

case "$1" in
  watch) watch ;;
  *) echo "usage: model_restart.sh watch" >&2; exit 2 ;;
esac
