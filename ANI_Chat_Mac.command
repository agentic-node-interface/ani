#!/bin/sh
# Double-click in Finder (first time: right-click > Open): installs ANI local chat the first time, then opens the chat.
cd "$(dirname "$0")"
installed() {
  [ -x "$HOME/.local/bin/ani-chat" ] && command -v podman >/dev/null 2>&1 || return 1
  [ "$(uname -s)" = "Darwin" ] && podman machine start >/dev/null 2>&1
  podman volume exists ani-thalamus-models 2>/dev/null
}
if ! installed; then
  sh ./install.sh "$@" || { printf '\nInstall failed. Press Enter to close. '; read _; exit 1; }
fi
exec "$HOME/.local/bin/ani-chat"
