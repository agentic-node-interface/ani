#!/bin/sh
# Agentic Node Interface (ANI) on a server: a Linux computer with no screen, such as a free or cheap cloud server
# (Oracle Cloud Always Free Arm, Hetzner CAX11) or an old computer in a cupboard. Read SERVER.md first. By hand:
#
#   sh server.sh             # install ANI (the same install as Start_ANI), then run it as a service
#   sh server.sh --small     # the smaller AI model (chosen by itself on a server with less than 6 GB of memory)
#
# What it adds to the normal install (install.sh, which it runs first):
#   ani-server   the program that starts ANI with no chat window (governor/run_pod.sh in server mode): the boxed
#                model, the API and ANI's own page (PAIRING.md, API.md), running until stopped. With automatic
#                upgrades on it also installs newer signed versions by itself (governor/server_upgrade.sh)
#   ani.service  a systemd unit of this user (no root), which starts ani-server now, after every restart of the
#                server, and again if it stops; "linger" is switched on so it runs with nobody logged in
#
# Nothing is opened to the internet. ANI's page listens on this server's own loopback address, or on its Tailscale
# address when the server is signed in to the person's own Tailscale. Every device is paired with a 6-digit code
# from `ani-pair` before it can ask anything. Safe to run again: the model is not downloaded twice and ANI's memory
# is kept.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
DEST="${ANI_TEST_DEST:-$HOME}"
BIN="$DEST/.local/bin"
UNITDIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
[ -n "${ANI_TEST_DEST:-}" ] && UNITDIR="$ANI_TEST_DEST/.config/systemd/user"
PORT=${ANI_API_PORT:-8790}
say() { printf '\n%s\n' "$*"; }
stop() { printf '\n%s\n\nNothing was changed on this computer.\n' "$*"; exit 3; }

# 0. Friendly checks before changing anything ----------------------------------------------------------------------
OS=${ANI_TEST_UNAME_S:-$(uname -s)}
[ "$OS" = Linux ] || stop "Hey, this looks like $OS. ANI's server mode is for Linux servers.
On a Mac or Windows computer, use Start_ANI instead."
[ "${ANI_TEST_UID:-$(id -u)}" != 0 ] || stop "Hey, you are logged in as root. ANI runs as an ordinary user, never as root.
Make a user, give it your login key, and log in as that user (SERVER.md, \"Logged in as root?\"):

  adduser --disabled-password --gecos '' ani
  echo 'ani ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/ani
  rsync --archive --chown=ani:ani ~/.ssh /home/ani

Then log in again as ani and run this again."
if [ -z "${ANI_TEST_DEST:-}" ]; then
  { command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; } ||
    stop "Hey, this login has no systemd user session, which ANI's service needs.
Log in to the server directly as this user (ssh USER@SERVER), not with su or sudo -i, and run this again."
fi
MEM_KB=${ANI_TEST_MEM_KB:-$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)}

# 1. The normal install (its own checks stop a server that is too small, before anything changes) ------------------
sh "$HERE/install.sh" "$@" || exit $?
[ "${ANI_PREFLIGHT_ONLY:-}" = 1 ] && exit 0
[ -f "$BIN/ani-chat" ] || { echo "ANI's launcher is missing after the install; see the install log."; exit 1; }

# 2. ani-server + the service --------------------------------------------------------------------------------------
# The model's memory cap. The default (6g) suits a computer with 8 GB or more. A 6 GB server (Oracle's 1 core /
# 6 GB shape) gets 3500m, measured there: the model with its three slots uses 2.2 GB. The small model gets 2g.
CAP=""
if grep -q "FILE='gemma-3-1b" "$BIN/ani-chat"; then CAP=2g
elif [ "$MEM_KB" -lt 7600000 ]; then CAP=3500m
fi
grep -q "^IMAGE=.*KEYNAME=" "$BIN/ani-chat" && grep -q "^GOV_IMAGE=.*GOVDIR=" "$BIN/ani-chat" ||
  { echo "ANI's launcher is not the kind server mode needs; install ANI again."; exit 1; }
{
  echo '#!/bin/sh'
  echo '# ANI in server mode (SERVER.md). Started by the ani.service unit of this user; made by server.sh.'
  grep "^IMAGE=.*KEYNAME=" "$BIN/ani-chat" | head -n 1     # this install's settings, as the chat launcher has them
  grep "^GOV_IMAGE=.*GOVDIR=" "$BIN/ani-chat" | head -n 1
  echo 'export IMAGE FILE VOLUME MEMORY KEYNAME GOV_IMAGE GOVDIR'
  # The memory key stays with the person (Phil 2026-12-24, task 763be999): never on this server's disk. The owner's
  # own paired device opens memory after each start (run_pod.sh, unlock.py). `ani-server key` says where it is.
  echo '[ "${1:-}" = key ] && { shift; exec sh "$GOVDIR/server_key.sh" "$@"; }'
  echo 'export ANI_SERVER=1 ANI_NO_KEYRING=1 ANI_KEY_MODE=person ANI_API_BIND="${ANI_API_BIND:-auto}"'
  [ -n "$CAP" ] && echo "export ANI_MODEL_MEMORY=\"\${ANI_MODEL_MEMORY:-$CAP}\""
  # Keeping itself current (task 4b7a9496, governor/server_upgrade.sh): a newer SIGNED version installs by itself
  # when automatic upgrades are on, before ANI starts (memory is locked then anyway) or while it runs with memory
  # still locked. A version that was installed and never answers is put back, from the copy kept of the older one.
  echo "SELF='$BIN/ani-server'; CHAT='$BIN/ani-chat'"
  echo 'P="$GOVDIR.previous"'
  echo 'if [ -f "$P/unproven" ] && [ -f "$P/server_upgrade.sh" ]; then sh "$P/server_upgrade.sh" trial "$SELF" "$CHAT"; [ $? != 10 ] || exec "$SELF"'
  echo 'elif [ -f "$GOVDIR/server_upgrade.sh" ]; then sh "$GOVDIR/server_upgrade.sh" start "$SELF" "$CHAT"; [ $? != 10 ] || ANI_UPGRADED=1 exec "$SELF"; fi'
  echo 'export ANI_LAUNCHER="$CHAT" ANI_SERVER_SELF="$SELF"'
  echo 'exec sh "$GOVDIR/run_pod.sh"'
} > "$BIN/ani-server"
chmod +x "$BIN/ani-server"
# The same rule for a chat in a terminal on this server (ani-chat asks for the key instead of keeping it here).
CONFDIR="${XDG_CONFIG_HOME:-$HOME/.config}/ani"; [ -n "${ANI_TEST_DEST:-}" ] && CONFDIR="$ANI_TEST_DEST/.config/ani"
mkdir -p "$CONFDIR" && : > "$CONFDIR/key-with-person"

