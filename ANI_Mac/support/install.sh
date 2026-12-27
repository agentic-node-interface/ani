#!/bin/sh
# Agentic Node Interface (ANI): installs a local chat in Podman (Linux, Raspberry Pi OS, macOS).
# Normally started by Start_ANI in the folder above. By hand:
#
#   sh install.sh            # Gemma 3n E2B (about 3 GB download, needs about 4 GB free RAM)
#   sh install.sh --small    # Gemma 3 1B instead, for 4 GB boards such as a Raspberry Pi 4 (4 GB)
#
# After install, open the chat with Start_ANI, the ANI icon on the desktop (ANI_Chat on a Mac), or `ani-chat`. The chat runs with
# --network none, so it works with the network unplugged. The screen shows a few plain lines; the full detail
# goes to the install log.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)

IMAGE="ghcr.io/ggml-org/llama.cpp:light-b12921@sha256:e267d0ad694b513ee0270ea4b5354ca1478975956464d660e590a3e5986f4936"   # official llama.cpp CLI image, amd64 + arm64; pinned by digest (= ANI_Linux governor/manifest.json images.model)
HELPER="docker.io/library/alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc"   # only used to download + checksum the model into the volume (= manifest.json images.helper)
VOLUME="${ANI_TEST_VOLUME:-ani-models}"
MEMORY="${ANI_TEST_MEMORY:-ani-memory}"          # ANI's memory of your chats, encrypted; mounted at /memory in the chat
KEYNAME="${ANI_TEST_KEY:-ani-memory-key}"        # the key for that memory: a Podman secret, made by ANI at first start
DEST="${ANI_TEST_DEST:-$HOME}"                   # where the launcher and icon go (the tests point this elsewhere)
AGE_VER="v1.4.0"                                 # age (https://age-encryption.org) does the encryption
AGE_SHA_AMD64="63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd"
AGE_SHA_ARM64="2d6f8a8c3eb30f365103993601a71fce71e57eeccf6a4c43c42192f899eab436"
# Earlier versions used a longer volume name (ani-<word>-models). If one is there, its model is reused, not downloaded again.
old_volume() { podman volume ls -q 2>/dev/null | grep -E '^ani-[a-z]+-models$' | head -n 1; }

say() { printf '\n%s\n' "$*"; }
SMALL=0
for a in "$@"; do [ "$a" = "--small" ] && SMALL=1; done

# 0. Friendly checks before changing anything ----------------------------------------------------------------------
# The ANI_TEST_* variables exist only so the automated tests can pretend to be another system.
OS=${ANI_TEST_UNAME_S:-$(uname -s)}
ARCH=${ANI_TEST_UNAME_M:-$(uname -m)}
stop() { printf '\n%s\n\nNothing was changed on this computer.\n' "$*"; exit 3; }
case "$OS" in
  Linux|Darwin) ;;
  MINGW*|MSYS*|CYGWIN*|Windows*)
    stop "Hey, this looks like Windows. This installer is for Linux and Mac.
On Windows, open the ANI_Windows folder from the same download and double-click Start_ANI.cmd instead." ;;
  *) stop "Hey, this looks like $OS. ANI runs on Linux, macOS and Windows 11 only." ;;
esac
case "$ARCH" in
  x86_64|amd64|aarch64|arm64) ;;
  armv6*|armv7*|armhf|i386|i686)
    stop "Hey, this device has a 32-bit processor ($ARCH), for example a Raspberry Pi 2 or 3 running a 32-bit system.
It is too small for ANI. The minimum is a 64-bit system with 4 GB of memory,
such as a Raspberry Pi 4 (4 GB) with the small model, or a Raspberry Pi 5." ;;
  *) stop "Hey, this processor type ($ARCH) is not supported. ANI needs a 64-bit Intel/AMD or ARM processor." ;;
