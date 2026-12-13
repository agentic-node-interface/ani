#!/bin/sh
# Double-click in Finder (first time: right-click > Open). Removes ANI local chat (Podman itself stays).
cd "$(dirname "$0")" && sh ./uninstall.sh "$@"
printf '\nPress Enter to close this window. '; read _
