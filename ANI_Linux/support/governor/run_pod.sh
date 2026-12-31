#!/bin/sh
# Starts ANI as one Podman pod with two containers:
#   governor  this folder's image: owns the memory volume and its key, runs the checks, gates every message
#   model     the llama.cpp server with Gemma, BOXED (SECURITY-LAYER-V1.md part 1): outside the pod, no network at
#             all, read-only, no capabilities, non-root, memory/CPU capped, weights read-only. It listens only on a
#             Unix socket in this run's private tmpfs folder, which only the governor and the API share with it.
# Settings (the installer will write these; the names below are the defaults):
#   POD, GOV_IMAGE, IMAGE, FILE, VOLUME, MEMORY, KEYNAME
#   ANI_PERMISSIONS="internet=off"   test switch only: overrides the person's settings file
#   ANI_NETWORK=none                 test switch only: start the pod with no network ("network down")
#   ANI_TAILSCALE=1                  add the Tailscale container (links ANI nodes); signs in by a login link ANI
#                                    shows (no key); ANI_TS_AUTHKEY is an optional override for headless installs
# The pod is on the network by default, on purpose (Phil, 2026-12-13); the model is not in the pod and has no network.
#   ANI_MODEL_MEMORY (default 6g), ANI_MODEL_CPUS (default: all cores) cap the model container.
#   ANI_SERVER=1                     server mode (SERVER.md): no chat window. The model, the API and its page run
#                                    until stopped; the `ani-server` program and its systemd user unit start it so.
#   ANI_API_BIND=ADDRESS             the address the API is published on (default 127.0.0.1). "auto" (server mode):
#                                    this computer's own Tailscale address when it has one, else 127.0.0.1. Only
#                                    loopback or this computer's own Tailscale address is accepted: never the home
#                                    network, never a public address (plain HTTP; see api_bind below).
# The governor and API containers run with a read-only root, no capabilities and no-new-privileges. They stay the
# container's root user, which rootless Podman maps to the person's own unprivileged account with zero capabilities
# here: that keeps their existing memory volume readable without changing its owner (decision, task 839e2355).
#
# ANI's memory key lives in the desktop keyring (Secret Service, through secret-tool), under app=ani key=$KEYNAME.
# For each run it is written to a private file on tmpfs ($XDG_RUNTIME_DIR, else /dev/shm), mounted read-only into
# the governor, and deleted when the chat closes: never on disk, never in an environment variable.
# A key in Podman's own secret store (earlier versions) is copied into the keyring, checked, then removed there.
# No keyring (secret-tool missing, or no Secret Service, as over ssh): the key stays in, or is made in, Podman's
# secret store as before, so the memory keeps working; it moves to the keyring at the next start that has one.
# A key is made only when there is no memory yet. Nothing here ever deletes memory.
#
# Key with the person (server mode; Phil 2026-12-24 14:25, task 763be999): on a server the key is never kept on
# the server's disk; the server holds only the encrypted memory. server.sh writes ~/.config/ani/key-with-person
# (or ANI_KEY_MODE=person). Then no key is read from or put in any store here. ani-server starts with memory
# locked and an empty RAM-only folder ($RUN/unlock, tmpfs) mounted into the API; the owner's own paired device
# sends the key (POST /v1/unlock, unlock.py), the API keeps it in that folder until ANI stops, and the start-up
# pass then runs with it. A chat in a terminal on that server asks for the key (not shown) and keeps it the same
# way. A key an earlier version left in Podman's store on such a server still works, with a warning at every
# start, until the person moves it to their device with `ani-server key move` (server_key.sh).
#
# Rogue-AI hook (SECURITY-LAYER-V1.md part 4): while the chat is open, event_check.sh (next to this file) counts the
# governor's warning signs in the memory volume once a minute and stops the model container above the limit
# (ANI_EVENT_LIMIT, default 20 an hour), saying what it saw. ANI_EVENT_CHECK=0 turns the watcher off (tests only).
#
# Permissions: the person sets them with the ani-permissions program (permissions.sh, next to this file); ANI never
# sets its own. They are read at every start: internet on/off goes to the governor as ANI_PERMISSIONS, and each
# folder the person allowed is mounted read-only into the governor at /files/<name>. When ani-permissions changes
# them while the chat is open, it stops the governor, and the loop below starts ANI again with the new settings.
#
# Restarting by itself (Phil 2026-12-24, task 1aa8882e; selfrestart.py and upgrade.sh): while the chat is open,
# `upgrade.sh watch` looks for a newer ANI and tells the governor through a folder it can only read. When the person
# says yes, the governor closes with 44 and the loop below upgrades (upgrade.sh checks everything itself) or starts
# the same version again. Needs ANI_LAUNCHER, set by launch.sh; without it there is no watcher. Not in server mode:
# a server has no chat to ask in, so it takes signed versions by itself when automatic upgrades are on
# (server_upgrade.sh, task 4b7a9496).
HERE=$(cd "$(dirname "$0")" && pwd)
POD=${POD:-ani}
GOV_IMAGE=${GOV_IMAGE:-localhost/ani-governor:latest}
# Third-party images run only by digest (SIGNING-V1.md item 4): a tag can be moved, a digest cannot. The list lives in
# manifest.json "images", so the governor's own signature covers which images run. pin NAME prints that entry. A
# launcher from before the pins names the model by tag alone: the same name with its pinned digest is used instead.
# tailscale:stable is pinned too; it moves only when a new ANI version is published with a new digest.
pin() { sed -n 's/^ *"'"$1"'": *"\([^"]*@sha256:[0-9a-f]\{64\}\)".*/\1/p' "$HERE/manifest.json" | head -n 1; }
IMAGE=${IMAGE:-$(pin model)}
case "$IMAGE" in *@sha256:*) ;; *) [ "${IMAGE}@" = "$(pin model | sed 's/sha256:.*//')" ] && IMAGE=$(pin model) ;; esac
SEARCH_IMAGE=${SEARCH_IMAGE:-$(pin search)}
TS_IMAGE=${TS_IMAGE:-$(pin tailscale)}
FILE=${FILE:-gemma-3n-E2B-it-Q4_K_M.gguf}
VOLUME=${VOLUME:-ani-models}; MEMORY=${MEMORY:-ani-memory}; KEYNAME=${KEYNAME:-ani-memory-key}