esac
if [ -n "${ANI_TEST_MEM_KB:-}" ]; then MEM_KB=$ANI_TEST_MEM_KB
elif [ "$OS" = "Darwin" ]; then MEM_KB=$(( $(sysctl -n hw.memsize) / 1024 ))
else MEM_KB=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
fi
DISK_KB=${ANI_TEST_DISK_KB:-$(df -Pk "$HOME" | awk 'NR==2 {print $4}')}
MEM_GB=$(( (MEM_KB + 524288) / 1048576 ))
if [ "$MEM_KB" -lt 3400000 ]; then
  stop "Hey, this computer has about $MEM_GB GB of memory. ANI needs at least 4 GB
(it then uses the small model). A Raspberry Pi 4 with 4 GB is the smallest that works."
fi
warn() { printf '\n\033[33m%s\033[0m\n' "$*"; }
if [ "$SMALL" = 0 ] && [ "$MEM_KB" -lt 5600000 ]; then
  warn "Note: this computer has about $MEM_GB GB of memory, less than the 6 GB the standard model needs.
Installing the small model instead (Gemma 3 1B). It works, but its answers are simpler."
  SMALL=1
fi
BOARD=${ANI_TEST_BOARD:-}
if [ -z "$BOARD" ] && [ -r /proc/device-tree/model ]; then BOARD=$(tr -d '\0' < /proc/device-tree/model); fi
case "$BOARD" in
  *"Raspberry Pi 4"*|*"Raspberry Pi 3"*)
    warn "Note: this is a $BOARD. It works, but answers come slowly (a few words per second).
A Raspberry Pi 5 is recommended." ;;
esac
NEED_KB=$([ "$SMALL" = 1 ] && echo 2500000 || echo 5500000)
if [ "$DISK_KB" -lt "$NEED_KB" ]; then
  stop "Hey, there is only about $(( DISK_KB / 1048576 )) GB of free disk space. ANI needs about $(( NEED_KB / 1000000 )) GB.
Free some space and run the installer again."
fi

if [ "$SMALL" = 1 ]; then
  REPO="unsloth/gemma-3-1b-it-GGUF"; REV="f0b45be0aac41bd6a100a4b5734cad5f67255bfb"
  FILE="gemma-3-1b-it-Q4_K_M.gguf"; SHA="8270790f3ab69fdfe860b7b64008d9a19986d8df7e407bb018184caa08798ebd"
  NAME="Gemma 3 1B (small)"; SIZE=806058272; ABOUT="about 1 GB"
else
  REPO="unsloth/gemma-3n-E2B-it-GGUF"; REV="d7bd20d510eff26f3f95260c50f032fee8931a35"
  FILE="gemma-3n-E2B-it-Q4_K_M.gguf"; SHA="189d42b4303cb1078ea8d00963f437cd6d884069b7ba2ba80b38cd09585dc415"
  NAME="Gemma 3n E2B"; SIZE=3026881888; ABOUT="about 3 GB"
fi
URL="https://huggingface.co/$REPO/resolve/$REV/$FILE"
MORE=""   # the other parts of a split model, four words each (see get_model.sh); none for these files
[ "${ANI_PREFLIGHT_ONLY:-}" = 1 ] && { echo "Checks passed: $OS $ARCH, $MEM_GB GB memory, $NAME."; exit 0; }

