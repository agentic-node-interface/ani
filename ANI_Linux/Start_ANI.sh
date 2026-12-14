#!/bin/sh
# Start ANI (Agentic Node Interface). Double-click this file. If your computer asks, choose "Run in Terminal"
# (on a Mac the first time: right-click, Open). The first time it installs everything, then the chat opens.
# After that it just opens the chat.
#   --install-only   install, but do not open the chat
#   --small          use the smaller AI model
cd "$(dirname "$0")/support" || exit 1
ONLY=0; for a in "$@"; do [ "$a" = "--install-only" ] && ONLY=1; done
installed() {
  [ -x "$HOME/.local/bin/ani-chat" ] && command -v podman >/dev/null 2>&1 || return 1
  grep -q "KEYNAME=" "$HOME/.local/bin/ani-chat" || return 1   # a launcher from before ANI had a memory: install again
  # A launcher from before the governor pod: install again (the model and memory are kept, nothing is downloaded twice).
  [ "$(uname -s)" = "Linux" ] && { grep -q "GOVDIR=" "$HOME/.local/bin/ani-chat" || return 1; }
  [ "$(uname -s)" = "Darwin" ] && podman machine start >/dev/null 2>&1
  podman volume exists ani-models 2>/dev/null
}
if [ "$ONLY" = 1 ] || ! installed; then
  sh ./install.sh "$@" || { printf '\nPress Enter to close this window. '; read _; exit 1; }
fi
if [ "$ONLY" = 1 ]; then printf '\nPress Enter to close this window. '; read _; exit 0; fi
exec "$HOME/.local/bin/ani-chat"