# The model's box (part 1). ani-permissions show reads it from here (ANI_PRINT_BOX=1) when ANI is not open, so what
# the person is shown is what the next start really uses.
MUID=65534   # the model's own user and group inside its box (nobody); the governor joins the group to use the socket
MODEL_NET=none
BOX="--read-only --read-only-tmpfs=false --cap-drop=all --security-opt no-new-privileges"
if [ -n "${ANI_PRINT_BOX:-}" ]; then
  ro=0; caps=all; nnp=0
  case " $BOX " in *" --read-only "*) ro=1 ;; esac
  case " $BOX " in *" --cap-drop=all "*) caps=0 ;; esac
  case " $BOX " in *" no-new-privileges "*) nnp=1 ;; esac
  echo "net=$MODEL_NET ro=$ro caps=$caps nnp=$nnp user=$MUID"; exit 0
fi
# The governor image. A signed install (governor.ref, written by install.sh/upgrade.sh) pulls its signed digest again
# if the image is gone (the same digest whose signature was checked; a digest cannot be moved), never builds; only a
# development install builds it here.
GREF=$(cat "$HERE"/governor.ref 2>/dev/null)
if ! podman image exists "$GOV_IMAGE"; then
  case "$GREF" in
    ghcr.io/agentic-node-interface/ani-governor@sha256:*) { podman pull -q "$GREF" && podman tag "$GREF" "$GOV_IMAGE"; } >/dev/null || exit 1 ;;
    *) podman build -q -t "$GOV_IMAGE" -f "$HERE/Containerfile" "$HERE" >/dev/null || exit 1 ;;
  esac
fi
z=$(date +%z); zs=${z%????}; zh=${z#?}; zm=${zh#??}; zh=${zh%??}
if [ "$zs" = "-" ]; then ZONE="LOC$zh:$zm"; else ZONE="LOC-$zh:$zm"; fi
# The zone's name (America/Toronto), only to pick help lines for the right country (gate.py help_lines). Empty if unknown.
PLACE=$(readlink /etc/localtime 2>/dev/null | sed -n 's|.*/zoneinfo/||p')
[ -n "$PLACE" ] || PLACE=$(head -n 1 /etc/timezone 2>/dev/null)
case "$PLACE" in *[!A-Za-z0-9_/+-]*) PLACE= ;; esac
if [ -t 0 ]; then TTY="-it"; else TTY="-i"; fi
podman volume exists "$MEMORY" 2>/dev/null || podman volume create "$MEMORY" >/dev/null
in_podman() { podman secret inspect "$KEYNAME" >/dev/null 2>&1; }
# The keyring is usable when secret-tool exists and a session bus is there to reach the Secret Service.
keyring() {
  [ -z "${ANI_NO_KEYRING:-}" ] && command -v secret-tool >/dev/null 2>&1 &&
  { [ -n "${DBUS_SESSION_BUS_ADDRESS:-}" ] || [ -S "${XDG_RUNTIME_DIR:-/nonexistent}/bus" ]; }
}
# Stored as ONE line, "b64:" + base64: a raw age key file has line breaks, and a multi-line secret corrupts a
# plaintext (no-password) GNOME login.keyring so the whole keyring fails to load at the next login (2026-12-16,
# task 49236433). kr_get still reads an older raw value; the loop below rewrites it in the one-line form.
kr_raw() { timeout 15 secret-tool lookup app ani key "$KEYNAME" 2>/dev/null; }
kr_get() { v=$(kr_raw); case "$v" in b64:*) printf '%s' "${v#b64:}" | base64 -d 2>/dev/null ;; *) printf '%s' "$v" ;; esac; }
kr_put() { v=$(cat); printf 'b64:%s' "$(printf '%s' "$v" | base64 | tr -d '\n')" |
  timeout 15 secret-tool store --label="ANI memory key" app ani key "$KEYNAME" 2>/dev/null; }
memory_files() { podman run --rm --network none -v "$MEMORY:/memory:ro" --entrypoint sh "$GOV_IMAGE" \
  -c 'ls /memory/*.age >/dev/null 2>&1'; }
NET=""; [ "${ANI_NETWORK:-}" = none ] && NET="--network none"
CONF=${ANI_PERMISSIONS_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/ani/permissions}
export ANI_PERMISSIONS_FILE="$CONF"
q() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }   # shell-quote one word
# Sets PERMS (for the governor) and FMOUNT (quoted -v options, one per allowed folder, read-only).
# The settings a running ANI was started with. "upgrades" is left out: upgrade.sh reads it each time it looks, and it
# can change while the chat is open ("always keep me updated"), which must not look like a reason to start again.
snap() { grep -v '^upgrades=' "$CONF" 2>/dev/null; }
permissions() {
  PERMS=${ANI_PERMISSIONS:-$(sh "$HERE/permissions.sh" settings)}
  FMOUNT=""; USED=" "
  [ -n "${ANI_PERMISSIONS:-}" ] && return
  while IFS= read -r d; do
    [ -n "$d" ] && [ -d "$d" ] || continue        # a folder that was moved or deleted is skipped, not an error
    n=$(basename "$d" | tr -c 'A-Za-z0-9._\n-' '_'); m=$n; i=2
    while case "$USED" in *" $m "*) true ;; *) false ;; esac; do m="$n-$i"; i=$((i+1)); done
    USED="$USED$m "
    FMOUNT="$FMOUNT -v $(q "$d:/files/$m:ro")"
  done <<EOF
