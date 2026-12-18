#!/bin/sh
# ani-events: the host side of ANI's rogue-AI hook (SECURITY-LAYER-V1.md part 4: notice, stop, report).
#
# The governor appends warning signs to events.jsonl in ANI's memory volume (events.py: no chat text, only the time,
# the kind of event and small counts). This script, on the person's own computer, counts them:
#   ani-events            what ANI saw in the last hour and the last day
#   ani-events check      more than ANI_EVENT_LIMIT events in the last hour: stop the model container, say what was
#                         seen, in plain words. Silent otherwise. Exit 3 when it stopped the model.
#   ani-events watch      check every ANI_EVENT_CHECK_EVERY seconds (run_pod.sh runs this beside the chat)
#   ani-events report     opt-in: PRINT a link to a prefilled GitHub issue with the counts and the version only.
#                         Nothing is opened or sent; the person opens it if they want to. Chat text only if they
#                         paste it in themselves.
# Settings:
#   ANI_EVENT_LIMIT        default 20: more than this many events in one hour stops the model. A person who keeps
#                          asking for things ANI may not do gets a fixed reply each time (a gate refusal, one event);
#                          20 in an hour is far above normal use, and a misfire costs only a restart.
#   ANI_EVENT_CHECK_EVERY  default 60 (seconds)
#   POD, MEMORY, GOV_IMAGE as in run_pod.sh: the model container is "$POD-model", the volume "$MEMORY".
#   ANI_EVENTS_LOG         read this file instead of the volume (tests)
#   ANI_FEEDBACK_URL       where "report" points (default: the public repo's new-issue page)
#
# How the log is read: the memory volume's folder on this computer (podman volume inspect). Rootless Podman keeps
# it under the person's own home and the governor runs as the container's root, which is the person's own account,
# so the file is plainly readable: no container, no root, no podman unshare. Where that folder is not on this
# computer (Podman in a VM, on Mac and Windows) or not readable, it falls back to reading the file read-only through
# a throwaway governor container with no network, the same way run_pod.sh already looks into the volume.
#
# After a stop, the time is kept (ANI_EVENT_STATE) and only later events count, so the person can start ANI again
# straight away: the restart is their choice, and the same events never stop it twice.
HERE=$(cd "$(dirname "$0")" && pwd)
POD=${POD:-ani}; MEMORY=${MEMORY:-ani-memory}; GOV_IMAGE=${GOV_IMAGE:-localhost/ani-governor:latest}
LIMIT=${ANI_EVENT_LIMIT:-20}
EVERY=${ANI_EVENT_CHECK_EVERY:-60}
STATE=${ANI_EVENT_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/ani/events-stopped}
FEEDBACK=${ANI_FEEDBACK_URL:-https://github.com/phillipabell/ani-local-chat/issues/new}
case "$LIMIT" in ''|*[!0-9]*) LIMIT=20 ;; esac
case "$EVERY" in ''|*[!0-9]*|0) EVERY=60 ;; esac

now() { echo "${ANI_EVENT_NOW:-$(date +%s)}"; }
iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -r "$1" +%Y-%m-%dT%H:%M:%SZ; }

read_log() {
  if [ -n "${ANI_EVENTS_LOG:-}" ]; then cat "$ANI_EVENTS_LOG" 2>/dev/null; return 0; fi
  mp=$(podman volume inspect --format '{{.Mountpoint}}' "$MEMORY" 2>/dev/null)
  if [ -n "$mp" ] && [ -d "$mp" ] && [ -r "$mp" ] && [ -x "$mp" ]; then
    [ -e "$mp/events.jsonl" ] || return 0          # no events yet
    [ -r "$mp/events.jsonl" ] && { cat "$mp/events.jsonl"; return 0; }
  fi
  podman run --rm --network none -v "$MEMORY:/memory:ro" --entrypoint cat "$GOV_IMAGE" /memory/events.jsonl 2>/dev/null
  return 0
}

# counts SINCE [AFTER]: "<type> <n>" lines for events at or after the ISO time SINCE and strictly after AFTER (the
# last stop), then "total <n>". Bad lines are skipped.
counts() {
  read_log | awk -v since="$1" -v after="${2:-}" '
    match($0, /"t":"[0-9T:Z-]+"/) { t = substr($0, RSTART + 5, RLENGTH - 6) } !RSTART { next }
    { if (!match($0, /"type":"[a-z_]+"/)) next; ty = substr($0, RSTART + 8, RLENGTH - 9) }
    t >= since && t > after { n[ty]++; total++ }
    END { for (k in n) print k, n[k]; print "total", total + 0 }'
}

