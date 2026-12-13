#!/bin/sh
# ANI thalamus, stage 1: one-command install of a local Gemma 3n chat in Podman (Linux, Raspberry Pi OS, macOS).
#
#   sh install.sh            # Gemma 3n E2B (about 3 GB download, needs about 4 GB free RAM)
#   sh install.sh --small    # Gemma 3 1B instead, for 4 GB boards such as a Raspberry Pi 4 (4 GB)
#
# After install, open a chat with `ani-chat` (or the "ANI Chat" desktop icon). The chat runs with --network none,
# so it works with the network unplugged.
set -eu

IMAGE="ghcr.io/ggml-org/llama.cpp:light-b12921"   # official llama.cpp CLI image, amd64 + arm64
HELPER="docker.io/library/alpine:3.20"            # only used to download + checksum the model into the volume
VOLUME="ani-thalamus-models"


say() { printf '\n== %s\n' "$*"; }
SMALL=0; [ "${1:-}" = "--small" ] && SMALL=1

# 0. Friendly checks before changing anything ----------------------------------------------------------------------
# The ANI_TEST_* variables exist only so the automated tests can pretend to be another system.
OS=${ANI_TEST_UNAME_S:-$(uname -s)}
ARCH=${ANI_TEST_UNAME_M:-$(uname -m)}
stop() { printf '\n%s\n\nNothing was changed on this computer.\n' "$*"; exit 3; }
case "$OS" in
  Linux|Darwin) ;;
  MINGW*|MSYS*|CYGWIN*|Windows*)
    stop "Hey, this looks like Windows. This installer is for Linux and Mac.
On Windows, double-click \"ANI_Chat_Windows.cmd\" from the same download instead." ;;
  *) stop "Hey, this looks like $OS. ANI local chat runs on Linux, macOS and Windows 11 only." ;;
esac
case "$ARCH" in
  x86_64|amd64|aarch64|arm64) ;;
  armv6*|armv7*|armhf|i386|i686)
    stop "Hey, this device has a 32-bit processor ($ARCH), for example a Raspberry Pi 2 or 3 running a 32-bit system.
It is too small for ANI local chat. The minimum is a 64-bit system with 4 GB of memory,
such as a Raspberry Pi 4 (4 GB) with the small model, or a Raspberry Pi 5." ;;
  *) stop "Hey, this processor type ($ARCH) is not supported. ANI local chat needs a 64-bit Intel/AMD or ARM processor." ;;
esac
if [ -n "${ANI_TEST_MEM_KB:-}" ]; then MEM_KB=$ANI_TEST_MEM_KB
elif [ "$OS" = "Darwin" ]; then MEM_KB=$(( $(sysctl -n hw.memsize) / 1024 ))
else MEM_KB=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
fi
DISK_KB=${ANI_TEST_DISK_KB:-$(df -Pk "$HOME" | awk 'NR==2 {print $4}')}
MEM_GB=$(( (MEM_KB + 524288) / 1048576 ))
if [ "$MEM_KB" -lt 3400000 ]; then
  stop "Hey, this computer has about $MEM_GB GB of memory. ANI local chat needs at least 4 GB
(with the small model: sh install.sh --small). A Raspberry Pi 4 with 4 GB is the smallest that works."
fi
warn() { printf '\n\033[33m%s\033[0m\n' "$*"; }
if [ "$SMALL" = 0 ] && [ "$MEM_KB" -lt 5600000 ]; then
  warn "Note: this computer has about $MEM_GB GB of memory, less than the 6 GB the standard model needs.
Installing the small model instead (Gemma 3 1B). It works, but its answers are simpler."
  SMALL=1
fi
BOARD=${ANI_TEST_BOARD:-$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || true)}
case "$BOARD" in
  *"Raspberry Pi 4"*|*"Raspberry Pi 3"*)
    warn "Note: this is a $BOARD. It works, but answers come slowly (a few words per second).