# 18 or older (Phil, 2026-12-24): ANI is for adults. Asked once, before anything changes, with a plain yes or no; no
# ID check. The answer is kept on this computer only (ADULT_FILE), never sent anywhere; the launcher asks again only
# when that file is missing. With no keyboard to ask on (a script, a CI run) ANI_CONFIRM_ADULT=yes says it instead.
ADULT_FILE="$DEST/.config/ani/adult-confirmed"
# Whether to ask it at all (Phil 2026-12-26 23:58: keep the question, but off for now). ANI_ASK_ADULT=1 (or yes, on)
# asks and ANI_ASK_ADULT=0 (or no, off) does not; with neither, it is asked only when the file ~/.config/ani/ask-adult
# exists. Off: no question, nothing written, and the install or chat goes on.
ask_adult_on() {
  case "${ANI_ASK_ADULT:-}" in 1|y|Y|yes|Yes|YES|on|On|ON) return 0 ;; 0|n|N|no|No|NO|off|Off|OFF) return 1 ;; esac
  [ -f "$1" ]
}
adult_check() {
  [ -f "$ADULT_FILE" ] && return 0
  how=env; ans=${ANI_CONFIRM_ADULT:-}
  if [ -z "$ans" ]; then
    how=asked; tty=${ANI_TEST_TTY:-/dev/tty}
    if ( : < "$tty" ) 2>/dev/null; then  # a subshell: a failed redirection on ":" would end the script
      printf '\nANI is for adults only.\nAre you 18 or older? Type yes or no, then Enter: ' >> "$tty" 2>/dev/null || true
      IFS= read -r ans < "$tty" || ans=""
    fi
  fi
  case "$ans" in
    y|Y|yes|Yes|YES) ;;
    "") stop "ANI is for adults only, and the question \"Are you 18 or older?\" could not be asked here (no keyboard).
Run this again in a terminal. In a script, set ANI_CONFIRM_ADULT=yes, which says that you are 18 or older." ;;
    *) stop "ANI is for adults only (18 or older), so it was not installed." ;;
  esac
  mkdir -p "$(dirname "$ADULT_FILE")" &&
    printf 'confirmed=yes\nwhen=%s\nhow=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$how" > "$ADULT_FILE"
}
ask_adult_on "$DEST/.config/ani/ask-adult" && adult_check

# From here on things change. The screen gets a few plain lines; everything else goes to the log.
if [ -n "${ANI_TEST_DEST:-}" ]; then LOGDIR="$DEST/state"
elif [ "$OS" = "Darwin" ]; then LOGDIR="$HOME/Library/Logs/ANI"; else LOGDIR="${XDG_STATE_HOME:-$HOME/.local/state}/ani"; fi
mkdir -p "$LOGDIR"; LOG="$LOGDIR/install.log"
# What this install added beyond ANI's own files (Podman, the Podman VM). Uninstall removes only what is listed here,
# so a Podman or VM that was on the computer before ANI is left alone.
CREATED="$LOGDIR/created"
record() { grep -qx "$1" "$CREATED" 2>/dev/null || echo "$1" >> "$CREATED"; }
{ echo; echo "==== ANI install $(date) : $OS $ARCH, $MEM_GB GB memory, $NAME"; } >> "$LOG"
note() { echo "-- $*" >> "$LOG"; }
fail() { printf '\n%s\nNothing is broken; you can simply try again.\nThe details are in: %s\n' "$*" "$LOG"; exit 1; }
trap 'rc=$?; [ "$rc" = 0 ] || [ "$rc" = 1 ] || printf "\nThe install stopped unexpectedly. The details are in: %s\n" "$LOG"' EXIT

say "Installing ANI (Agentic Node Interface). This needs the internet and can take a while."
echo "The full install log is kept in: $LOG"

# 1. Podman ------------------------------------------------------------------------------------------------------
if ! command -v podman >/dev/null 2>&1; then
  say "Step 1 of 3: Installing Podman, the program that runs ANI (your computer may ask for your password)"
  note "installing podman"
  if [ "$OS" = "Darwin" ]; then
    command -v brew >/dev/null 2>&1 || fail "Homebrew is needed first. Install it from https://brew.sh and start ANI again."
    brew install podman >> "$LOG" 2>&1 || fail "Podman could not be installed."
  elif command -v apt-get >/dev/null 2>&1; then { sudo apt-get update && sudo apt-get install -y podman; } >> "$LOG" 2>&1 || fail "Podman could not be installed."
  elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y podman >> "$LOG" 2>&1 || fail "Podman could not be installed."
  elif command -v pacman >/dev/null 2>&1; then sudo pacman -S --noconfirm podman >> "$LOG" 2>&1 || fail "Podman could not be installed."
  else fail "Please install Podman with your system's package manager, then start ANI again."
  fi
  record podman
