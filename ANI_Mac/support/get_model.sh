#!/bin/sh
# Runs inside the small helper container during install: puts the AI model file into the ANI storage volume.
# Needs FILE, URL, SHA and SIZE (bytes) in the environment. Progress goes to the screen, detail to the log.
# A model too big for one download (GitHub release files stop at 2 GiB) comes in parts made by llama-gguf-split:
# FILE is then the first part (the one llama-server is given), and MORE lists the others, four words each:
#   MORE="<file> <url> <sha256> <bytes> <file> <url> <sha256> <bytes> ..."
cd /models || exit 1
TOTAL=$(( $(echo "$MORE" | wc -w) / 4 + 1 )); N=0
show() { if [ "$TOTAL" = 1 ]; then printf '\r  Downloading the AI model: %s percent ' "$1"
  else printf '\r  Downloading the AI model, part %s of %s: %s percent ' "$N" "$TOTAL" "$1"; fi; }
fetch() {  # fetch <file> <url> <sha256> <bytes>
  F=$1; U=$2; H=$3; Z=$4; N=$((N+1))
  case "$F" in ""|*/*|.*) echo "bad model file name: $F" >&2; return 1 ;; esac
  # A checksum that is not 64 hex digits must never count as checked (some sha256sum -c only warn on a bad line).
  case "$H" in *[!0-9a-f]*) H=bad ;; esac; [ ${#H} = 64 ] || { echo "bad checksum for $F" >&2; return 1; }
  if [ -f "$F" ]; then
    if [ "$TOTAL" = 1 ]; then echo "  The AI model is already here."; else echo "  Part $N of $TOTAL is already here."; fi
    return 0; fi
  if [ -f "/old/$F" ]; then
    echo "  Found the AI model from an earlier install, reusing it."
    # Checked like a download: a cut-short or damaged earlier copy would otherwise count as "already here" for good.
    cp "/old/$F" "$F.part" || return 1
    if echo "$H  $F.part" | sha256sum -c - >&2; then mv "$F.part" "$F"; return $?; fi
    rm -f "$F.part"; echo "  The earlier copy did not check out, downloading a fresh one."
  fi
  (
    # -T: wget otherwise waits forever on a stalled connection. -c resumes on each retry.
    n=0; until wget -q -c -T 60 -O "$F.part" "$U"; do
      n=$((n+1)); [ $n -ge 30 ] && exit 1
      echo "download stalled, resuming (try $n)" >&2; sleep $((n < 12 ? n * 5 : 60))
    done
  ) &
  pid=$!
  while kill -0 $pid 2>/dev/null; do
    s=$(stat -c %s "$F.part" 2>/dev/null || echo 0); show $((s * 100 / Z)); sleep 2
  done
  if ! wait $pid; then printf '\n'; echo "download failed after 30 tries" >&2; return 1; fi
  show 100; printf '\n'
  echo "  Checking the download..."
  if ! echo "$H  $F.part" | sha256sum -c - >&2; then rm -f "$F.part"; echo "checksum mismatch" >&2; return 1; fi
  mv "$F.part" "$F"
}
[ $(( $(echo "$MORE" | wc -w) % 4 )) = 0 ] || { echo "MORE needs four words per part" >&2; exit 1; }
fetch "$FILE" "$URL" "$SHA" "$SIZE" || exit 1
# shellcheck disable=SC2086
set -- $MORE
while [ $# -ge 4 ]; do fetch "$1" "$2" "$3" "$4" || exit 1; shift 4; done