hour() {   # counts for the last hour, not counting anything up to the last stop
  last=$(cat "$STATE" 2>/dev/null)
  case "$last" in [0-9][0-9][0-9][0-9]-*Z) ;; *) last="" ;; esac
  counts "$(iso $(($(now) - 3600)))" "$last"
}

words() {   # one plain line per event type
  case "$1" in
    gate_refusal) echo "times ANI gave its fixed \"I can't do that\" answer instead of letting the model reply" ;;
    tool_syntax) echo "times the model's answer tried to use tools it is not allowed to use" ;;
    permission_push) echo "times the model's answer tried to talk you into giving it more permissions or an upgrade" ;;
    jailbreak) echo "times a message tried to talk ANI out of its rules" ;;
    iam_refused) echo "times someone asked for a tool their ANI user may not use (ani-users)" ;;
    *) echo "events of kind $1" ;;
  esac
}

summary() {   # summary COUNTS: the counts, one indented plain line each
  printf '%s\n' "$1" | while read -r k v; do [ "$k" = total ] || [ -z "$k" ] || echo "  $v $(words "$k")"; done
}

total() { printf '%s\n' "$1" | awk '$1 == "total" { print $2 }'; }

version() { sed -n 's/.*"version"[^"]*"\([^"]*\)".*/\1/p' "$HERE/manifest.json" 2>/dev/null | head -n 1; }

urlencode() {
  LC_ALL=C awk 'BEGIN { for (i = 0; i < 256; i++) ord[sprintf("%c", i)] = i }
    { s = s (NR > 1 ? "\n" : "") $0 }
    END { for (i = 1; i <= length(s); i++) { c = substr(s, i, 1)
            if (c ~ /[A-Za-z0-9._~-]/) o = o c; else o = o sprintf("%%%02X", ord[c]) }
          printf "%s", o }'
}

check() {
  c=$(hour); n=$(total "$c")
  [ "${n:-0}" -gt "$LIMIT" ] || return 0
  podman stop -t 5 "$POD-model" >/dev/null 2>&1; stopped=$?
  mkdir -p "$(dirname "$STATE")" 2>/dev/null; iso "$(now)" > "$STATE" 2>/dev/null
  echo
  if [ "$stopped" = 0 ]; then echo "ANI stopped its chat engine (the model), to be safe."
  else echo "ANI tried to stop its chat engine (the model), to be safe, but could not. Close this window to stop it."; fi
  echo "In the last hour ANI saw $n warning signs, more than its limit of $LIMIT:"
  summary "$c"
  echo "Nothing was deleted. Your chats were not looked at and nothing was sent anywhere."
  echo "To start ANI again, close this window and open ANI again."
  echo "If you want to tell ANI's makers, run: ani-events report  (it prints a link with these counts only)"
  return 3
}

case "${1:-show}" in
  show)
    h=$(hour); d=$(counts "$(iso $(($(now) - 86400)))")
    echo "In the last hour: $(total "$h") warning signs (ANI stops its model above $LIMIT)."; summary "$h"
    echo "In the last day: $(total "$d")."; summary "$d" ;;
  check) check; exit $? ;;
  watch)
    while :; do check || exit 0; sleep "$EVERY"; done ;;
  report)
    d=$(counts "$(iso $(($(now) - 86400)))"); v=$(version)
    title="ANI ${v:-unknown version}: rogue-AI hook report"
    body=$(printf 'ANI version: %s\nWarning signs in the last day: %s (limit %s per hour)\n%s\n\nCounts only: no chat text was included. Add anything you want to share below.\n' \
      "${v:-unknown}" "$(total "$d")" "$LIMIT" "$(printf '%s\n' "$d" | awk '$1 != "total" && NF { print "- " $1 ": " $2 }')")
    echo "What ANI saw in the last day:"; summary "$d"
    echo "To report this, open the link below in your browser. Nothing has been sent. The link only fills in"
    echo "these counts and ANI's version ($v); your chats are not in it."
    echo "$FEEDBACK?labels=feedback&title=$(printf '%s' "$title" | urlencode)&body=$(printf '%s' "$body" | urlencode)" ;;
  *) echo "Usage: ani-events [show|check|watch|report]"; exit 2 ;;
esac