else
  say "Step 1 of 3: Podman, the program that runs ANI, is already installed"
fi

# Rootless Podman needs a subordinate UID/GID range for this user. Debian/Ubuntu/Fedora add one when the user is
# created; Arch-based distros (Manjaro) do not, and Podman then fails with "no subuid ranges found".
if [ "$OS" = "Linux" ] && ! grep -q "^$(id -un):" /etc/subuid 2>/dev/null; then
  note "adding a subordinate UID/GID range for $(id -un)"
  # cat, not awk, opens the files: a missing /etc/subuid (some Arch installs) must not stop the install under set -e.
  START=$(cat /etc/subuid /etc/subgid 2>/dev/null | awk -F: 'BEGIN{m=100000} {e=$2+$3; if (e>m) m=e} END{print m}')
  sudo usermod --add-subuids "$START-$((START + 65535))" --add-subgids "$START-$((START + 65535))" "$(id -un)" >> "$LOG" 2>&1
  podman system migrate >> "$LOG" 2>&1
fi

# Rootless overlay storage needs Linux 5.13+; older kernels (e.g. vendor ARM boards) need fuse-overlayfs instead.
if [ "$OS" = "Linux" ] && ! command -v fuse-overlayfs >/dev/null 2>&1; then
  KMAJ=$(uname -r | cut -d. -f1); KMIN=$(uname -r | cut -d. -f2)
  if [ "$KMAJ" -lt 5 ] || { [ "$KMAJ" -eq 5 ] && [ "$KMIN" -lt 13 ]; }; then
    note "installing fuse-overlayfs (kernel $(uname -r) is older than 5.13)"
    if command -v apt-get >/dev/null 2>&1; then sudo apt-get install -y fuse-overlayfs >> "$LOG" 2>&1
    elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y fuse-overlayfs >> "$LOG" 2>&1
    elif command -v pacman >/dev/null 2>&1; then sudo pacman -S --noconfirm --needed fuse-overlayfs >> "$LOG" 2>&1
    fi
    # Storage created before fuse-overlayfs existed is unusable; reset only if Podman cannot start at all.
    podman info >/dev/null 2>&1 || podman system reset -f >/dev/null 2>&1 || true
  fi
fi

# macOS runs containers in a small Linux VM; the default VM is too small for the model.
if [ "$OS" = "Darwin" ]; then
  if ! podman machine inspect >/dev/null 2>&1; then
    echo "  Setting up Podman's virtual machine (6 GB of memory). This takes a minute or two."
    note "creating the Podman VM (6 GB RAM)"
    podman machine init --memory 6144 --cpus "$(sysctl -n hw.ncpu)" >> "$LOG" 2>&1 || fail "The Podman virtual machine could not be created."
    record vm
  fi
  podman machine start >> "$LOG" 2>&1 || true
fi

# 2. Chat engine + model -----------------------------------------------------------------------------------------
say "Step 2 of 3: Getting the chat engine"
note "pulling $IMAGE and $HELPER"
podman pull -q "$IMAGE" >> "$LOG" 2>&1 || fail "The chat engine could not be downloaded. Is the internet working?"
podman pull -q "$HELPER" >> "$LOG" 2>&1 || fail "A helper for the download could not be fetched. Is the internet working?"