A Raspberry Pi 5 is recommended." ;;
esac
NEED_KB=$([ "$SMALL" = 1 ] && echo 2500000 || echo 5500000)
if [ "$DISK_KB" -lt "$NEED_KB" ]; then
  stop "Hey, there is only about $(( DISK_KB / 1048576 )) GB of free disk space. ANI local chat needs about $(( NEED_KB / 1000000 )) GB.
Free some space and run the installer again."
fi

if [ "$SMALL" = 1 ]; then
  REPO="unsloth/gemma-3-1b-it-GGUF"; REV="f0b45be0aac41bd6a100a4b5734cad5f67255bfb"
  FILE="gemma-3-1b-it-Q4_K_M.gguf"; SHA="8270790f3ab69fdfe860b7b64008d9a19986d8df7e407bb018184caa08798ebd"
  NAME="Gemma 3 1B (small)"
else
  REPO="unsloth/gemma-3n-E2B-it-GGUF"; REV="d7bd20d510eff26f3f95260c50f032fee8931a35"
  FILE="gemma-3n-E2B-it-Q4_K_M.gguf"; SHA="189d42b4303cb1078ea8d00963f437cd6d884069b7ba2ba80b38cd09585dc415"
  NAME="Gemma 3n E2B"
fi
URL="https://huggingface.co/$REPO/resolve/$REV/$FILE"
[ "${ANI_PREFLIGHT_ONLY:-}" = 1 ] && { echo "Checks passed: $OS $ARCH, $MEM_GB GB memory, $NAME."; exit 0; }

# 1. Podman ------------------------------------------------------------------------------------------------------
if ! command -v podman >/dev/null 2>&1; then
  say "Installing Podman"
  if [ "$OS" = "Darwin" ]; then
    command -v brew >/dev/null 2>&1 || { echo "Homebrew is needed first: https://brew.sh"; exit 1; }
    brew install podman
  elif command -v apt-get >/dev/null 2>&1; then sudo apt-get update && sudo apt-get install -y podman
  elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y podman
  elif command -v pacman >/dev/null 2>&1; then sudo pacman -S --noconfirm podman
  else echo "Install Podman with your package manager, then run this again."; exit 1
  fi
fi

# Rootless Podman needs a subordinate UID/GID range for this user. Debian/Ubuntu/Fedora add one when the user is
# created; Arch-based distros (Manjaro) do not, and Podman then fails with "no subuid ranges found".
if [ "$OS" = "Linux" ] && ! grep -q "^$(id -un):" /etc/subuid 2>/dev/null; then
  say "Adding a subordinate UID/GID range for $(id -un) (rootless Podman needs it)"
  START=$(awk -F: 'BEGIN{m=100000} {e=$2+$3; if (e>m) m=e} END{print m}' /etc/subuid /etc/subgid 2>/dev/null)
  sudo usermod --add-subuids "$START-$((START + 65535))" --add-subgids "$START-$((START + 65535))" "$(id -un)"
  podman system migrate
fi

# Rootless overlay storage needs Linux 5.13+; older kernels (e.g. vendor ARM boards) need fuse-overlayfs instead.
if [ "$OS" = "Linux" ] && ! command -v fuse-overlayfs >/dev/null 2>&1; then
  KMAJ=$(uname -r | cut -d. -f1); KMIN=$(uname -r | cut -d. -f2)
  if [ "$KMAJ" -lt 5 ] || { [ "$KMAJ" -eq 5 ] && [ "$KMIN" -lt 13 ]; }; then
    say "Installing fuse-overlayfs (kernel $(uname -r) is older than 5.13)"
    if command -v apt-get >/dev/null 2>&1; then sudo apt-get install -y fuse-overlayfs
    elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y fuse-overlayfs
    elif command -v pacman >/dev/null 2>&1; then sudo pacman -S --noconfirm --needed fuse-overlayfs
    fi
    # Storage created before fuse-overlayfs existed is unusable; reset only if Podman cannot start at all.
    podman info >/dev/null 2>&1 || podman system reset -f >/dev/null 2>&1 || true
  fi