$(sh "$HERE/permissions.sh" folders)
EOF
  [ -n "$FMOUNT" ] && FMOUNT="--security-opt label=disable$FMOUNT"   # SELinux: read the folder without relabelling it
}
SERVER=0; [ "${ANI_SERVER:-0}" = 1 ] && SERVER=1
KEYMODE=${ANI_KEY_MODE:-}
[ -z "$KEYMODE" ] && [ -f "${XDG_CONFIG_HOME:-$HOME/.config}/ani/key-with-person" ] && KEYMODE=person
[ "$KEYMODE" = person ] || KEYMODE=computer
# A chat started while ANI runs here as a server would remove the server's pod. Say so instead, change nothing.
if [ "$SERVER" = 0 ] && [ "$(podman pod inspect --format '{{index .Labels "ani.server"}}' "$POD" 2>/dev/null)" = 1 ]; then
  echo "ANI is running as a server on this computer. Use its page (run ani-pair for a code to connect a device)."
  echo "To chat in this window instead, stop the server first:  systemctl --user stop ani"
  exit 1
fi
# The address the API is published on. auto: the host's own Tailscale address, waited for at boot (tailscaled may
# come up after this). With userspace Tailscale no interface holds that address and Tailscale hands inbound tailnet
# connections to 127.0.0.1 itself, so loopback is right there too. No Tailscale, or not signed in: loopback.
#
# Only two kinds of address are ever published (Phil 2026-12-24, task 9735f868: a person on another computer must
# never get at ANI's memory; the person's own paired devices may): this computer's loopback, and this computer's
# own Tailscale address. The API is plain HTTP, so on any other address (the home network, a public one) every
# question, every answer made from memory and the paired program's token would cross the network readable by
# other computers on it. Tailscale and an ssh tunnel encrypt the way in. ANI_API_LAN=1 (plain HTTP on the home
# network, earlier versions) is therefore gone, and an ANI_API_BIND that is neither kind is refused, loudly.
ts_own() { command -v tailscale >/dev/null 2>&1 && tailscale ip 2>/dev/null | grep -qxF "$1"; }
api_bind() {
  b=${ANI_API_BIND:-127.0.0.1}
  [ "${ANI_API_LAN:-0}" = 1 ] && {
    echo "ANI: ANI_API_LAN is no longer used. A home network is not encrypted, so another computer on it could read" >&2
    echo "     your chats with ANI. ANI's page stays on this computer. To reach it from your own phone or computer," >&2
    echo "     use Tailscale or an ssh tunnel (SERVER.md)." >&2; }
  if [ "$b" = auto ]; then
    b=127.0.0.1
    if command -v tailscale >/dev/null 2>&1; then
      i=0; ts=""
      while [ $i -lt 12 ]; do
        ts=$(tailscale ip -4 2>/dev/null | head -n 1); [ -n "$ts" ] && break
        i=$((i+1)); sleep 5
      done
      [ -n "$ts" ] && ip -4 addr 2>/dev/null | grep -q "inet $ts/" && { b=$ts; printf '%s' "$b"; return; }
    fi
  fi
  case "$b" in *[!0-9a-fA-F.:]*|"") echo "ANI: '$b' is not an address (ANI_API_BIND); using 127.0.0.1." >&2; b=127.0.0.1 ;; esac
  case "$b" in
  127.*|::1) ;;
  *) ts_own "$b" || {
       echo "ANI: $b is not this computer's own Tailscale address (ANI_API_BIND), so ANI's page is not opened there:" >&2
       echo "     other computers on that network could read your chats. Using 127.0.0.1." >&2; b=127.0.0.1; } ;;
  esac
  printf '%s' "$b"
}
# Server mode: three cached slots, one per kind of model call the governor makes for a message (tool pick, intent,
# answer), so a small server re-reads no fixed prompt text: about 10 s a message on one Arm core instead of 90.
MODEL_ARGS="-c 4096"; [ "$SERVER" = 1 ] && MODEL_ARGS="-c 12288 -np 3 --swa-full"
MODEL_ARGS=${ANI_MODEL_ARGS:-$MODEL_ARGS}
RUN=""; WATCH=""; LOOK=""; AW=""; MCW=""; UNLOCK=""; SLOOK=""
cleanup() { trap "" HUP INT TERM   # a second signal must not cut the clean-up short
  [ -n "$LOOK" ] && { kill "$LOOK" 2>/dev/null; proven; }
  [ -n "$WATCH" ] && kill "$WATCH" 2>/dev/null; [ -n "$AW" ] && kill "$AW" 2>/dev/null
  [ -n "$MCW" ] && kill "$MCW" 2>/dev/null; [ -n "$SLOOK" ] && kill "$SLOOK" 2>/dev/null
  podman pod rm -f "$POD" >/dev/null 2>&1; podman rm -f "$POD-model" >/dev/null 2>&1
  podman rm -f "$POD-discovery" >/dev/null 2>&1   # one name per call: Podman 4.9 removes nothing if one is missing
  [ -n "$RUN" ] && { podman unshare rm -rf "$RUN/model" 2>/dev/null; rm -f "$RUN/key" "$RUN/searxng.yml" "$RUN/api.rc"
    [ -d "$RUN/restart" ] && rm -rf "$RUN/restart"; [ -d "$RUN/modelctl" ] && rm -rf "$RUN/modelctl"
    rm -f "$RUN/unlock/key" "$RUN/unlock/key.try" "$RUN/server-upgrade"; rmdir "$RUN/unlock" "$RUN" 2>/dev/null; }; }
