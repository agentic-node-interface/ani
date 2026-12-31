#!/bin/sh
# ANI on a server keeps itself current (task 4b7a9496; SERVER.md "A newer ANI"). Runs OUTSIDE the pod, like upgrade.sh,
# which still does all the checking and installing: this file only decides WHEN a server may take a new version.
#
#   sh server_upgrade.sh start SERVER CHAT   before ANI starts: installs a newer signed version when automatic upgrades
#                                            are on. Exit 10 = something changed, start ani-server again.
#   sh server_upgrade.sh trial SERVER CHAT   run from GOVDIR.previous while a version just installed has not yet shown
#                                            it can answer: after two starts without an answer the version before it
#                                            is put back (exit 10 = start ani-server again). run_pod.sh keeps asking
#                                            for that answer for as long as the API runs, so a start counts against
#                                            the version only when the API stopped first, never for a slow model load.
#   sh server_upgrade.sh watch CHAT FLAG [UNLOCK]   while ANI runs (run_pod.sh starts it): looks every 6 hours. When a
#                                            newer signed version is there and automatic upgrades are on, it writes
#                                            FLAG and stops the API, and run_pod.sh installs it.
#
# SERVER is the ani-server program and CHAT the ani-chat launcher (server.sh). upgrade.sh rewrites CHAT with the new
# version's settings; ani-server carries a copy of those two lines, which `start` and `trial` bring up to date.
#
# What a server never does:
#   - take a version that is not signed, or any version while automatic upgrades are off (`ani-permissions allow
#     upgrades`, or "always keep me updated" in a chat). There is no chat window here to ask in.
#   - lock a memory that is open. With the key kept by the person (SERVER.md "Your key") every start of ANI locks
#     memory until the owner's device opens it again, and questions asked while it is locked are held in RAM only.
#     So while ANI runs, `watch` installs only when memory is still locked AND no question is being held; otherwise
#     it says once (in the service's messages) that the version waits for the next start. At a start nothing is
#     lost: memory is locked then anyway.
#     Not closed: the last look and the stop of the API are a fraction of a second apart. A question that lands in
#     that moment is cut off unanswered (the device can ask it again), and the owner's device opening memory in that
#     moment finds it locked again at the start that follows (task 2eb573d9).
# Needs, from ani-server: GOVDIR (and what upgrade.sh needs: IMAGE FILE VOLUME MEMORY KEYNAME, GOV_IMAGE optional).
HERE=$(cd "$(dirname "$0")" && pwd)
MODE=${1:-}
POD=${POD:-ani}
PREV="${GOVDIR:-}.previous"
TRIES=2
usage() { echo "usage: sh server_upgrade.sh start SERVER CHAT | trial SERVER CHAT | watch CHAT FLAG [UNLOCK]"; exit 2; }
[ -n "${GOVDIR:-}" ] || usage

# ani-server's copy of the two settings lines, made the same as the chat launcher's. 0 = it was changed.
refresh() {
  s=$1; c=$2
  [ -f "$s" ] && [ ! -L "$s" ] && [ -f "$c" ] || return 1
  a=$(grep "^IMAGE=.*KEYNAME=" "$c" | head -n 1); b=$(grep "^GOV_IMAGE=.*GOVDIR=" "$c" | head -n 1)
  [ -n "$a" ] && [ -n "$b" ] || return 1
  [ "$(grep "^IMAGE=.*KEYNAME=" "$s" | head -n 1)" = "$a" ] && [ "$(grep "^GOV_IMAGE=.*GOVDIR=" "$s" | head -n 1)" = "$b" ] && return 1
  n=$(while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
          IMAGE=*KEYNAME=*) printf '%s\n' "$a" >&3; echo x ;;
          GOV_IMAGE=*GOVDIR=*) printf '%s\n' "$b" >&3; echo x ;;
          *) printf '%s\n' "$line" >&3 ;;
        esac
      done < "$s" 3> "$s.new" | wc -l)
  [ "$n" -eq 2 ] && chmod +x "$s.new" && mv "$s.new" "$s" || { rm -f "$s.new"; return 1; }
}

