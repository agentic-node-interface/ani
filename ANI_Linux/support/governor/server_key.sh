#!/bin/sh
# ani-server key: on a server, ANI's memory key is kept with the person, never on the server's disk (Phil 2026-12-24
# 14:25, task 763be999; SERVER.md "Your key"). The server holds only the encrypted memory.
#   ani-server key          where the key is now
#   ani-server key move     an earlier ANI kept the key in Podman's store on this server: show it ONCE in this
#                           terminal so you can keep it on your own device, then take it off the server (only after
#                           you type "saved"). Memory is never touched.
KEYNAME=${KEYNAME:-ani-memory-key}
CONF="${XDG_CONFIG_HOME:-$HOME/.config}/ani"
in_podman() { podman secret inspect "$KEYNAME" >/dev/null 2>&1; }
case "${1:-status}" in
  status)
    if in_podman; then
      echo "Your memory key is on this server's disk (Podman's store, left by an earlier ANI). Anyone who can get at"
      echo "this server could read your memory. Move it to your own device:  ani-server key move"
    else
      echo "Your memory key is with you, not on this server. After every start of ANI here, ANI's page on your own"
      echo "device (the owner's) opens the memory; until then ANI answers without it."
    fi ;;
  move)
    in_podman || { echo "Nothing to move: the key is not on this server."; mkdir -p "$CONF" && : > "$CONF/key-with-person"; exit 0; }
    { [ -t 0 ] && [ -t 1 ]; } || { echo "Run this in your own terminal (ssh), not from a script: it shows the key."; exit 1; }
    K=$(podman secret inspect --showsecret --format '{{.SecretData}}' "$KEYNAME" 2>/dev/null | grep -o 'AGE-SECRET-KEY-1[0-9A-Z]\{58\}' | head -n 1)
    [ -n "$K" ] || { echo "The key in Podman's store could not be read. Nothing was changed."; exit 1; }
    printf '%s\n' "This is the key to ANI's memory. Save it now where only you can get at it (a password manager), and" \
      "give it to ANI's page on your own device when the page asks for it. Without it the memory cannot be read." \
      "" "  $K" ""
    printf 'Type saved when you have saved it (anything else changes nothing): '
    IFS= read -r a
    [ "$a" = saved ] || { echo "Nothing was changed. The key is still on this server."; exit 1; }
    on=0; systemctl --user is-active ani.service >/dev/null 2>&1 && on=1
    [ "$on" = 1 ] && systemctl --user stop ani.service
    podman secret rm "$KEYNAME" >/dev/null || { echo "Podman did not remove the key; it is still on this server."; exit 1; }
    mkdir -p "$CONF" && : > "$CONF/key-with-person"
    echo "Done: the key is no longer on this server."
    [ "$on" = 1 ] && systemctl --user start ani.service && echo "ANI started again; open its page on your device to unlock memory." ;;
  *) echo "usage: ani-server key [move]"; exit 2 ;;
esac
