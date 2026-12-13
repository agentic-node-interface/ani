#!/bin/sh
# Double-click this file and choose "Run in Terminal". Removes ANI local chat (Podman itself stays).
cd "$(dirname "$0")" && sh ./uninstall.sh "$@"
printf '\nPress Enter to close this window. '; read _
