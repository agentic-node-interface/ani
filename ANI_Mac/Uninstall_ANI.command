#!/bin/sh
# Remove ANI (Agentic Node Interface). Double-click this file. If your computer asks, choose "Run in Terminal".
# It removes everything the install added, including ANI's memory of your chats and the Podman virtual machine if the
# install created it. Podman itself stays; a Podman VM you had before ANI stays too.
cd "$(dirname "$0")/support" && sh ./uninstall.sh "$@"
printf '\nPress Enter to close this window. '; read _
