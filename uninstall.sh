#!/bin/sh
# ANI local chat: remove everything install.sh added (Linux, Raspberry Pi OS, macOS).
#
#   sh uninstall.sh           # removes the chat launcher, desktop icon, model volume and container images
#   sh uninstall.sh --purge   # also removes Podman itself (and, on macOS, its VM)
#
# Safe to run more than once.
set -u

IMAGE="ghcr.io/ggml-org/llama.cpp:light-b12921"
HELPER="docker.io/library/alpine:3.20"
VOLUME="ani-thalamus-models"
PURGE=0; [ "${1:-}" = "--purge" ] && PURGE=1
OS=$(uname -s)
say() { printf '\n== %s\n' "$*"; }

if command -v podman >/dev/null 2>&1; then
  [ "$OS" = "Darwin" ] && podman machine start >/dev/null 2>&1
  say "Stopping any running chat"
  ids=$(podman ps -aq --filter "ancestor=$IMAGE" 2>/dev/null)
  [ -n "$ids" ] && podman rm -f $ids >/dev/null 2>&1
  say "Removing the model volume $VOLUME"
  podman volume rm -f "$VOLUME" >/dev/null 2>&1 || true
  say "Removing the container images"
  podman rmi "$IMAGE" >/dev/null 2>&1 || true
  podman rmi "$HELPER" >/dev/null 2>&1 || true   # left alone if another container still uses it
else
  echo "Podman is not installed; nothing to remove inside it."
fi

say "Removing the launcher and icons"
rm -f "$HOME/.local/bin/ani-chat" \
      "$HOME/.local/share/applications/ani-chat.desktop" \
      "$HOME/Desktop/ani-chat.desktop" \
      "$HOME/Desktop/ANI_Chat.command" \
      "$HOME/Desktop/ANI Chat.command"   # name used by earlier versions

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
if command -v podman >/dev/null 2>&1; then
  podman volume exists "$VOLUME" 2>/dev/null && left="$left volume"
  podman image exists "$IMAGE" 2>/dev/null && left="$left image"
fi
if [ -z "$left" ]; then say "Done. ANI local chat is removed."
else say "Some parts could not be removed:$left"; exit 1
fi
