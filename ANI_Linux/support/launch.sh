# Opens the ANI chat. Install puts this file in place as the `ani-chat` program, with IMAGE, FILE, VOLUME, MEMORY,
# KEYNAME, GOV_IMAGE and GOVDIR set in the lines above it.
#
# It starts the governor pod (run_pod.sh in GOVDIR): the governor container checks every message before the model
# sees it and keeps ANI's memory; the model container is boxed outside the pod (no network, read-only, no capabilities) and answers the governor
# on a private Unix socket only (SECURITY-LAYER-V1.md part 1).
# The pod is on the network on purpose (Phil, 2026-12-13): ANI's internet capability needs it.
# First, upgrade.sh looks for a newer ANI (a short check, silent when offline): with automatic upgrades on it
# upgrades before the chat opens; otherwise nothing is asked here and ANI offers the new version in the chat.
# The memory volume and its key are the same ones as before, so earlier chats are still remembered. A key is made
# only when there is no memory yet, and ANI never erases its memory.
GOVDIR=${GOVDIR:-$HOME/.local/share/ani/governor}
if [ ! -f "$GOVDIR/run_pod.sh" ]; then
  echo "ANI's files are missing. Start ANI with Start_ANI to install it again; your memory is kept."
  exit 1
fi
# ani-permissions (the person's tool for what ANI may do) arrived in a later version: put it in place if missing.
B=$(dirname "$0")
[ "$(basename "$0")" != ani-chat ] || [ -e "$B/ani-permissions" ] || [ ! -f "$GOVDIR/permissions.sh" ] || [ ! -w "$B" ] ||
  { printf '#!/bin/sh\nexec sh "%s/permissions.sh" "$@"\n' "$GOVDIR" > "$B/ani-permissions" && chmod +x "$B/ani-permissions"; }
# ani-events (what the rogue-AI hook saw, and "report this") came later still: same.
[ "$(basename "$0")" != ani-chat ] || [ -e "$B/ani-events" ] || [ ! -f "$GOVDIR/event_check.sh" ] || [ ! -w "$B" ] ||
  { printf '#!/bin/sh\nexec sh "%s/event_check.sh" "$@"\n' "$GOVDIR" > "$B/ani-events" && chmod +x "$B/ani-events"; }
# ani-memory (the person's tool to delete ANI's memory) arrived later still: the same, with this install's names.
[ "$(basename "$0")" != ani-chat ] || [ -e "$B/ani-memory" ] || [ ! -f "$GOVDIR/memory.sh" ] || [ ! -w "$B" ] ||
  { printf '#!/bin/sh\nMEMORY='"'%s'"' KEYNAME='"'%s'"' exec sh "%s/memory.sh" "$@"\n' "${MEMORY:-ani-memory}" \
      "${KEYNAME:-ani-memory-key}" "$GOVDIR" > "$B/ani-memory" && chmod +x "$B/ani-memory"; }
# ani-pair (pairing codes made outside the chat; the only way to an owner code) came later still: the same.
[ "$(basename "$0")" != ani-chat ] || [ -e "$B/ani-pair" ] || [ ! -f "$GOVDIR/pair.sh" ] || [ ! -w "$B" ] ||
  { printf '#!/bin/sh\nMEMORY='"'%s'"' GOV_IMAGE='"'%s'"' exec sh "%s/pair.sh" "$@"\n' "${MEMORY:-ani-memory}" \
      "${GOV_IMAGE:-localhost/ani-governor:latest}" "$GOVDIR" > "$B/ani-pair" && chmod +x "$B/ani-pair"; }
