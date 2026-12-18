#!/bin/sh
# Opens the ANI console: starts the ANI pod (Gemma, governor, web search, API) and puts you in the chat.
# Type a question and press Enter; /exit closes it and stops the pod. Settings below are trailblazer's current ones
# (the Gemma models volume and the memory that already holds the owner's facts); each can be overridden from outside.
HERE=$(cd "$(dirname "$0")" && pwd)
# The models volume: an older ani-<word>-models one already holding the model (trailblazer's), else ani-models.
[ -n "${VOLUME:-}" ] || VOLUME=$(podman volume ls -q 2>/dev/null | grep -E '^ani-[a-z]+-models$' | head -n 1)
export VOLUME=${VOLUME:-ani-models}
export MEMORY=${MEMORY:-ani-memory-test} KEYNAME=${KEYNAME:-ani-memory-key-test}
# Tailscale is OFF in v1 (Phil 2026-12-14 17:55: v1 links ANI nodes by local discovery on the home network;
# internet linking comes later). ANI_TAILSCALE=1 still turns the parked login-link code on for testing.
export TS_VOLUME=${TS_VOLUME:-ani-tailscale-test} TS_RUN_VOLUME=${TS_RUN_VOLUME:-ani-tsrun-test}
exec sh "$HERE/run_pod.sh" "$@"
