#!/bin/sh
# Starts ANI as one Podman pod with two containers:
#   governor  this folder's image: owns the memory volume and its key, runs the checks, gates every message
#   model     the llama.cpp server with Gemma, listening on the pod's own loopback only (no published port)
# Settings (the installer will write these; the names below are the defaults):
#   POD, GOV_IMAGE, IMAGE, FILE, VOLUME, MEMORY, KEYNAME
#   ANI_PERMISSIONS="internet=off"   the person's own setting (until the permissions tool exists)
#   ANI_NETWORK=none                 test switch only: start the pod with no network ("network down")
# The pod is on the network by default, on purpose (Phil, 2026-12-13); the model still listens only inside the pod.
#
# ANI's memory key lives in the desktop keyring (Secret Service, through secret-tool), under app=ani key=$KEYNAME.
# For each run it is written to a private file on tmpfs ($XDG_RUNTIME_DIR, else /dev/shm), mounted read-only into
# the governor, and deleted when the chat closes: never on disk, never in an environment variable.
# A key in Podman's own secret store (earlier versions) is copied into the keyring, checked, then removed there.
# No keyring (secret-tool missing, or no Secret Service, as over ssh): the key stays in, or is made in, Podman's
# secret store as before, so the memory keeps working; it moves to the keyring at the next start that has one.
# A key is made only when there is no memory yet. Nothing here ever deletes memory.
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
in_podman() { podman secret inspect "$KEYNAME" >/dev/null 2>&1; }
# The keyring is usable when secret-tool exists and a session bus is there to reach the Secret Service.
keyring() {
  [ -z "${ANI_NO_KEYRING:-}" ] && command -v secret-tool >/dev/null 2>&1 &&
  { [ -n "${DBUS_SESSION_BUS_ADDRESS:-}" ] || [ -S "${XDG_RUNTIME_DIR:-/nonexistent}/bus" ]; }
}
kr_get() { timeout 15 secret-tool lookup app ani key "$KEYNAME" 2>/dev/null; }
kr_put() { timeout 15 secret-tool store --label="ANI memory key" app ani key "$KEYNAME" 2>/dev/null; }
memory_files() { podman run --rm --network none -v "$MEMORY:/memory:ro" --entrypoint sh "$GOV_IMAGE" \
  -c 'ls /memory/*.age >/dev/null 2>&1'; }
NET=""; [ "${ANI_NETWORK:-}" = none ] && NET="--network none"
RUN=""
cleanup() { podman pod rm -f "$POD" >/dev/null 2>&1; [ -n "$RUN" ] && rm -f "$RUN/key" && rmdir "$RUN" 2>/dev/null; }
trap cleanup EXIT
trap 'exit 130' INT TERM

while :; do
  KEY=""; SECRET=""; MOUNT=""
  if keyring; then
    KEY=$(kr_get)
    if [ -z "$KEY" ] && in_podman; then
      # Earlier versions kept the key in Podman's secret store: move it to the keyring, checked first.
      OLD=$(podman secret inspect --showsecret --format '{{.SecretData}}' "$KEYNAME" 2>/dev/null)
      if [ -n "$OLD" ] && printf '%s\n' "$OLD" | kr_put && [ "$(kr_get)" = "$OLD" ]; then
        podman secret rm "$KEYNAME" >/dev/null 2>&1
        KEY=$OLD
      fi
    fi
    if [ -z "$KEY" ] && ! in_podman && ! memory_files; then
      NEWKEY=$(podman run --rm --network none --entrypoint age-keygen "$GOV_IMAGE" 2>/dev/null)
      if [ -n "$NEWKEY" ] && printf '%s\n' "$NEWKEY" | kr_put && [ "$(kr_get)" = "$NEWKEY" ]; then KEY=$NEWKEY; fi
      NEWKEY=""
    fi
  fi
  if [ -z "$KEY" ] && ! in_podman && ! memory_files; then
    # No keyring here: the key goes to Podman's secret store, as in earlier versions (moved at a later start).
    echo "Note: this computer has no keyring open, so ANI keeps its memory key in Podman's store for now."
    podman run --rm --network none --entrypoint age-keygen "$GOV_IMAGE" 2>/dev/null \
      | podman secret create "$KEYNAME" - >/dev/null
  fi
  if [ -n "$KEY" ]; then
    # This run only: a private tmpfs file, read-only in the governor, deleted when the chat closes.
    [ -z "$RUN" ] && { RUN=$(mktemp -d "${XDG_RUNTIME_DIR:-/dev/shm}/ani.XXXXXX") || exit 1; chmod 700 "$RUN"; }
    (umask 077; printf '%s\n' "$KEY" > "$RUN/key") || exit 1
    MOUNT="-v $RUN/key:/run/secrets/ani-memory-key:ro,z"
  elif in_podman; then
    SECRET="--secret $KEYNAME,target=ani-memory-key"
  fi
  KEY=""; OLD=""
  podman pod rm -f "$POD" >/dev/null 2>&1
  # shellcheck disable=SC2086
  podman pod create --name "$POD" $NET >/dev/null || exit 1
  podman run -d --pod "$POD" --name "$POD-model" -v "$VOLUME:/models:ro" --entrypoint /app/llama "$IMAGE" \
    serve -m "/models/$FILE" -c 4096 --host 127.0.0.1 --port 8080 --log-disable >/dev/null || exit 1
  # shellcheck disable=SC2086
  podman run $TTY --rm --pod "$POD" --name "$POD-governor" -e "TZ=$ZONE" -e "ANI_PERMISSIONS=${ANI_PERMISSIONS:-}" \
    -v "$MEMORY:/memory" $SECRET $MOUNT "$GOV_IMAGE" "$@"
  rc=$?
  [ "$rc" = 42 ] || exit $rc     # 42: the person chose "start fresh"; nothing else restarts, nothing is wiped
done
