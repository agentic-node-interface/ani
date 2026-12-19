#!/bin/sh
# ani-users: who may use ANI here. Runs OUTSIDE the pod, by the person, never by ANI. Install puts it in place as the
# `ani-users` program.
#
#   ani-users list                            everyone who may use ANI here, with their tools
#   ani-users add NAME [--tools time,memory]  add a person (default tools: time, memory, registry); their own memory
#   ani-users remove NAME [--keep|--delete]   remove a person; asks whether to keep or delete their memory
#
# users.json lives in ANI's memory volume, which only Podman can write (rootless). So the work is done by
# users_tool.py in a one-shot container of the governor image: no network, only the memory and pairing folders mounted, gone afterwards.
# A person added while the chat is open can be switched to at once with /user NAME (users.json is read each time).
HERE=$(cd "$(dirname "$0")" && pwd)
GOV_IMAGE=${GOV_IMAGE:-localhost/ani-governor:latest}
MEMORY=${MEMORY:-ani-memory}
command -v podman >/dev/null 2>&1 || { echo "ani-users: Podman is not installed, so ANI is not either."; exit 1; }
podman image exists "$GOV_IMAGE" 2>/dev/null || { echo "ani-users: ANI is not installed (no governor image)."; exit 1; }
podman volume exists "$MEMORY" 2>/dev/null || podman volume create "$MEMORY" >/dev/null 2>&1
PERMS=${ANI_PERMISSIONS:-$(sh "$HERE/permissions.sh" settings 2>/dev/null)}   # web tools need internet on
TTY=-i; [ -t 0 ] && TTY=-it
# The pairing folder too, when there is one: removing a person removes the programs paired as them (task 1b7d38bb).
# The events of that go to the API's event file (the same small volume the API writes).
PAIR=""
podman volume exists "${PAIR_VOLUME:-ani-pairing}" 2>/dev/null &&
  PAIR="-v ${PAIR_VOLUME:-ani-pairing}:/pairing -v ${API_LOG_VOLUME:-ani-api-log}:/apilog -e ANI_EVENTS_FILE=/apilog/events.jsonl"
# shellcheck disable=SC2086
exec podman run $TTY --rm --network none --cap-drop=all --security-opt no-new-privileges \
  -e "ANI_PERMISSIONS=$PERMS" -v "$MEMORY:/memory" $PAIR --entrypoint python3 "$GOV_IMAGE" /governor/users_tool.py "$@"