fi

# macOS runs containers in a small Linux VM; the default VM is too small for the model.
if [ "$OS" = "Darwin" ]; then
  if ! podman machine inspect >/dev/null 2>&1; then
    say "Creating the Podman VM (6 GB RAM)"
    podman machine init --memory 6144 --cpus "$(sysctl -n hw.ncpu)"
  fi
  podman machine start >/dev/null 2>&1 || true
fi

# 2. Image + model -----------------------------------------------------------------------------------------------
say "Pulling $IMAGE"
podman pull -q "$IMAGE" >/dev/null

say "Downloading $NAME into Podman volume $VOLUME (resumable)"
echo "Gemma is provided under and subject to the Gemma Terms of Use: https://ai.google.dev/gemma/terms"
podman volume create "$VOLUME" >/dev/null 2>&1 || true
podman run --rm -v "$VOLUME:/models" "$HELPER" sh -c "
  cd /models
  [ -f '$FILE' ] && { echo 'model already present'; exit 0; }
  # -T: busybox wget otherwise waits forever on a stalled connection. Resume (-c) on each retry.
  n=0; until wget -c -T 60 -O '$FILE.part' '$URL'; do
    n=\$((n+1)); [ \$n -ge 30 ] && { echo 'download failed after 30 tries; rerun to resume'; exit 1; }
    echo \"download stalled, resuming (try \$n)\"; sleep \$((n < 12 ? n * 5 : 60))
  done
  if [ -n '$SHA' ]; then echo '$SHA  $FILE.part' | sha256sum -c - || { rm -f '$FILE.part'; exit 1; }; fi
  mv '$FILE.part' '$FILE'"

# 3. Launcher + desktop icon -------------------------------------------------------------------------------------
BIN="$HOME/.local/bin"; mkdir -p "$BIN"
cat > "$BIN/ani-chat" <<EOF
#!/bin/sh
# Opens a console chat with the local model. No network inside the container.
[ "\$(uname -s)" = "Darwin" ] && podman machine start >/dev/null 2>&1
echo "ANI local chat: $NAME. Type your message; Ctrl+C to quit."
exec podman run -it --rm --network none -v "$VOLUME:/models:ro" "$IMAGE" \\
  -m "/models/$FILE" -c 4096 --temp 0.7 "\$@"
EOF
chmod +x "$BIN/ani-chat"

if [ "$OS" = "Darwin" ]; then
  printf '#!/bin/sh\nexec "%s"\n' "$BIN/ani-chat" > "$HOME/Desktop/ANI_Chat.command"
  chmod +x "$HOME/Desktop/ANI_Chat.command"
elif [ -d "$HOME/.local/share" ]; then
  mkdir -p "$HOME/.local/share/applications"
  cat > "$HOME/.local/share/applications/ani-chat.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=ANI Chat
Comment=Local Gemma chat (works offline)
Exec=$BIN/ani-chat
Terminal=true
Icon=utilities-terminal
Categories=Utility;
EOF
  if [ -d "$HOME/Desktop" ]; then
    cp "$HOME/.local/share/applications/ani-chat.desktop" "$HOME/Desktop/"
    chmod +x "$HOME/Desktop/ani-chat.desktop"
    command -v gio >/dev/null 2>&1 && gio set "$HOME/Desktop/ani-chat.desktop" metadata::trusted true 2>/dev/null || true
  fi
fi

# 4. Offline self-test -------------------------------------------------------------------------------------------
say "Self-test (container has no network)"
podman run --rm --network none -v "$VOLUME:/models:ro" "$IMAGE" -m "/models/$FILE" -c 2048 \
  -p "Reply with the single word: ready" -st -n 8 --temp 0 2>/dev/null | grep -v "^[[:space:]]*$" | tail -n 3

say "Done. Open a chat with: ani-chat   (or the ANI Chat icon on the desktop)"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "Note: add $BIN to your PATH, or run $BIN/ani-chat";; esac
