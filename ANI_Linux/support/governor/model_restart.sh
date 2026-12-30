#!/bin/sh
# The computer's side of a model server restart (task 6e92c5f1; modelrestart.py is the governor's side).
#
# The model server runs in a box of its own, outside the governor's pod (run_pod.sh, "$POD-model"), so the governor
# cannot restart it. When the cause checks find the model server not answering (and it is not just loading), the
# governor leaves an empty file in its "out" folder whose NAME carries a random id: request.<id>. This watcher sees
# it, removes it,
# restarts the model's box and leaves the id and the result in the "in" folder, which the governor can only read.
#
#   sh model_restart.sh watch      POD, MODELCTL_IN and MODELCTL_OUT set by run_pod.sh; stops when killed
#
# The most the governor can cause from here is a restart of the model server, at most once every MIN_GAP seconds.
# The id is taken from the file's name only, never from what is in it (gonk/trailblazer review of 99f1e06: a check
# for a plain file, then a read, leaves a moment in which the governor can swap in a link to any host file). A name
# that is not request.<16 to 32 hex digits> is removed and refused, so nothing planted in "out" is ever read.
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
    for req in "$MODELCTL_OUT"/request*; do
      [ -e "$req" ] || [ -L "$req" ] || continue        # no match: the pattern itself
      id=${req##*/}
      if [ -L "$req" ] || [ ! -f "$req" ]; then    # not a plain file (a folder, a link, a fifo): removed, never honoured,
        rm -f "$req" 2>/dev/null || rmdir "$req" 2>/dev/null   # else a folder that survives rm -f is acted on every MIN_GAP
        continue
      fi
      rm -f "$req" 2>/dev/null || continue           # swapped for a folder after the check: not honoured
      case "$id" in
        request.*) id=${id#request.} ;;
        *) id="" ;;
      esac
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
          # A paused box cannot be restarted (Podman: "container state improper", live run 12-30): unpause it first.
          podman restart -t 5 "$POD-model" >/dev/null 2>&1 ||
            { podman unpause "$POD-model" >/dev/null 2>&1; podman restart -t 5 "$POD-model" >/dev/null 2>&1; }
          answer "$id" "rc=$?"
        fi
      fi
    done
    sleep "$POLL"
  done
}

case "$1" in
  watch) watch ;;
  *) echo "usage: model_restart.sh watch" >&2; exit 2 ;;
esac
