#!/bin/sh
# ani-pair: make a pairing code on this computer, outside the chat. Runs OUTSIDE the pod, by the person, never by
# ANI. Install puts it in place as the `ani-pair` program.
#
#   ani-pair              a code for the owner: type it into the program (phone page, connector) you want to connect
#   ani-pair NAME         a code for NAME (from ani-users list)
#   ani-pair list         the paired programs and whose they are
#   ani-pair remove NAME  a paired program can no longer use ANI
#
# A code for the owner is made only here, never in the chat: the chat's /user has no proof in v1, so "/user owner"
# then "/pair" would give anyone at the keyboard a lasting owner token (task 273efc3a). The work is done by
# pair_tool.py in a one-shot container of the governor image: no network, no capabilities, the memory folder
# read-only (to read the people list), the pairing folder, and the small event folder the API also writes.
HERE=$(cd "$(dirname "$0")" && pwd)
GOV_IMAGE=${GOV_IMAGE:-localhost/ani-governor:latest}
MEMORY=${MEMORY:-ani-memory}
command -v podman >/dev/null 2>&1 || { echo "ani-pair: Podman is not installed, so ANI is not either."; exit 1; }
podman image exists "$GOV_IMAGE" 2>/dev/null || { echo "ani-pair: ANI is not installed (no governor image)."; exit 1; }
podman volume exists "$MEMORY" 2>/dev/null || { echo "ani-pair: ANI has not been started yet. Open ANI once, then run this again."; exit 1; }
exec podman run --rm --network none --read-only --cap-drop=all --security-opt no-new-privileges \
  -v "$MEMORY:/memory:ro" -v "${PAIR_VOLUME:-ani-pairing}:/pairing" -v "${API_LOG_VOLUME:-ani-api-log}:/apilog" \
  -e ANI_EVENTS_FILE=/apilog/events.jsonl --entrypoint python3 "$GOV_IMAGE" /governor/pair_tool.py "$@"
