#!/bin/sh
# Remove ANI (Agentic Node Interface). Double-click this file. If your computer asks, choose "Run in Terminal".
# It removes everything the install added, including ANI's memory of your chats. Podman itself stays.
cd "$(dirname "$0")/support" && sh ./uninstall.sh "$@"
printf '\nPress Enter to close this window. '; read _
