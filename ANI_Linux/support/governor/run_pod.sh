#!/bin/sh
# Starts ANI as one Podman pod with two containers:
#   governor  this folder's image: owns the memory volume and its key, runs the checks, gates every message
#   model     the llama.cpp server with Gemma, listening on the pod's own loopback only (no published port)
# Settings (the installer will write these; the names below are the defaults):
#   POD, GOV_IMAGE, IMAGE, FILE, VOLUME, MEMORY, KEYNAME
#   ANI_PERMISSIONS="internet=off"   the person's own setting (until the permissions tool exists)
#   ANI_NETWORK=none                 test switch only: start the pod with no network ("network down")
# The pod is on the network by default, on purpose (Phil, 2026-12-13); the model still listens only inside the pod.
HERE=$(cd "$(dirname "$0")" && pwd)
POD=${POD:-ani}
GOV_IMAGE=${GOV_IMAGE:-localhost/ani-governor:latest}
IMAGE=${IMAGE:-ghcr.io/ggml-org/llama.cpp:light-b12921}
FILE=${FILE:-gemma-3n-E2B-it-Q4_K_M.gguf}
VOLUME=${VOLUME:-ani-models}; MEMORY=${MEMORY:-ani-memory}; KEYNAME=${KEYNAME:-ani-memory-key}

podman image exists "$GOV_IMAGE" || podman build -q -t "$GOV_IMAGE" -f "$HERE/Containerfile" "$HERE" >/dev/null || exit 1
z=$(date +%z); zs=${z%????}; zh=${z#?}; zm=${zh#??}; zh=${zh%??}
if [ "$zs" = "-" ]; then ZONE="LOC$zh:$zm"; else ZONE="LOC-$zh:$zm"; fi
if [ -t 0 ]; then TTY="-it"; else TTY="-i"; fi
podman volume exists "$MEMORY" 2>/dev/null || podman volume create "$MEMORY" >/dev/null
have_key() { podman secret inspect "$KEYNAME" >/dev/null 2>&1; }
NET=""; [ "${ANI_NETWORK:-}" = none ] && NET="--network none"
cleanup() { podman pod rm -f "$POD" >/dev/null 2>&1; }
trap cleanup EXIT INT TERM

while :; do
  if ! have_key; then
    # A key is made only when there is no memory yet; memory files without their key are never touched.
    if ! podman run --rm --network none -v "$MEMORY:/memory:ro" --entrypoint sh "$GOV_IMAGE" \
         -c 'ls /memory/*.age >/dev/null 2>&1'; then
      podman run --rm --network none --entrypoint age-keygen "$GOV_IMAGE" 2>/dev/null \
        | podman secret create "$KEYNAME" - >/dev/null
    fi
  fi
  SECRET=""; have_key && SECRET="--secret $KEYNAME,target=ani-memory-key"
  cleanup
  # shellcheck disable=SC2086
  podman pod create --name "$POD" $NET >/dev/null || exit 1
  podman run -d --pod "$POD" --name "$POD-model" -v "$VOLUME:/models:ro" --entrypoint /app/llama "$IMAGE" \
    serve -m "/models/$FILE" -c 4096 --host 127.0.0.1 --port 8080 --log-disable >/dev/null || exit 1
  # shellcheck disable=SC2086
  podman run $TTY --rm --pod "$POD" --name "$POD-governor" -e "TZ=$ZONE" -e "ANI_PERMISSIONS=${ANI_PERMISSIONS:-}" \
    -v "$MEMORY:/memory" $SECRET "$GOV_IMAGE" "$@"
  rc=$?
  [ "$rc" = 42 ] || exit $rc     # 42: the person chose "start fresh"; nothing else restarts, nothing is wiped
done