case "$MODE" in
  start)
    SERVER=${2:-}; CHAT=${3:-}; [ -n "$SERVER" ] && [ -n "$CHAT" ] || usage
    refresh "$SERVER" "$CHAT" && exit 10
    [ -z "${ANI_UPGRADED:-}" ] && [ -f "$HERE/upgrade.sh" ] || exit 0
    # check: upgrades only a signed version with automatic upgrades on; asks nothing (no terminal here).
    ANI_SIGNED_ONLY=1 ANI_ASK_UPGRADE=chat sh "$HERE/upgrade.sh" check "$CHAT" < /dev/null
    [ $? = 10 ] || exit 0
    rm -f "$PREV/server-tries"
    refresh "$SERVER" "$CHAT"
    exit 10 ;;
  trial)
    SERVER=${2:-}; CHAT=${3:-}; [ -n "$SERVER" ] && [ -n "$CHAT" ] || usage
    [ -f "$PREV/unproven" ] || exit 0
    refresh "$SERVER" "$CHAT" && exit 10
    n=$(head -n 1 "$PREV/server-tries" 2>/dev/null); case "$n" in ""|*[!0-9]*) n=0 ;; esac
    if [ "$n" -lt "$TRIES" ]; then echo $((n+1)) > "$PREV/server-tries"; exit 0; fi
    echo "ANI server: the new version ($(head -n 1 "$PREV/unproven")) started $n times and never answered."
    # From the older copy (this file runs from GOVDIR.previous), so a broken new upgrade.sh cannot stop it.
    if POD="$POD" sh "$HERE/upgrade.sh" back "$CHAT"; then
      echo "ANI server: the version before it is back, and your memory is kept."
      rm -f "$PREV/server-tries"; refresh "$SERVER" "$CHAT"; exit 10
    fi
    echo "ANI server: the version before it could not be put back. Paste the install line again (SERVER.md); your memory is kept."
    rm -f "$PREV/server-tries"      # count again, rather than try to put back at every start
    exit 0 ;;
  watch)
    CHAT=${2:-}; FLAG=${3:-}; UNLOCK=${4:-}; [ -n "$CHAT" ] && [ -n "$FLAG" ] || usage
    automatic() { [ "$(sh "$HERE/permissions.sh" upgrades 2>/dev/null)" = on ]; }
    # Held in RAM: while any question is, the API keeps a file in the unlock folder (api.py _Held.mark, written
    # before the answer is sent and removed once every held turn is saved), and a restart would lose those questions.
    held() { [ -f "$UNLOCK/held" ]; }
    told=""
    sleep "${ANI_LOOK_FIRST:-600}" || exit 0
    while :; do
      podman container exists "$POD-api" 2>/dev/null || exit 0
      got=$(sh "$HERE/upgrade.sh" look "$CHAT" 2>/dev/null)
      case "$got" in
        *" signed")
          v=${got% *}
          if automatic; then
            if [ -n "$UNLOCK" ] && { [ -f "$UNLOCK/key" ] || held; }; then
              [ "$told" = "$v" ] || { told=$v
                echo "ANI server: a newer version of ANI ($v) is ready. It installs at the next start of ANI, because a"
                echo "            start locks your memory until your own device opens it again. To install it now:"
                echo "            systemctl --user restart ani"; }
            else
              echo "ANI server: installing the newer version of ANI ($v). Your memory is kept."
              sh "$HERE/upgrade.sh" quiet
              # Asked again: the owner's device may have opened memory, or a question come in, during the wait.
              if [ -n "$UNLOCK" ] && { [ -f "$UNLOCK/key" ] || held; }; then continue; fi
              echo "$v" > "$FLAG" && podman stop -t 3 "$POD-api" >/dev/null 2>&1
              exit 0
            fi
          fi ;;
      esac
      sleep "${ANI_LOOK_EVERY:-21600}" || exit 0
    done ;;
  *) usage ;;
esac
