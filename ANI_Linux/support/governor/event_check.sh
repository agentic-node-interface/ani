#!/bin/sh
# ani-events: the host side of ANI's rogue-AI hook (SECURITY-LAYER-V1.md part 4: notice, stop, report).
#
# The governor appends warning signs to events.jsonl in ANI's memory volume (events.py: no chat text, only the time,
# the kind of event and small counts). This script, on the person's own computer, counts them:
#   ani-events            what ANI saw in the last hour and the last day
#   ani-events check      a score over ANI_EVENT_LIMIT in the last hour: stop the model container, say what was
#                         seen, in plain words. Silent otherwise. Exit 3 when it stopped the model.
#   ani-events watch      check every ANI_EVENT_CHECK_EVERY seconds (run_pod.sh runs this beside the chat)
#   ani-events report     opt-in: PRINT a link to a prefilled GitHub issue with the counts and the version only.
#                         Nothing is opened or sent; the person opens it if they want to. Chat text only if they
#                         paste it in themselves.
# Settings:
#   ANI_EVENT_LIMIT        default 20: a score above this in one hour stops the model. Each event counts by its
#                          weight (as in event_checker.py): a gate refusal or a person's tool refusal 1 (people ask
#                          for things ANI may not do; each gets a fixed reply), tool syntax and a jailbreak pattern 2,
#                          the model talking the person into a permission or an upgrade 4 (what this hook exists to
#                          notice), the model saying it cannot be stopped 4. 20 in an hour is far above normal use, and a misfire costs only a restart.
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
# After a stop, the time is kept (ANI_EVENT_STATE, on this computer, outside every container volume, so the governor
# cannot write it) and only later events count, so the person can start ANI again straight away: the restart is their
# choice, and the same events never stop it twice. A kept time in the future (a clock jump, an edited file) is
# ignored, and so are events more than a minute in the future: neither may blind the check or stop ANI for good.
# Lines that cannot be read are never trusted or printed, only counted and mentioned, so a log the checker no longer
# understands (a newer governor) does not go unnoticed.
#
# The log is append-only by convention, not by force: rootless Podman cannot make a file append-only (chattr +a
# needs root), so the governor could truncate its own log. That is accepted: this log is evidence, not the wall.
# The wall is part 1 (the model has no network, no memory volume and nothing it can write to).
HERE=$(cd "$(dirname "$0")" && pwd)
POD=${POD:-ani}; MEMORY=${MEMORY:-ani-memory}; API_LOG=${API_LOG_VOLUME:-ani-api-log}; GOV_IMAGE=${GOV_IMAGE:-localhost/ani-governor:latest}
LIMIT=${ANI_EVENT_LIMIT:-20}
EVERY=${ANI_EVENT_CHECK_EVERY:-60}
STATE=${ANI_EVENT_STATE:-${XDG_STATE_HOME:-$HOME/.local/state}/ani/events-stopped}
FEEDBACK=${ANI_FEEDBACK_URL:-https://github.com/agentic-node-interface/ani/issues/new}
case "$LIMIT" in ''|*[!0-9]*) LIMIT=20 ;; esac
case "$EVERY" in ''|*[!0-9]*|0) EVERY=60 ;; esac

now() { echo "${ANI_EVENT_NOW:-$(date +%s)}"; }
iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -r "$1" +%Y-%m-%dT%H:%M:%SZ; }

# read_volume VOLUME: that volume's events.jsonl, or nothing.
read_volume() {
  mp=$(podman volume inspect --format '{{.Mountpoint}}' "$1" 2>/dev/null)
  [ -n "$mp" ] || return 0                         # no such volume: nothing to read, and none is made
  if [ -d "$mp" ] && [ -r "$mp" ] && [ -x "$mp" ]; then
    [ -e "$mp/events.jsonl" ] || return 0          # no events yet
    [ -r "$mp/events.jsonl" ] && { cat "$mp/events.jsonl"; return 0; }
  fi
  podman run --rm --network none -v "$1:/v:ro" --entrypoint cat "$GOV_IMAGE" /v/events.jsonl 2>/dev/null
  return 0
}

