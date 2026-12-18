#!/bin/sh
# Agentic Node Interface (ANI): remove everything install.sh added (Linux, Raspberry Pi OS, macOS).
# Normally started by Uninstall_ANI in the folder above. By hand:
#
#   sh uninstall.sh           # removes the chat launcher, ani-permissions and its settings, ani-memory, desktop icon, AI
#                             # model, ANI's memory and its key,
#                             # the install log, the governor's files, any leftover ANI pod and the container images
#   sh uninstall.sh --purge   # also removes Podman itself (and, on macOS, its VM)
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
PURGE=0; [ "${1:-}" = "--purge" ] && PURGE=1
OS=$(uname -s)
say() { printf '\n%s\n' "$*"; }

if command -v podman >/dev/null 2>&1; then
  [ "$OS" = "Darwin" ] && podman machine start >/dev/null 2>&1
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
  podman secret rm "$KEYNAME" >/dev/null 2>&1 || true   # where earlier versions kept the key
  say "Removing the container images"
  podman rmi "$IMAGE" >/dev/null 2>&1 || true
  # The governor, and each version an upgrade built (localhost/ani-governor:<version>).
  for i in "$GOV_IMAGE" $(podman images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null | grep '^localhost/ani-governor:'); do
    podman rmi "$i" >/dev/null 2>&1 || true
  done
  podman rmi "$GOV_BASE" >/dev/null 2>&1 || true   # left alone if another container still uses it
  podman rmi "$HELPER" >/dev/null 2>&1 || true   # left alone if another container still uses it
else
  echo "Podman is not installed; nothing to remove inside it."
fi

# The key itself lives in the desktop keyring (app=ani).
if command -v secret-tool >/dev/null 2>&1; then
  timeout 15 secret-tool clear app ani key "$KEYNAME" >/dev/null 2>&1 || true
fi

say "Removing the launcher, icons and install log"
rm -f "$HOME/Library/Logs/ANI/install.log" "${XDG_STATE_HOME:-$HOME/.local/state}/ani/install.log" \
      "${XDG_STATE_HOME:-$HOME/.local/state}/ani/events-stopped"   # ani-events: time of the last stop
rmdir "$HOME/Library/Logs/ANI" "${XDG_STATE_HOME:-$HOME/.local/state}/ani" 2>/dev/null
rm -f "$HOME/.local/bin/ani-chat" "$HOME/.local/bin/ani-permissions" "$HOME/.local/bin/ani-users" "$HOME/.local/bin/ani-events" "$HOME/.local/bin/ani-memory" \
      "$HOME/.local/share/applications/ani-chat.desktop" \
      "$HOME/Desktop/ani-chat.desktop" \
      "$HOME/Desktop/ANI_Chat.command" \
      "$HOME/Desktop/ANI Chat.command"   # name used by earlier versions
# The installed files, listed by name in files.txt (install and upgrade write it; one folder level, e.g. tools/), plus
# the fixed list older installs had before files.txt.
for f in Containerfile manifest.json capabilities.py gate.py memory.py governor.py run_pod.sh upgrade.sh permissions.sh containment_check.sh events.py event_check.sh \
         $(grep -x '[A-Za-z_][A-Za-z0-9_.]*\(/[A-Za-z_][A-Za-z0-9_.]*\)\{0,1\}' "$GOVDIR/files.txt" 2>/dev/null) files.txt; do
  rm -f "$GOVDIR/$f"
done
rmdir "$GOVDIR/tools" "$GOVDIR/searxng" "$GOVDIR" "$HOME/.local/share/ani" 2>/dev/null
# The permissions the person set with ani-permissions.
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/ani/permissions"
rmdir "${XDG_CONFIG_HOME:-$HOME/.config}/ani" 2>/dev/null

if [ "$PURGE" = 1 ] && command -v podman >/dev/null 2>&1; then
  say "Removing Podman (--purge)"
  if [ "$OS" = "Darwin" ]; then
    podman machine stop >/dev/null 2>&1; podman machine rm -f >/dev/null 2>&1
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
command -v secret-tool >/dev/null 2>&1 && [ -n "$(timeout 15 secret-tool lookup app ani key "$KEYNAME" 2>/dev/null)" ] &&
  left="$left keyring-key"
if command -v podman >/dev/null 2>&1; then
  [ -n "$(podman volume ls -q 2>/dev/null | grep -E '^ani(-[a-z]+)?-models$')" ] && left="$left model"
  podman volume exists "$MEMORY" 2>/dev/null && left="$left memory"
  podman secret inspect "$KEYNAME" >/dev/null 2>&1 && left="$left key"
  podman image exists "$IMAGE" 2>/dev/null && left="$left image"
  podman image exists "$GOV_IMAGE" 2>/dev/null && left="$left governor-image"
  podman pod exists "$POD" 2>/dev/null && left="$left pod"
fi
if [ -z "$left" ]; then say "Done. ANI is removed."
else say "Some parts could not be removed:$left"; exit 1
fi