# 18 or older (Phil, 2026-12-24): ANI is for adults. The installer asks once and keeps the answer on this computer
# only; an install from before that question is asked here, once, before the chat opens. ANI_CONFIRM_ADULT=yes
# answers it for a script (nothing is written then).
AF="${HOME:-}/.config/ani/adult-confirmed"
# Whether to ask it at all (Phil 2026-12-26 23:58: keep the question, but off for now). ANI_ASK_ADULT=1 (or yes, on)
# asks and ANI_ASK_ADULT=0 (or no, off) does not; with neither, it is asked only when the file ~/.config/ani/ask-adult
# exists. Off: no question, nothing written, and the install or chat goes on.
ask_adult_on() {
  case "${ANI_ASK_ADULT:-}" in 1|y|Y|yes|Yes|YES|on|On|ON) return 0 ;; 0|n|N|no|No|NO|off|Off|OFF) return 1 ;; esac
  [ -f "$1" ]
}
if ask_adult_on "${HOME:-}/.config/ani/ask-adult" && [ ! -f "$AF" ] && [ "${ANI_CONFIRM_ADULT:-}" != yes ]; then
  a=""; tty=${ANI_TEST_TTY:-/dev/tty}
  if ( : < "$tty" ) 2>/dev/null; then  # a subshell: a failed redirection on ":" would end the script
    printf '\nANI is for adults only.\nAre you 18 or older? Type yes or no, then Enter: ' >> "$tty" 2>/dev/null || true
    IFS= read -r a < "$tty" || a=""
  fi
  case "$a" in
    y|Y|yes|Yes|YES) mkdir -p "$(dirname "$AF")" &&
      printf 'confirmed=yes\nwhen=%s\nhow=asked\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$AF" ;;
    "") echo "ANI is for adults only. Open ANI once in a terminal to answer \"Are you 18 or older?\"."; exit 3 ;;
    *) echo "ANI is for adults only (18 or older)."; exit 3 ;;
  esac
fi
# The banner at once (task e4ad8a7c, Phil 2026-12-28 20:28: no starting line; only the banner and the prompt):
# the upgrade check and the pod take a couple of seconds, so the launcher draws the governor's banner itself and the first governor skips its own
# (run_pod.sh passes ANI_BANNER_SHOWN on). Only in a terminal, and once (the launcher runs itself again after an upgrade).
if [ -t 1 ] && [ -z "${ANI_BANNER_SHOWN:-}" ]; then
  printf '\n  ANI - Agentic Node Interface.\n\n'
  ANI_BANNER_SHOWN=1; export ANI_BANNER_SHOWN
fi
# The Mac's Podman VM starts only after the 18+ answer: a "no" (or no keyboard) starts nothing.
[ "$(uname -s)" = "Darwin" ] && podman machine start >/dev/null 2>&1
case "$0" in /*) ANI_LAUNCHER=$0 ;; *) ANI_LAUNCHER=$(cd "$(dirname "$0")" && pwd)/$(basename "$0") ;; esac
export ANI_LAUNCHER   # run_pod.sh needs it to upgrade while ANI is open (upgrade.sh)
export IMAGE FILE VOLUME MEMORY KEYNAME GOVDIR
[ -n "${GOV_IMAGE:-}" ] && export GOV_IMAGE
# A version put in place last time that has not yet shown it can chat (the computer went off, say): start it with the
# one before it ready to come back.
P="$GOVDIR.previous"
trial() { [ -z "${ANI_TRIAL:-}" ] && [ -f "$P/unproven" ] && [ -f "$P/upgrade.sh" ]; }
trial && exec sh "$P/upgrade.sh" trial "$ANI_LAUNCHER" "$@"
if [ -z "${ANI_UPGRADED:-}" ] && [ -f "$GOVDIR/upgrade.sh" ]; then
  sh "$GOVDIR/upgrade.sh" check "$ANI_LAUNCHER"
  if [ $? = 10 ]; then                             # upgraded: start again with the new launcher and pod
    trial && exec sh "$P/upgrade.sh" trial "$ANI_LAUNCHER" "$@"
    ANI_UPGRADED=1 exec "$ANI_LAUNCHER" "$@"
  fi
fi
exec sh "$GOVDIR/run_pod.sh" "$@"
