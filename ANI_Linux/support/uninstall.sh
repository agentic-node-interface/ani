#!/bin/sh
# Agentic Node Interface (ANI): remove everything install.sh added (Linux, Raspberry Pi OS, macOS).
# Normally started by Uninstall_ANI in the folder above. By hand:
#
#   sh uninstall.sh           # removes the chat launcher, ani-permissions and its settings, ani-memory, desktop icon, AI
#                             # model, ANI's memory and its key, the install log, the governor's files, any leftover
#                             # ANI pod, the container images and, on macOS, the Podman VM if the installer created it
#   sh uninstall.sh --purge   # also removes Podman itself, but only if the installer installed it
#
# A Podman or Podman VM that was on the computer before ANI is never removed; a VM that was stopped is left stopped.
#
# Safe to run more than once.
set -u

IMAGE="ghcr.io/ggml-org/llama.cpp:light-b12921"
HELPER="docker.io/library/alpine:3.20"
GOV_IMAGE="localhost/ani-governor:latest"
GOV_BASE="docker.io/library/python:3.12-alpine"   # what the governor image is built on
POD="ani"
GOVDIR="$HOME/.local/share/ani/governor"
VOLUME="ani-models"
MEMORY="ani-memory"
KEYNAME="ani-memory-key"
SCOPE="ghcr.io/agentic-node-interface/ani-governor"   # the signed governor, pulled by digest (SIGNING-V1.md)
PYBASE="docker.io/library/python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc"   # = manifest.json images.base
CFGDIR="$HOME/.config/containers"
HERE=$(cd "$(dirname "$0")" && pwd)
PURGE=0; [ "${1:-}" = "--purge" ] && PURGE=1
OS=${ANI_TEST_UNAME_S:-$(uname -s)}
say() { printf '\n%s\n' "$*"; }
# The installer lists what it added beyond ANI's own files (Podman, the Podman VM) in a "created" file next to its log.
LOGDIRS="$HOME/Library/Logs/ANI ${XDG_STATE_HOME:-$HOME/.local/state}/ani"
MADE=$(for d in $LOGDIRS; do cat "$d/created" 2>/dev/null; done)
made() { printf '%s\n' "$MADE" | grep -qx "$1"; }
VM_WAS=""

# ANI's signature rule in Podman (ani_trust_setup.py): the person's containers config is put back exactly as it was
# before ANI. First, while the governor's copy of the tool (or the download's) is still there.
if [ -f "$CFGDIR/ani/trust-state.json" ]; then
  say "Removing ANI's signature rule from Podman's settings"
  TOOL="$GOVDIR/ani_trust_setup.py"; [ -f "$TOOL" ] || TOOL="$HERE/governor/ani_trust_setup.py"
  if command -v python3 >/dev/null 2>&1; then python3 "$TOOL" remove --config-dir "$CFGDIR" >/dev/null
  elif command -v podman >/dev/null 2>&1; then
    SYSMNT=""; [ -d /etc/containers ] && SYSMNT="-v /etc/containers:/etc/containers:ro"
    # shellcheck disable=SC2086
    podman run --rm -i --network none --security-opt label=disable -v "$CFGDIR:$CFGDIR" $SYSMNT \
      --entrypoint python3 "$PYBASE" - remove --config-dir "$CFGDIR" < "$TOOL" >/dev/null
    podman rmi "$PYBASE" >/dev/null 2>&1   # left alone if another container still uses it
  fi
fi

# Server mode (server.sh): stop the service first, or it would start ANI again while it is being removed.
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/ani.service"
if [ -f "$UNIT" ]; then
  say "Stopping ANI's service"
  systemctl --user disable --now ani.service >/dev/null 2>&1
  rm -f "$UNIT"
  systemctl --user daemon-reload >/dev/null 2>&1