# The version just installed can chat: the one before it is no longer needed to come back (upgrade.sh trial).
proven() { [ -f "$RUN/restart/out/ready" ] && rm -f "$HERE.previous/unproven" "$RUN/restart/out/ready"; return 0; }
mkrun() { [ -z "$RUN" ] && { RUN=$(mktemp -d "${XDG_RUNTIME_DIR:-/dev/shm}/ani.XXXXXX") || exit 1; chmod 700 "$RUN"; }; return 0; }
# One ANI per computer (Phil 2026-12-24, "it keeps going away"): a second start used to force-remove the running
# pod below, which closed the open chat window without a word. Now a second start says so and leaves it alone.
# This check runs before the EXIT trap, so leaving here never removes the other window's pod.
# Only while the script that started that pod is still alive (task 62eaad11): a chat that was killed (a crash, a
# logout) leaves its containers up with nobody to close them, and ANI then refused to open until the computer was
# restarted. The pod carries its starter's process number and run folder as labels; a pod whose starter is gone is
# cleaned up, its key file with it, and ANI starts. A pod with no label (an earlier version) counts as open while
# any other run_pod.sh of this person runs. No ps here, or any doubt: it counts as open.
running() { [ "$(podman inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; }
pod_label() { podman pod inspect --format "{{index .Labels \"$1\"}}" "$POD" 2>/dev/null | head -n 1; }
starter_alive() {
  command -v ps >/dev/null 2>&1 || return 0
  o=$(pod_label ani.starter)
  case "$o" in
    ""|*[!0-9]*) ps -A -o pid= -o ppid= -o args= | awk -v me=$$ '$1 != me && $2 != me && /run_pod\.sh/ { f = 1 } END { exit !f }' ;;
    *) ps -p "$o" -o args= 2>/dev/null | grep -q 'run_pod\.sh' ;;
  esac
}
if [ "${ANI_FORCE_RESTART:-0}" != 1 ] && { running "$POD-governor" || running "$POD-api"; }; then
  if starter_alive; then
    echo "ANI is already open on this computer (another chat window, or ANI's server). Use that one, or close it"
    echo "and start ANI again."
    exit 0
  fi
  echo "ANI was still running from a window that is gone. Closing that one and starting again..."
  old=$(pod_label ani.run)
  case "$old" in *..*) ;; "${XDG_RUNTIME_DIR:-/dev/shm}"/ani.??????) [ -d "$old" ] && [ -O "$old" ] && RUN=$old ;; esac
  (cleanup); RUN=""
