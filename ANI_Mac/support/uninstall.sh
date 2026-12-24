#!/bin/sh
# Agentic Node Interface (ANI): remove everything install.sh added (Linux, Raspberry Pi OS, macOS).
# Normally started by Uninstall_ANI in the folder above. By hand:
#
#   sh uninstall.sh           # removes the chat launcher, desktop icon, AI model, ANI's memory and its key,
#                             # the install log, the container images and, on macOS, the Podman VM if the
#                             # installer created it
#   sh uninstall.sh --purge   # also removes Podman itself, but only if the installer installed it
#
# A Podman or Podman VM that was on the computer before ANI is never removed; a VM that was stopped is left stopped.
#
# Safe to run more than once.
set -u

IMAGE="ghcr.io/ggml-org/llama.cpp:light-b12921"
HELPER="docker.io/library/alpine:3.20"
VOLUME="ani-models"
MEMORY="ani-memory"
KEYNAME="ani-memory-key"
PURGE=0; [ "${1:-}" = "--purge" ] && PURGE=1
OS=${ANI_TEST_UNAME_S:-$(uname -s)}
say() { printf '\n%s\n' "$*"; }
# The installer lists what it added beyond ANI's own files (Podman, the Podman VM) in a "created" file next to its log.
LOGDIRS="$HOME/Library/Logs/ANI ${XDG_STATE_HOME:-$HOME/.local/state}/ani"
MADE=$(for d in $LOGDIRS; do cat "$d/created" 2>/dev/null; done)
made() { printf '%s\n' "$MADE" | grep -qx "$1"; }
VM_WAS=""

if command -v podman >/dev/null 2>&1; then
  if [ "$OS" = "Darwin" ]; then
    VM_WAS=$(podman machine inspect --format '{{.State}}' 2>/dev/null)
    podman machine start >/dev/null 2>&1
  fi
  say "Stopping any running chat"
  ids=$(podman ps -aq --filter "ancestor=$IMAGE" 2>/dev/null)
  [ -n "$ids" ] && podman rm -f $ids >/dev/null 2>&1
  say "Removing the AI model"
  # Earlier versions used a longer volume name (ani-<word>-models); remove that too.
  for v in "$VOLUME" $(podman volume ls -q 2>/dev/null | grep -E '^ani-[a-z]+-models$'); do
    podman volume rm -f "$v" >/dev/null 2>&1 || true
  done
  say "Removing ANI's memory of your chats, and the key that locked it"
  podman volume rm -f "$MEMORY" >/dev/null 2>&1 || true
  podman secret rm "$KEYNAME" >/dev/null 2>&1 || true
  say "Removing the container images"
  podman rmi "$IMAGE" >/dev/null 2>&1 || true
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

say "Removing the launcher, icons and install log"
for d in $LOGDIRS; do rm -f "$d/install.log" "$d/created"; done
rmdir "$HOME/Library/Logs/ANI" "${XDG_STATE_HOME:-$HOME/.local/state}/ani" 2>/dev/null
rm -f "$HOME/.local/bin/ani-chat" \
      "$HOME/.local/share/applications/ani-chat.desktop" \
      "$HOME/Desktop/ani-chat.desktop" \
      "$HOME/Desktop/ANI_Chat.command" \
      "$HOME/Desktop/ANI Chat.command"   # name used by earlier versions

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
if command -v podman >/dev/null 2>&1; then
  [ -n "$(podman volume ls -q 2>/dev/null | grep -E '^ani(-[a-z]+)?-models$')" ] && left="$left model"
  podman volume exists "$MEMORY" 2>/dev/null && left="$left memory"
  podman secret inspect "$KEYNAME" >/dev/null 2>&1 && left="$left key"
  podman image exists "$IMAGE" 2>/dev/null && left="$left image"
  [ "$OS" = "Darwin" ] && made vm && podman machine inspect >/dev/null 2>&1 && left="$left virtual-machine"
fi
# A VM that was there before ANI and was stopped is left stopped (this script started it above).
if [ "$OS" = "Darwin" ] && [ "$VM_WAS" != "running" ] && command -v podman >/dev/null 2>&1 && podman machine inspect >/dev/null 2>&1; then
  podman machine stop >/dev/null 2>&1
fi
if [ -z "$left" ]; then say "Done. ANI is removed."
else say "Some parts could not be removed:$left"; exit 1
fi