fi
if command -v podman >/dev/null 2>&1; then
  if [ "$OS" = "Darwin" ]; then
    VM_WAS=$(podman machine inspect --format '{{.State}}' 2>/dev/null)
    podman machine start >/dev/null 2>&1
  fi
  say "Stopping any running chat"
  podman pod rm -f "$POD" >/dev/null 2>&1 || true
  for i in "$IMAGE" "$GOV_IMAGE"; do
    ids=$(podman ps -aq --filter "ancestor=$i" 2>/dev/null)
    [ -n "$ids" ] && podman rm -f $ids >/dev/null 2>&1
  done
  say "Removing the AI model"
  # Earlier versions used a longer volume name (ani-<word>-models); remove that too.
  for v in "$VOLUME" $(podman volume ls -q 2>/dev/null | grep -E '^ani-[a-z]+-models$'); do
    podman volume rm -f "$v" >/dev/null 2>&1 || true
  done
  say "Removing ANI's memory of your chats, and the key that locked it"
  podman volume rm -f "$MEMORY" >/dev/null 2>&1 || true
  # The paired programs (token hashes only) and the API's own event file go with the memory.
  podman volume rm -f "${PAIR_VOLUME:-ani-pairing}" >/dev/null 2>&1 || true
  podman volume rm -f "${API_LOG_VOLUME:-ani-api-log}" >/dev/null 2>&1 || true
  podman secret rm "$KEYNAME" >/dev/null 2>&1 || true   # where earlier versions kept the key
  say "Removing the container images"
  podman rmi "$IMAGE" >/dev/null 2>&1 || true
  # The governor, and each version an upgrade built (localhost/ani-governor:<version>).
  for i in "$GOV_IMAGE" $(podman images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null | grep '^localhost/ani-governor:'); do
    podman rmi "$i" >/dev/null 2>&1 || true
  done
  # The signed governor as pulled (ghcr.io/agentic-node-interface/ani-governor@sha256:..., no tag).
  for i in $(podman images --digests --format '{{.Repository}}@{{.Digest}}' 2>/dev/null | grep "^$SCOPE@sha256:"); do
    podman rmi -f "$i" >/dev/null 2>&1 || true
  done
  podman rmi "$GOV_BASE" >/dev/null 2>&1 || true   # left alone if another container still uses it
  podman rmi "$HELPER" >/dev/null 2>&1 || true   # left alone if another container still uses it
  if [ "$OS" = "Darwin" ]; then
    if made vm || { [ "$PURGE" = 1 ] && made podman; }; then
      say "Removing the Podman virtual machine the installer created"
      podman machine stop >/dev/null 2>&1; podman machine rm -f >/dev/null 2>&1
    fi
  fi
else
  echo "Podman is not installed; nothing to remove inside it."
fi

# The key itself lives in the desktop keyring (app=ani).
if command -v secret-tool >/dev/null 2>&1; then
  timeout 15 secret-tool clear app ani key "$KEYNAME" >/dev/null 2>&1 || true
fi

say "Removing the launcher, icons and install log"
for f in release.txt manifest.json files; do   # what install.sh checked a signed release with
  rm -f "${XDG_STATE_HOME:-$HOME/.local/state}/ani/signed-check/$f" "$HOME/Library/Logs/ANI/signed-check/$f"; done
rmdir "${XDG_STATE_HOME:-$HOME/.local/state}/ani/signed-check" "$HOME/Library/Logs/ANI/signed-check" 2>/dev/null
for d in $LOGDIRS; do rm -f "$d/install.log" "$d/created"; done
rm -f "${XDG_STATE_HOME:-$HOME/.local/state}/ani/events-stopped"   # ani-events: time of the last stop
rmdir "$HOME/Library/Logs/ANI" "${XDG_STATE_HOME:-$HOME/.local/state}/ani" 2>/dev/null
rm -f "$HOME/.local/bin/ani-server" "$HOME/.local/bin/ani-chat" "$HOME/.local/bin/ani-permissions" "$HOME/.local/bin/ani-users" "$HOME/.local/bin/ani-pair" "$HOME/.local/bin/ani-events" "$HOME/.local/bin/ani-memory" \
      "$HOME/.local/share/applications/ani-chat.desktop" \
      "$HOME/Desktop/ani-chat.desktop" \
      "$HOME/Desktop/ANI_Chat.command" \
      "$HOME/Desktop/ANI Chat.command"   # name used by earlier versions