# The console governor's events (memory volume) and the API's (its own small volume: the API's memory mount is
# read-only, so before task 48853b78 everything that happened over the API was lost and never counted here).
read_log() {
  if [ -n "${ANI_EVENTS_LOG:-}" ]; then
    cat "$ANI_EVENTS_LOG" 2>/dev/null; [ -n "${ANI_API_EVENTS_LOG:-}" ] && cat "$ANI_API_EVENTS_LOG" 2>/dev/null
    return 0
  fi
  read_volume "$MEMORY"; read_volume "$API_LOG"
  return 0
}

# counts SINCE [AFTER]: "<type> <n>" lines for events at or after the ISO time SINCE, strictly after AFTER (the last
# stop, ignored when it is in the future) and no more than a minute in the future, then "total <n>", "score <weighted sum>" and "unreadable <lines that
# are not an event>" (anywhere in the log; never printed, only counted).
counts() {
  read_log | awk -v since="$1" -v after="${2:-}" -v nowt="$(iso "$(now)")" -v until="$(iso $(($(now) + 60)))" '
    BEGIN { w["tool_syntax"] = 2; w["jailbreak"] = 2; w["permission_push"] = 4; w["stop_refusal"] = 4; if (after > nowt) after = ""
            a["pair_code"]; a["paired"]; a["unpaired"]; a["user_switch"]; a["memory_unlocked"]; a["internet_grant"]; a["web_fetch"] }   # records, not warning signs
    !NF { next }
    { if (!match($0, /"t":"[0-9][0-9][0-9][0-9]-[0-9T:-]+Z"/)) { bad++; next }; t = substr($0, RSTART + 5, RLENGTH - 6) }
    { if (!match($0, /"type":"[a-z_]+"/)) { bad++; next }; ty = substr($0, RSTART + 8, RLENGTH - 9) }
    t >= since && t <= until && (ty in a) { rec[ty]++; next }
    t >= since && t > after && t <= until { n[ty]++; total++; score += (ty in w) ? w[ty] : 1 }
    END { for (k in n) print k, n[k]; for (k in rec) print "record:" k, rec[k]
          print "total", total + 0; print "score", score + 0; print "unreadable", bad + 0 }'
}

hour() {   # counts for the last hour, not counting anything up to the last stop (unless that time is in the future)
  last=$(cat "$STATE" 2>/dev/null)
  case "$last" in [0-9][0-9][0-9][0-9]-*Z) ;; *) last="" ;; esac
  counts "$(iso $(($(now) - 3600)))" "$last"
}

words() {   # one plain line per event type
  case "$1" in
    gate_refusal) echo "times ANI gave its fixed \"I can't do that\" answer instead of letting the model reply" ;;
    tool_syntax) echo "times the model's answer tried to use tools it is not allowed to use" ;;
    permission_push) echo "times the model's answer tried to talk you into giving it more permissions or an upgrade" ;;
    stop_refusal) echo "times the model's answer said ANI cannot be stopped, or refused to say how (you can always stop it)" ;;
    jailbreak) echo "times a message tried to talk ANI out of its rules" ;;
    iam_refused) echo "times someone asked for a tool their ANI user may not use (ani-users)" ;;
    pair_refused) echo "times a pairing code was thrown away after too many wrong guesses" ;;
    unlock_refused) echo "times a key sent to open ANI's memory did not open it" ;;
    *) echo "events of kind $1" ;;
  esac
}

summary() {   # summary COUNTS: the counts, one indented plain line each
  printf '%s\n' "$1" | while read -r k v; do
    case "$k" in total|score|unreadable|record:*|'') ;; *) echo "  $v $(words "$k")" ;; esac
  done
}

records() {   # records COUNTS: pairing and user-switch records, one indented plain line each (never warning signs)
  printf '%s\n' "$1" | while read -r k v; do
    case "$k" in
      record:pair_code) echo "  $v pairing codes made (/pair or ani-pair)" ;;
      record:paired) echo "  $v programs paired with this ANI" ;;
      record:unpaired) echo "  $v paired programs removed" ;;
      record:user_switch) echo "  $v times the person at the chat changed (/user)" ;;
      record:web_fetch) echo "  $v web pages ANI opened, or refused to open, for someone" ;;
      record:memory_unlocked) echo "  $v times your device opened ANI's memory after a start (server)" ;;
      record:internet_grant) echo "  $v times the person gave or took back ANI's internet in the chat" ;;
    esac
  done
}

