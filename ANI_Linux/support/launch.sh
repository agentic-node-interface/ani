# Opens the ANI chat. Install puts this file in place as the `ani-chat` program, with IMAGE, FILE, VOLUME, MEMORY
# and KEYNAME set in the lines above it.
#
# The chat container has no network. It gets two things: the AI model (read-only) and ANI's memory volume.
# The memory is encrypted with a key that ANI makes for itself the first time; the key is kept as a Podman secret,
# apart from the memory volume. Nothing of this is written to your own folders.
[ "$(uname -s)" = "Darwin" ] && podman machine start >/dev/null 2>&1

# Your local time zone as a plain offset, so saved times (kept in UTC) can be shown in local time.
z=$(date +%z); zs=${z%????}; zh=${z#?}; zm=${zh#??}; zh=${zh%??}
if [ "$zs" = "-" ]; then ZONE="LOC$zh:$zm"; else ZONE="LOC-$zh:$zm"; fi

if [ -t 0 ]; then TTY="-it"; else TTY="-i"; fi
podman volume exists "$MEMORY" 2>/dev/null || podman volume create "$MEMORY" >/dev/null 2>&1
have_key() { podman secret inspect "$KEYNAME" >/dev/null 2>&1; }
while :; do
  if ! have_key; then
    # No key. ANI makes one, but only when there is no memory yet: memory files without their key are left
    # exactly as they are, and ANI says that it cannot open them.
    if ! podman run --rm --network none -v "$MEMORY:/memory:ro" --entrypoint sh "$IMAGE" \
         -c 'ls /memory/*.age >/dev/null 2>&1'; then
      podman run --rm --network none -v "$VOLUME:/models:ro" --entrypoint /models/bin/age-keygen "$IMAGE" 2>/dev/null \
        | podman secret create "$KEYNAME" - >/dev/null 2>&1
    fi
  fi
  SECRET=""; have_key && SECRET="--secret $KEYNAME,target=ani-memory-key"
  # shellcheck disable=SC2086
  podman run $TTY --rm --network none -e "TZ=$ZONE" -v "$VOLUME:/models:ro" -v "$MEMORY:/memory" $SECRET \
    --entrypoint sh "$IMAGE" /models/ani_chat.sh "$FILE" "$@"
  rc=$?
  case $rc in
    42) ;;                                                # ANI asked to start again
    43) podman secret rm "$KEYNAME" >/dev/null 2>&1 ;;    # everything forgotten: the old key goes too
    *)  exit $rc ;;
  esac
done