# The installed files, listed by name in files.txt (install and upgrade write it; one folder level, e.g. tools/), plus
# the fixed list older installs had before files.txt.
for f in Containerfile manifest.json capabilities.py gate.py memory.py governor.py run_pod.sh upgrade.sh permissions.sh containment_check.sh events.py event_check.sh \
         ani_trust_setup.py governor.ref \
         $(grep -x '[A-Za-z_][A-Za-z0-9_.]*\(/[A-Za-z_][A-Za-z0-9_.]*\)\{0,1\}' "$GOVDIR/files.txt" 2>/dev/null) files.txt; do
  rm -f "$GOVDIR/$f"
done
rmdir "$GOVDIR/tools" "$GOVDIR/searxng" "$GOVDIR" "$HOME/.local/share/ani" 2>/dev/null
# The permissions the person set with ani-permissions.
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/ani/permissions"
# Server mode's marker (the memory key is kept with the person, task 763be999). The key itself is with the person,
# on their own device: nothing of it is on this computer to remove. With the memory gone it opens nothing.
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/ani/key-with-person"
rmdir "${XDG_CONFIG_HOME:-$HOME/.config}/ani" 2>/dev/null

if [ "$PURGE" = 1 ] && command -v podman >/dev/null 2>&1 && ! made podman; then
  say "Podman was on this computer before ANI (or ANI did not record installing it), so it stays."
elif [ "$PURGE" = 1 ] && command -v podman >/dev/null 2>&1; then
  say "Removing Podman (--purge)"
  if [ "$OS" = "Darwin" ]; then
    brew uninstall podman
  elif command -v apt-get >/dev/null 2>&1; then sudo apt-get remove -y podman
  elif command -v dnf >/dev/null 2>&1; then sudo dnf remove -y podman
  elif command -v pacman >/dev/null 2>&1; then sudo pacman -R --noconfirm podman
  else echo "Remove Podman with your package manager."
  fi
fi

# Report what is left, so "deleted" is checkable.
left=""
[ -e "$HOME/.local/bin/ani-chat" ] && left="$left launcher"
[ -e "$GOVDIR" ] && left="$left governor-files"
[ -e "$UNIT" ] && left="$left service"
[ -e "$CFGDIR/ani/trust-state.json" ] && left="$left signature-rule"
command -v secret-tool >/dev/null 2>&1 && [ -n "$(timeout 15 secret-tool lookup app ani key "$KEYNAME" 2>/dev/null)" ] &&
  left="$left keyring-key"
if command -v podman >/dev/null 2>&1; then
  [ -n "$(podman volume ls -q 2>/dev/null | grep -E '^ani(-[a-z]+)?-models$')" ] && left="$left model"
  podman volume exists "$MEMORY" 2>/dev/null && left="$left memory"
  podman secret inspect "$KEYNAME" >/dev/null 2>&1 && left="$left key"
  podman image exists "$IMAGE" 2>/dev/null && left="$left image"
  podman image exists "$GOV_IMAGE" 2>/dev/null && left="$left governor-image"
  podman pod exists "$POD" 2>/dev/null && left="$left pod"
  [ "$OS" = "Darwin" ] && made vm && podman machine inspect >/dev/null 2>&1 && left="$left virtual-machine"
fi
# A VM that was there before ANI and was stopped is left stopped (this script started it above).
if [ "$OS" = "Darwin" ] && [ "$VM_WAS" != "running" ] && command -v podman >/dev/null 2>&1 && podman machine inspect >/dev/null 2>&1; then
  podman machine stop >/dev/null 2>&1
fi
if [ -z "$left" ]; then say "Done. ANI is removed."
else say "Some parts could not be removed:$left"; exit 1
fi