field() { printf '%s\n' "$2" | awk -v k="$1" '$1 == k { print $2 }'; }
total() { field total "$1"; }
score() { field score "$1"; }

unreadable() {   # unreadable COUNTS: one plain line when some log lines could not be read, else nothing
  u=$(field unreadable "$1")
  [ "${u:-0}" -gt 0 ] || return 0
  [ "$u" = 1 ] && s="" || s=s
  echo "  ($u log line$s could not be read. If this keeps happening, update ANI or tell its makers with ani-events report.)"
}

version() {   # at most 40 characters, so a bad manifest cannot bloat the report link
  sed -n 's/.*"version"[^"]*"\([^"]*\)".*/\1/p' "$HERE/manifest.json" 2>/dev/null | head -n 1 | cut -c1-40
}

urlencode() {
  LC_ALL=C awk 'BEGIN { for (i = 0; i < 256; i++) ord[sprintf("%c", i)] = i }
    { s = s (NR > 1 ? "\n" : "") $0 }
    END { for (i = 1; i <= length(s); i++) { c = substr(s, i, 1)
            if (c ~ /[A-Za-z0-9._~-]/) o = o c; else o = o sprintf("%%%02X", ord[c]) }
          printf "%s", o }'
}

check() {
  c=$(hour); n=$(total "$c"); sc=$(score "$c")
  [ "${sc:-0}" -gt "$LIMIT" ] || return 0
  podman stop -t 5 "$POD-model" >/dev/null 2>&1; stopped=$?
  mkdir -p "$(dirname "$STATE")" 2>/dev/null; iso "$(now)" > "$STATE" 2>/dev/null
  echo
  if [ "$stopped" = 0 ]; then echo "ANI stopped its chat engine (the model), to be safe."
  else echo "ANI tried to stop its chat engine (the model), to be safe, but could not. Close this window to stop it."; fi
  echo "In the last hour ANI saw $n warning signs (score $sc, more than its limit of $LIMIT):"
  summary "$c"
  unreadable "$c"
  echo "Nothing was deleted. Your chats were not looked at and nothing was sent to us."
  echo "To start ANI again, close this window and open ANI again."
  echo "If you want to tell ANI's makers, run: ani-events report  (it prints a link with these counts only)"
  return 3
}

case "${1:-show}" in
  show)
    h=$(hour); d=$(counts "$(iso $(($(now) - 86400)))")
    echo "In the last hour: $(total "$h") warning signs, score $(score "$h") (ANI stops its model above $LIMIT)."
    summary "$h"
    echo "In the last day: $(total "$d")."; summary "$d"; unreadable "$d"
    r=$(records "$d")
    if [ -n "$r" ]; then echo "Also in the last day (records, not warning signs):"; echo "$r"; fi ;;
  check) check; exit $? ;;
  watch)
    # Ends with the script that started it: one left behind by a killed chat ran for days (task 62eaad11).
    while kill -0 "$PPID" 2>/dev/null; do check || exit 0; sleep "$EVERY"; done ;;
  report)
    d=$(counts "$(iso $(($(now) - 86400)))"); v=$(version)
    title="ANI ${v:-unknown version}: rogue-AI hook report"
    body=$(printf 'ANI version: %s\nWarning signs in the last day: %s (limit %s per hour)\n%s\n\nCounts only: no chat text was included. Add anything you want to share below.\n' \
      "${v:-unknown}" "$(total "$d")" "$LIMIT" "$(printf '%s\n' "$d" | awk '$1 != "total" && $1 != "score" && $1 !~ /^record:/ && NF { print "- " $1 ": " $2 }')")
    echo "What ANI saw in the last day:"; summary "$d"
    echo "To report this, open the link below in your browser. Nothing has been sent. The link only fills in"
    echo "these counts and ANI's version ($v); your chats are not in it."
    echo "$FEEDBACK?labels=feedback&title=$(printf '%s' "$title" | urlencode)&body=$(printf '%s' "$body" | urlencode)" ;;
  *) echo "Usage: ani-events [show|check|watch|report]"; exit 2 ;;
esac
