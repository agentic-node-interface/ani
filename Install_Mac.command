#!/bin/sh
# Double-click in Finder (first time: right-click > Open). Installs ANI local chat, then waits so you can read the result.
cd "$(dirname "$0")" && sh ./install.sh "$@"
printf '\nPress Enter to close this window. '; read _
