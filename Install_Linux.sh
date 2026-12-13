#!/bin/sh
# Double-click this file and choose "Run in Terminal". Installs ANI local chat, then waits so you can read the result.
cd "$(dirname "$0")" && sh ./install.sh "$@"
printf '\nPress Enter to close this window. '; read _