mkdir -p "$UNITDIR"
cat > "$UNITDIR/ani.service" <<EOF
[Unit]
Description=ANI (Agentic Node Interface) server
After=network-online.target

[Service]
ExecStart=$BIN/ani-server
ExecStopPost=-/bin/sh -c 'podman pod rm -f ani; podman rm -f ani-model'
Restart=on-failure
RestartSec=30
KillMode=mixed
TimeoutStopSec=90
SuccessExitStatus=130 143

[Install]
WantedBy=default.target
EOF
[ -n "${ANI_TEST_DEST:-}" ] && { echo "ani-server and ani.service written (test)."; exit 0; }

say "Starting ANI as a service (it starts again by itself after a restart of this server)"
# Linger: this user's services run with nobody logged in. Most systems let a user switch it on for themselves.
loginctl enable-linger "$(id -un)" >/dev/null 2>&1 || sudo loginctl enable-linger "$(id -un)" >/dev/null 2>&1 ||
  echo "Note: could not switch on 'linger'; ANI will stop when you log out. Run: sudo loginctl enable-linger $(id -un)"
systemctl --user daemon-reload
systemctl --user enable ani.service >/dev/null 2>&1 || true
systemctl --user restart ani.service || { echo "ANI's service did not start. See: journalctl --user -u ani"; exit 1; }

# Wait for the API to answer (asked inside its own container, so no curl is needed here).
printf 'Waiting for ANI to answer'
i=0; UP=0
while [ $i -lt 60 ]; do
  if podman exec ani-api python3 -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8790/v1/version", timeout=5)' >/dev/null 2>&1; then UP=1; break; fi
  [ $i -lt 6 ] || systemctl --user is-active ani.service >/dev/null 2>&1 || break
  printf '.'; i=$((i+1)); sleep 5
done
echo
[ "$UP" = 1 ] || { echo "ANI did not answer. See: journalctl --user -u ani"; exit 1; }
ADDR=$(podman port ani-api 2>/dev/null | sed -n 's/.*-> *//p' | head -n 1)
ADDR=${ADDR%:*}; ADDR=${ADDR:-127.0.0.1}

say "Ready. ANI is running on this server."
if [ "$ADDR" = 127.0.0.1 ]; then
  cat <<EOF
Nothing is open to the internet: ANI's page listens on this server only (127.0.0.1:$PORT).
Two ways to reach it (SERVER.md has the details):

  From a computer   ssh -L $PORT:127.0.0.1:$PORT $(id -un)@THIS-SERVER
                    then open http://localhost:$PORT/ in your browser
  From a phone      put Tailscale on this server and on the phone (free; SERVER.md, "From your phone"),
                    then run:  systemctl --user restart ani
EOF
else
  cat <<EOF
ANI's page is on your own Tailscale network only, not on the internet:

  http://$ADDR:$PORT/      open it on any of your devices that is signed in to your Tailscale
EOF
fi
cat <<EOF

To connect a device, run this here and type the 6-digit code into the page:

  $BIN/ani-pair

Your memory key stays with you, not on this server. The first device you pair (the owner's) makes it or asks
for it; keep a copy somewhere safe. After every start of this server that device opens ANI's memory again.
EOF
"$BIN/ani-server" key | sed 's/^/  /'
cat <<EOF

The first answer after a start can take a minute or two; after that, expect about 10 to 15 seconds on a small server.
See how it is doing:  systemctl --user status ani      Stop it:  systemctl --user stop ani
EOF