fi
# Key with the person, a chat in this terminal: ask for the key (not shown), or make one for new memory and show it
# ONCE for the person to keep. Sets KEY; empty = chat without memory (memory says it is locked, nothing is changed).
ask_key() {
  if memory_files; then
    [ -t 0 ] || return 0
    printf '%s\n' "ANI keeps its memory key with you, not on this server. Paste it and press Enter (it is not shown)," \
      "or just press Enter to chat without memory."
    stty -echo 2>/dev/null; IFS= read -r KEY || KEY=""; stty echo 2>/dev/null; echo
    KEY=$(printf '%s' "$KEY" | grep -o 'AGE-SECRET-KEY-1[0-9A-Z]\{58\}' | head -n 1)
  else
    KEY=$(podman run --rm --network none --entrypoint age-keygen "$GOV_IMAGE" 2>/dev/null | grep -o 'AGE-SECRET-KEY-1[0-9A-Z]\{58\}')
    [ -n "$KEY" ] || return 0
    printf '%s\n' "ANI made a key for its memory. It is NOT kept on this server: save it now where only you can get" \
      "at it (a password manager), and give it to ANI's page on your own device. Without it the memory cannot be read." "" "  $KEY" ""
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM
trap 'exit 129' HUP      # the window was closed: without this the shell dies with no clean-up and the pod stays up

while :; do
  KEY=""; SECRET=""; MOUNT=""
  if [ "$KEYMODE" = person ]; then
    if in_podman; then
      echo "Warning: an earlier ANI kept your memory key on this server's disk (Podman's store). Anyone who can get at" >&2
      echo "         this server could read your memory. Move it to your own device:  ani-server key move" >&2
    elif [ "$SERVER" = 1 ]; then
      # RAM only, empty at every start of the service; kept across the permission-change restarts below.
      mkrun; UNLOCK="$RUN/unlock"; mkdir -p "$UNLOCK" && chmod 700 "$UNLOCK" || exit 1
      MOUNT="-v $UNLOCK:/run/ani-unlock:z -e ANI_KEY_MODE=person -e ANI_KEY_FILE=/run/ani-unlock/key -e ANI_HELD_FILE=/run/ani-unlock/held"
    elif [ -z "$RUN" ] || [ ! -f "$RUN/key" ]; then
      ask_key
    fi
  elif keyring; then
    KEY=$(kr_get)
    if [ -n "$KEY" ]; then case "$(kr_raw)" in b64:*) ;; *)
      # Older raw (multi-line) value: rewrite it one-line, keep using it whatever the rewrite's outcome.
      printf '%s\n' "$KEY" | kr_put && [ "$(kr_get)" = "$KEY" ] || echo "Note: could not rewrite ANI's keyring entry in the one-line form." ;;
    esac; fi
    if [ -z "$KEY" ] && in_podman; then
      # Earlier versions kept the key in Podman's secret store: move it to the keyring, checked first.
      OLD=$(podman secret inspect --showsecret --format '{{.SecretData}}' "$KEYNAME" 2>/dev/null)
      if [ -n "$OLD" ] && printf '%s\n' "$OLD" | kr_put && [ "$(kr_get)" = "$OLD" ]; then
        podman secret rm "$KEYNAME" >/dev/null 2>&1
        KEY=$OLD
      fi
    fi
    if [ -z "$KEY" ] && ! in_podman && ! memory_files; then
      NEWKEY=$(podman run --rm --network none --entrypoint age-keygen "$GOV_IMAGE" 2>/dev/null)
      if [ -n "$NEWKEY" ] && printf '%s\n' "$NEWKEY" | kr_put && [ "$(kr_get)" = "$NEWKEY" ]; then KEY=$NEWKEY; fi
      NEWKEY=""
    fi
  fi
  if [ "$KEYMODE" = computer ] && [ -z "$KEY" ] && ! in_podman && ! memory_files; then
    # No keyring here: the key goes to Podman's secret store, as in earlier versions (moved at a later start).
    echo "Note: this computer has no keyring open, so ANI keeps its memory key in Podman's store for now."
    podman run --rm --network none --entrypoint age-keygen "$GOV_IMAGE" 2>/dev/null \
      | podman secret create "$KEYNAME" - >/dev/null
  fi
  if [ -n "$KEY" ]; then
    # This run only: a private tmpfs file, read-only in the governor, deleted when the chat closes.
    mkrun
    (umask 077; printf '%s\n' "$KEY" > "$RUN/key") || exit 1
    MOUNT="-v $RUN/key:/run/secrets/ani-memory-key:ro,z"
  elif [ "$KEYMODE" = person ] && [ -n "$RUN" ] && [ -f "$RUN/key" ]; then
    MOUNT="-v $RUN/key:/run/secrets/ani-memory-key:ro,z"      # the key typed at an earlier start of this chat
  elif in_podman; then
    # --read-only (part 1) leaves runc nowhere to create /run/secrets/<name>, even when the image has the file: the
    # start failed with "make mountpoint ... read-only file system" (gonk, podman 4.9, 2026-12-18). A small private
    # tmpfs at /run/secrets gives the secret a mount point; the root filesystem stays read-only.
    SECRET="--tmpfs /run/secrets:size=64k,mode=0700 --secret $KEYNAME,target=ani-memory-key"
  fi
  KEY=""; OLD=""
  podman pod rm -f "$POD" >/dev/null 2>&1; podman rm -f "$POD-model" >/dev/null 2>&1
  # shellcheck disable=SC2086
  # The API is on this computer's loopback, or on its own Tailscale address (api_bind above); every call but
  # /v1/version and /v1/pair still needs a paired client's token, see PAIRING.md.
  API_BIND=$(api_bind); [ -n "$API_BIND" ] && API_BIND="$API_BIND:"
  API_PORT=""; [ "${ANI_API:-1}" = 1 ] && [ -z "$NET" ] && API_PORT="-p ${API_BIND}${ANI_API_PORT:-8790}:8790"
  LABEL=""; RESTART=""
  # Server mode: the pod says so (the check above), and a model the system killed for memory is started again.
  # A model stopped on purpose (the rogue-AI hook, podman stop) stays stopped.
  [ "$SERVER" = 1 ] && { LABEL="--label ani.server=1"; RESTART="--restart on-failure:3"; }
  mkrun
  podman pod create --name "$POD" $LABEL $NET $API_PORT --label "ani.starter=$$" --label "ani.run=$RUN" >/dev/null || exit 1
  # The model's socket folder: fresh each start, owned by the model's user, group-readable for the governor only.
  podman unshare rm -rf "$RUN/model" 2>/dev/null; mkdir "$RUN/model" || exit 1
  podman unshare chown "$MUID:$MUID" "$RUN/model" && podman unshare chmod 750 "$RUN/model" || exit 1
  SOCK="-v $RUN/model:/sock:z -e ANI_MODEL_SOCKET=/sock/model.sock --group-add $MUID"
  # shellcheck disable=SC2086
  podman run -d --name "$POD-model" --network "$MODEL_NET" $BOX $RESTART --user "$MUID:$MUID" --pids-limit 256 \
    --memory "${ANI_MODEL_MEMORY:-6g}" --cpus "${ANI_MODEL_CPUS:-$(nproc)}" \
    -v "$VOLUME:/models:ro" -v "$RUN/model:/sock:z" --entrypoint sh "$IMAGE" \
    -c 'umask 117; rm -f /sock/model.sock; f=$1; shift; exec /app/llama serve -m "/models/$f" "$@" --host /sock/model.sock --log-disable' sh "$FILE" $MODEL_ARGS \
    >/dev/null || exit 1
  # Model server restart on the governor's request (model_restart.sh, task 6e92c5f1): fresh at each start, in chat and
  # server mode alike. The governor writes only in "out"; the answer comes back in "in", which it can only read.
  MCMOUNT=""
  if [ -f "$HERE/model_restart.sh" ]; then
    rm -rf "$RUN/modelctl"; mkdir -p "$RUN/modelctl/in" "$RUN/modelctl/out" || exit 1
    MCMOUNT="-v $RUN/modelctl/in:/modelctl/in:ro,z -v $RUN/modelctl/out:/modelctl/out:z -e ANI_MODELCTL_IN=/modelctl/in -e ANI_MODELCTL_OUT=/modelctl/out"
    POD="$POD" MODELCTL_IN="$RUN/modelctl/in" MODELCTL_OUT="$RUN/modelctl/out" \
      sh "$HERE/model_restart.sh" watch </dev/null >/dev/null 2>&1 &
    MCW=$!
  fi
  # The host's link right now (wired / Wi-Fi name), for the internet tool's record. The pod cannot choose it.
  LINK=$(nmcli -t -f TYPE,STATE,CONNECTION dev status 2>/dev/null | awk -F: '$2=="connected" && ($1=="ethernet"||$1=="wifi"){print ($1=="ethernet"?"wired":"Wi-Fi ")$3; exit}')
  if [ "${ANI_SEARCH:-1}" = 1 ]; then
    # web_search: the official SearXNG image (AGPL, github.com/searxng/searxng), on the pod's loopback only (port
    # 8888). Its secret key is made fresh at each start and kept in this run's private tmpfs folder.
    sed "s/replaced-at-start/$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')/" "$HERE/searxng/settings.yml" > "$RUN/searxng.yml"
    podman run -d --pod "$POD" --name "$POD-search" -e GRANIAN_HOST=127.0.0.1 -e GRANIAN_PORT=8888 \
      -v "$RUN/searxng.yml:/etc/searxng/settings.yml:ro,z" \
      "$SEARCH_IMAGE" >/dev/null || echo "Note: web search did not start."
  fi
  # Test runs only: ANI_CAPTURE_DIR=<host folder> writes training rows (capture.py) to <folder>/exchanges.jsonl.
  CAPMOUNT=""; [ -n "${ANI_CAPTURE_DIR:-}" ] && CAPMOUNT="-v $ANI_CAPTURE_DIR:/capture:z -e ANI_CAPTURE=/capture/exchanges.jsonl"
  TSMOUNT=""
  if [ -n "${ANI_TAILSCALE:-}" ]; then
    # The governor reads Tailscale's status (which ANI nodes are up) through its socket, shared in a pod volume.
    TSMOUNT="-v ${TS_RUN_VOLUME:-ani-tsrun}:/tsrun"
    # Tailscale links ANI nodes (Phil, 2026-12-14). A third container in the pod joins the tailnet as
    # ani-<this computer>. Safe default until Phil decides who may reach it: userspace mode (no changes to
    # the host's network), nothing served or advertised, no routes accepted, so the tailnet sees the node
    # but can reach nothing in the pod. Login state stays in its own volume, so it signs in only once.
    # No key needed (Phil, 2026-12-14: ANI joins by itself): ANI shows Tailscale's login link in the chat, in
    # the tailscale tool and at GET /v1/tailscale; the person opens it and signs in to their own Tailscale.
    # ANI_TS_AUTHKEY (or TS_AUTHKEY) is an optional override for installs with nobody to click the link.
    podman run -d --pod "$POD" --name "$POD-tailscale" -v "${TS_VOLUME:-ani-tailscale}:/var/lib/tailscale" \
      -v "${TS_RUN_VOLUME:-ani-tsrun}:/tsrun" -e TS_SOCKET=/tsrun/tailscaled.sock \
      -e TS_USERSPACE=true -e TS_STATE_DIR=/var/lib/tailscale -e TS_ACCEPT_DNS=false \
      -e "TS_HOSTNAME=${TS_HOSTNAME:-ani-$(hostname -s)}" -e "TS_AUTHKEY=${ANI_TS_AUTHKEY:-${TS_AUTHKEY:-}}" \
      -e "TS_EXTRA_ARGS=--accept-routes=false --shields-up" \
      "$TS_IMAGE" >/dev/null || echo "Note: Tailscale did not start; ANI runs without it."
  fi
  DISCMOUNT=""
  # (Not in server mode: a server in a data centre has no home network to announce itself on.)
  if [ "${ANI_DISCOVERY:-1}" = 1 ] && [ -z "$NET" ] && [ "$SERVER" = 0 ]; then
    # Local discovery (v1 node linking, Phil 2026-12-14): advertises this ANI as _ani._tcp.local (LOCKED name, see
    # DISCOVERY.md) and lists the other ANIs on the home network. mDNS is multicast, which cannot leave the pod's
    # private network, so this one small container runs on the HOST network, outside the pod. It only speaks mDNS
    # (UDP 5353); it serves nothing else. Its list goes to the governor through a shared volume.
    DISC_VOLUME=${DISC_VOLUME:-ani-discovery}
    podman rm -f "$POD-discovery" >/dev/null 2>&1
    podman run -d --rm --network host --name "$POD-discovery" -e "ANI_NODE=$(hostname -s)" \
      -e "ANI_API_PORT=${ANI_API_PORT:-8790}" -v "$DISC_VOLUME:/discovery" --entrypoint python3 "$GOV_IMAGE" \
      /governor/discovery.py >/dev/null || echo "Note: local discovery did not start; ANI runs without it."
    DISCMOUNT="-v $DISC_VOLUME:/discovery:ro"
  fi
  # Pairing (PAIRING.md): the console makes the codes, the API checks them and the tokens. Shared volume, both read-write.
  PAIRMOUNT="-v ${PAIR_VOLUME:-ani-pairing}:/pairing"
  permissions; SNAP=$(snap)      # before the API starts: it needs $PERMS too
  # The API's memory mount is read-only, so its events and log went nowhere (task 48853b78): every refusal and
  # jailbreak count over the API was lost and ani-events saw the console only. It gets one small folder of its own
  # to append to; event_check.sh counts that file together with the console's.
  APILOG="-v ${API_LOG_VOLUME:-ani-api-log}:/apilog -e ANI_EVENTS_FILE=/apilog/events.jsonl -e ANI_LOG=/apilog/governor-api.log -e ANI_BUSY_FILE=/apilog/busy"
  # Phone questions are remembered (task 91321124). The API never writes a person's memory files: /memory stays
  # read-only for it. It saves each turn in /memory/unresolved, the ONE folder it may write, and the one writer moves
  # it into the person's day file: the chat window while it is open, and this pass at every start (in server mode
  # there is no chat window, so this pass is the writer). The pass also makes that folder. If it cannot run (no
  # memory key yet), the API gets no writable folder and holds the turns in its own process instead, saying so.
  # The folder is mounted by its place on disk inside the memory volume: Podman 4.9 has no sub-folder volume mounts.
  UNRES=""                      # the folder on disk; passed quoted below, so a path with a space works too
  if [ "${ANI_API:-1}" = 1 ]; then
    # Key with the person, still locked: the pass cannot run, but the folder is made all the same (it needs no
    # key), so the API can save each turn there, encrypted, the moment the person's device unlocks memory.
    # shellcheck disable=SC2086
    if podman run --rm --network none $BOX -v "$MEMORY:/memory" $SECRET $MOUNT --entrypoint python3 "$GOV_IMAGE" \
        -c 'import memory; memory.attach_waiting()' >/dev/null 2>&1 ||
       { [ -n "$UNLOCK" ] && podman run --rm --network none $BOX -v "$MEMORY:/memory" --entrypoint sh "$GOV_IMAGE" \
        -c 'mkdir -p /memory/unresolved && chmod 700 /memory/unresolved' >/dev/null 2>&1; }; then
      MP=$(podman volume inspect --format '{{.Mountpoint}}' "$MEMORY" 2>/dev/null)
      # A colon would split podman's -v value and a newline is never a real mount point: only those are refused.
      case "$MP" in ""|*:*|*"
