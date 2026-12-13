#!/bin/sh
# ANI chat screen. This runs inside the chat container (no network there). The chat itself, and ANI's memory,
# are in ani_chat.py next to this file; the engine's own start-up text never reaches the screen.
exec python3 /models/ani_chat.py "$@"
