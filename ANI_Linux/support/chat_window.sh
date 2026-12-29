# The ANI desktop icon runs this (install puts it in place as `ani-chat-window`, with CHAT, the ani-chat program,
# set in the line above). It opens ANI's chat in its own terminal window titled "ANI Chat" and puts that window on
# the RIGHT half of the screen (Phil, 2026-12-29: on the left it covered the text he was reading; task 5f743555).
# Placing the window needs X11 and wmctrl. Without them (Wayland, a bare desktop) the window opens where the
# desktop puts it, still titled "ANI Chat". It only ever moves the window it opened itself, never one already open.
CHAT=${CHAT:-$HOME/.local/bin/ani-chat}
TITLE="ANI Chat"
# The new terminal names its window, then runs the chat in it.
INNER='printf "\033]0;%s\007" "$1"; exec "$2"'

place() {   # $1: window ids that were open before ours
  [ "${XDG_SESSION_TYPE:-x11}" != wayland ] && [ -n "$DISPLAY" ] && command -v wmctrl >/dev/null 2>&1 || return 0
  i=0
  while [ $i -lt 40 ]; do   # up to about 10 s for the terminal to appear
    sleep 0.25; i=$((i + 1))
    id=$(wmctrl -l | awk -v t="$TITLE" -v before="$1" '
      BEGIN { n = split(before, b, "\n"); for (k = 1; k <= n; k++) old[b[k]] = 1 }
      { w = $1; $1 = $2 = $3 = ""; sub(/^ +/, ""); if ($0 == t && !(w in old)) print w }' | tail -n 1)
    [ -n "$id" ] || continue
    # The usable area of the current desktop (panels left out): "WA: X,Y WxH".
    wa=$(wmctrl -d | awk '$2 == "*" { for (f = 1; f <= NF; f++) if ($f == "WA:") { print $(f + 1), $(f + 2); exit } }')
    x0=${wa%%,*}; rest=${wa#*,}; y0=${rest%% *}; wh=${wa#* }; w=${wh%x*}; h=${wh#*x}
    case "$x0$y0$w$h" in *[!0-9]*|'') return 0 ;; esac
    half=$((w / 2))
    wmctrl -i -r "$id" -b remove,maximized_vert,maximized_horz 2>/dev/null
    wmctrl -i -r "$id" -e "0,$((x0 + half)),$y0,$half,$h"
    return 0
  done
}

before=$(command -v wmctrl >/dev/null 2>&1 && wmctrl -l 2>/dev/null | awk '{ print $1 }')
if command -v gnome-terminal >/dev/null 2>&1; then
  gnome-terminal -- sh -c "$INNER" ani-chat-window "$TITLE" "$CHAT"
elif command -v konsole >/dev/null 2>&1; then
  konsole -e sh -c "$INNER" ani-chat-window "$TITLE" "$CHAT" &
elif command -v xfce4-terminal >/dev/null 2>&1; then
  xfce4-terminal --title="$TITLE" -x sh -c "$INNER" ani-chat-window "$TITLE" "$CHAT" &
elif command -v x-terminal-emulator >/dev/null 2>&1; then
  x-terminal-emulator -e sh -c "$INNER" ani-chat-window "$TITLE" "$CHAT" &
elif command -v xterm >/dev/null 2>&1; then
  xterm -T "$TITLE" -e sh -c "$INNER" ani-chat-window "$TITLE" "$CHAT" &
else
  exec "$CHAT"   # no terminal program found: run in whatever started us
fi
place "$before"