"*) ;; *) UNRES="$MP/unresolved" ;; esac
    fi
  fi
  if [ "${ANI_API:-1}" = 1 ]; then
    # The ANI API (api.py, docs in API.md): same governor image, its own process, port 8790 in the pod.
    # The API gets the SAME permissions as the console governor ($PERMS, from the person's ani-permissions file):
    # with the test override alone it fell back to the manifest default, internet on (task 0eae7868). A change with
    # ani-permissions stops the governor, and the loop below removes the whole pod and starts both again.
    podman run -d --pod "$POD" --name "$POD-api" $BOX $SOCK -e "TZ=$ZONE" -e "ANI_ZONE=$PLACE" -e "ANI_NODE=$(hostname -s)" -e "ANI_PERMISSIONS=$PERMS" \
      -v "$MEMORY:/memory:ro" ${UNRES:+-v "$UNRES:/memory/unresolved:z"} $APILOG $SECRET $MOUNT $CAPMOUNT $TSMOUNT $PAIRMOUNT $DISCMOUNT $MCMOUNT --entrypoint python3 "$GOV_IMAGE" /governor/api.py >/dev/null || echo "Note: the ANI API did not start."
  fi
  if [ "${ANI_EVENT_CHECK:-1}" = 1 ] && [ -f "$HERE/event_check.sh" ]; then
    POD="$POD" MEMORY="$MEMORY" GOV_IMAGE="$GOV_IMAGE" sh "$HERE/event_check.sh" watch &
    WATCH=$!
  fi
  RMOUNT=""
  if [ "$SERVER" = 0 ] && [ -n "${ANI_LAUNCHER:-}" ] && [ -f "$HERE/upgrade.sh" ]; then
    # Fresh at each start: nothing asked in an earlier run counts. The governor writes only in "out", and nothing
    # on this computer ever writes there, so a link planted in it leads nowhere.
    rm -rf "$RUN/restart"; mkdir -p "$RUN/restart/in" "$RUN/restart/out" || exit 1
    RMOUNT="-v $RUN/restart/in:/restart/in:ro,z -v $RUN/restart/out:/restart/out:z -e ANI_RESTART_IN=/restart/in -e ANI_RESTART_OUT=/restart/out"
    ANI_RESTART_IN="$RUN/restart/in" ANI_RESTART_OUT="$RUN/restart/out" POD="$POD" GOV_IMAGE="$GOV_IMAGE" \
      sh "$HERE/upgrade.sh" watch "$ANI_LAUNCHER" </dev/null >/dev/null 2>&1 3<&- &
    LOOK=$!
  fi
  if [ "$SERVER" = 1 ]; then
    # No chat window: the API and its page are ANI here. Warm the model's three slots in the background, so the
    # first real question is not the slow one, then stay until the API stops. The wait runs in the background
    # because a shell acts on a stop signal only between commands: `wait` is interruptible, a running podman is not.
    [ "${ANI_API:-1}" = 1 ] || { echo "ANI server: the API is switched off (ANI_API=0), so there is nothing to serve."; exit 1; }
    echo "ANI server: page and API on ${API_BIND}${ANI_API_PORT:-8790}"
    if [ -n "$UNLOCK" ] && [ ! -f "$UNLOCK/key" ]; then
      echo "ANI server: memory is locked until your own device opens it (its key is with you, not on this server)."
      # Once the device has sent the key, the start-up pass runs with it: the turns waiting for a person move into
      # their day files, as at any start. The key stays in the RAM folder; nothing here copies it anywhere.
      # shellcheck disable=SC2086
      ( until [ -f "$UNLOCK/key" ]; do running "$POD-api" || exit 0; sleep 5; done
        podman run --rm --network none $BOX -v "$MEMORY:/memory" $MOUNT --entrypoint python3 "$GOV_IMAGE" \
          -c 'import memory; memory.attach_waiting()' >/dev/null 2>&1 ) &
      AW=$!
    fi
    # An answer is also the proof a version just installed by itself can work (server_upgrade.sh trial), so both the
    # wait for the model and the question go on for as long as this API runs (task 7071979f): a slow computer still
    # loading its model has not "never answered", and giving up after 5 minutes counted such a start against a
    # version that works, until three of them put it back. Only a start whose API stops before any answer counts.
    ( until podman exec "$POD-api" test -S /sock/model.sock 2>/dev/null; do
        running "$POD-api" || exit 0; sleep "${ANI_SOCK_EVERY:-5}"; done
      until podman exec "$POD-api" python3 -c 'import api, governor, sys; a = api.ask("Hello, are you there?")[0]; sys.exit(0 if a and governor.wait_for_model(20) else 1)' >/dev/null 2>&1; do
        running "$POD-api" || exit 0; sleep "${ANI_PROOF_EVERY:-30}"; done
      rm -f "$HERE.previous/unproven" "$HERE.previous/server-tries" ) &
    # A server keeps itself current (task 4b7a9496): signed versions, with automatic upgrades on, and never by
    # locking a memory that is open (server_upgrade.sh says when). Needs ANI_LAUNCHER and ANI_SERVER_SELF, set by
    # ani-server; without them there is no watcher, as before.
    rm -f "$RUN/server-upgrade"
    if [ -n "${ANI_LAUNCHER:-}" ] && [ -n "${ANI_SERVER_SELF:-}" ] && [ -f "$HERE/server_upgrade.sh" ]; then
      POD="$POD" GOV_IMAGE="$GOV_IMAGE" sh "$HERE/server_upgrade.sh" watch "$ANI_LAUNCHER" "$RUN/server-upgrade" "$UNLOCK" </dev/null &
      SLOOK=$!
    fi
    podman wait "$POD-api" > "$RUN/api.rc" 2>/dev/null &
    wait $!
    rc=$(head -n 1 "$RUN/api.rc" 2>/dev/null); case "$rc" in ''|*[!0-9]*) rc=1 ;; esac
  else
  exec 3<&0
  # The launcher drew the banner before the pod started (task e4ad8a7c): the first governor of this run skips it.
  # A start again (new permissions, a restart) draws it as before.
  BANNER=""; [ -n "${ANI_BANNER_SHOWN:-}" ] && BANNER="-e ANI_BANNER_SHOWN=1"; ANI_BANNER_SHOWN=""
  eval "podman run \$TTY --rm --pod \"\$POD\" --name \"\$POD-governor\" \$BOX \$SOCK \$BANNER -e \"TZ=\$ZONE\" -e \"ANI_ZONE=\$PLACE\" -e \"ANI_PERMISSIONS=\$PERMS\" -e \"ANI_NODE=\$(hostname -s)\" -e \"ANI_LINK=\$LINK\" \$CAPMOUNT \$TSMOUNT \$DISCMOUNT \$PAIRMOUNT \$RMOUNT \$MCMOUNT \
    -v \"\$MEMORY:/memory\" \$SECRET \$MOUNT $FMOUNT \"\$GOV_IMAGE\" \"\$@\" <&3 &"
  # In the background with the terminal as its input, then `wait`: a shell acts on a signal only between commands,
  # and podman itself outlives a closed window, so with the chat in the foreground the HUP trap never ran.
  wait $!
  rc=$?
  fi
  [ -n "$WATCH" ] && { kill "$WATCH" 2>/dev/null; WATCH=""; }
  [ -n "$AW" ] && { kill "$AW" 2>/dev/null; AW=""; }
  [ -n "$MCW" ] && { kill "$MCW" 2>/dev/null; MCW=""; }
  [ -n "$SLOOK" ] && { kill "$SLOOK" 2>/dev/null; SLOOK=""; }
  # A server's own watcher stopped the API to install a newer signed version (it checked that no open memory and no
  # held question is lost). upgrade.sh checks everything again; if nothing was installed, ANI starts as it was.
  if [ "$SERVER" = 1 ] && [ -f "$RUN/server-upgrade" ]; then
    rm -f "$RUN/server-upgrade"
    POD="$POD" GOV_IMAGE="$GOV_IMAGE" ANI_SIGNED_ONLY=1 sh "$HERE/upgrade.sh" apply "$ANI_LAUNCHER" </dev/null
    if [ $? = 10 ]; then
      cleanup; trap - EXIT HUP INT TERM
      exec "$ANI_SERVER_SELF"                      # ani-server: brings its settings up to date and starts the new version
    fi
    continue
  fi
  [ -n "$LOOK" ] && { kill "$LOOK" 2>/dev/null; LOOK=""; proven; }
  # 44: the person said yes to a restart, or automatic upgrades are on (selfrestart.py).
  if [ "$rc" = 44 ]; then
    want=""; [ -f "$RUN/restart/out/request" ] && want=$(head -c 20 "$RUN/restart/out/request" | head -n 1)
    # "always keep me updated", answered just before this restart: the watcher above may not have seen it yet.
    [ -z "${ANI_LAUNCHER:-}" ] || sh "$HERE/upgrade.sh" standing "$RUN/restart/out" >/dev/null 2>&1
    if [ "$want" = upgrade ] && [ -n "${ANI_LAUNCHER:-}" ]; then
      POD="$POD" GOV_IMAGE="$GOV_IMAGE" sh "$HERE/upgrade.sh" apply "$ANI_LAUNCHER"
      if [ $? = 10 ]; then
        exec 3<&-; cleanup; trap - EXIT HUP INT TERM
        ANI_UPGRADED=1 exec sh "$HERE.previous/upgrade.sh" trial "$ANI_LAUNCHER" "$@"
      fi
    else
      echo "Starting ANI again..."
      POD="$POD" sh "$HERE/upgrade.sh" quiet
    fi
    continue
  fi
  # Stopped by ani-permissions after a change: start again with the new permissions.
  if [ "$rc" != 0 ] && [ "$rc" != 42 ] && [ "$(snap)" != "$SNAP" ]; then
    echo "Starting ANI again with the new permissions..."
    continue
  fi
  [ "$rc" = 42 ] || exit $rc     # 42: the person chose "start fresh"; nothing else restarts, nothing is wiped
done