say "Step 3 of 3: Getting the AI model, $NAME ($ABOUT, the long part)"
echo "  Gemma is provided under and subject to the Gemma Terms of Use: https://ai.google.dev/gemma/terms"
note "model $URL into volume $VOLUME"
podman volume create "$VOLUME" >/dev/null 2>&1 || true
# The small programs that run inside the containers are kept in the volume, next to the model.
for f in get_model.sh get_age.sh ani_chat.sh ani_chat.py; do
  podman run --rm -i -v "$VOLUME:/models" "$HELPER" sh -c "tr -d '\\r' > /models/$f" < "$HERE/$f" 2>> "$LOG" \
    || fail "ANI's files could not be put in place."
done
note "age $AGE_VER into volume $VOLUME; memory volume $MEMORY"
podman run --rm -v "$VOLUME:/models" -e VER="$AGE_VER" -e SHA_AMD64="$AGE_SHA_AMD64" -e SHA_ARM64="$AGE_SHA_ARM64" \
  "$HELPER" sh /models/get_age.sh 2>> "$LOG" \
  || fail "The program that encrypts ANI's memory could not be downloaded. Is the internet working?"
podman volume create "$MEMORY" >/dev/null 2>&1 || true
OLD=$(old_volume); [ -n "$OLD" ] && OLD="-v $OLD:/old:ro"
# shellcheck disable=SC2086
podman run --rm $OLD -v "$VOLUME:/models" -e FILE="$FILE" -e URL="$URL" -e SHA="$SHA" -e SIZE="$SIZE" -e MORE="$MORE" \
  "$HELPER" sh /models/get_model.sh 2>> "$LOG" \
  || fail "The AI model could not be downloaded. Start ANI again and it carries on from where it stopped."

# 3. Launcher + desktop icon -------------------------------------------------------------------------------------
BIN="$DEST/.local/bin"; mkdir -p "$BIN"
{
  echo '#!/bin/sh'
  echo "IMAGE='$IMAGE'; FILE='$FILE'; VOLUME='$VOLUME'; MEMORY='$MEMORY'; KEYNAME='$KEYNAME'"
  tr -d '\r' < "$HERE/launch.sh"
} > "$BIN/ani-chat"
chmod +x "$BIN/ani-chat"

if [ "$OS" = "Darwin" ]; then
  mkdir -p "$DEST/Desktop"
  printf '#!/bin/sh\nexec "%s"\n' "$BIN/ani-chat" > "$DEST/Desktop/ANI_Chat.command"
  chmod +x "$DEST/Desktop/ANI_Chat.command"
elif [ -d "$DEST/.local/share" ]; then
  mkdir -p "$DEST/.local/share/applications"
  cat > "$DEST/.local/share/applications/ani-chat.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ANI
Comment=Agentic Node Interface: chat with an AI on this computer (works offline)
Exec=$BIN/ani-chat
Terminal=true
Icon=utilities-terminal
Categories=Utility;
EOF
  if [ -d "$DEST/Desktop" ]; then
    cp "$DEST/.local/share/applications/ani-chat.desktop" "$DEST/Desktop/"
    chmod +x "$DEST/Desktop/ani-chat.desktop"
    command -v gio >/dev/null 2>&1 && gio set "$DEST/Desktop/ani-chat.desktop" metadata::trusted true 2>/dev/null || true
  fi
fi

# 4. Offline self-test -------------------------------------------------------------------------------------------
say "Checking that ANI answers with the network switched off"
note "self-test"
if podman run --rm --network none -v "$VOLUME:/models:ro" "$IMAGE" -m "/models/$FILE" -c 2048 \
  -p "Reply with the single word: ready" -st -n 8 --temp 0 >> "$LOG" 2>&1; then
  say "Ready. ANI is installed."
else
  fail "ANI was installed, but its first test answer did not come back."
fi
if [ "$OS" = "Darwin" ]; then echo "Next time, open it with Start_ANI or ANI_Chat on your desktop."
else echo "Next time, open it with Start_ANI or the ANI icon on your desktop."; fi
echo "ANI remembers your chats. That memory is kept encrypted, inside Podman on this computer, and nowhere else."
