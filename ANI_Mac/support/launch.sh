# Opens the ANI chat. Install puts this file in place as the `ani-chat` program, with IMAGE, FILE, VOLUME, MEMORY
# and KEYNAME set in the lines above it.
#
# The chat container has no network. It gets two things: the AI model (read-only) and ANI's memory volume.
# The memory is encrypted with a key that ANI makes for itself the first time; the key is kept as a Podman secret,
# apart from the memory volume. Nothing of this is written to your own folders.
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
# starting the Podman VM and the pod take a while, so the launcher draws the governor's banner itself and the first governor skips its own
# (run_pod.sh passes ANI_BANNER_SHOWN on). Only in a terminal, and once (the launcher runs itself again after an upgrade).
if [ -t 1 ] && [ -z "${ANI_BANNER_SHOWN:-}" ]; then
  printf '\n  ANI - Agentic Node Interface.\n\n'
  ANI_BANNER_SHOWN=1; export ANI_BANNER_SHOWN
fi
# The Mac's Podman VM starts only after the 18+ answer: a "no" (or no keyboard) starts nothing.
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
    *)  exit $rc ;;
  esac
done
