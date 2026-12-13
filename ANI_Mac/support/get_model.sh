#!/bin/sh
# Runs inside the small helper container during install: puts the AI model file into the ANI storage volume.
# Needs FILE, URL, SHA and SIZE (bytes) in the environment. Progress goes to the screen, detail to the log.
cd /models || exit 1
show() { printf '\r  Downloading the AI model: %s percent ' "$1"; }
if [ -f "$FILE" ]; then echo "  The AI model is already here."; exit 0; fi
if [ -f "/old/$FILE" ]; then
  echo "  Found the AI model from an earlier install, reusing it."
  cp "/old/$FILE" "$FILE.part" && mv "$FILE.part" "$FILE"; exit $?
fi
(
  # -T: wget otherwise waits forever on a stalled connection. -c resumes on each retry.
  n=0; until wget -q -c -T 60 -O "$FILE.part" "$URL"; do
    n=$((n+1)); [ $n -ge 30 ] && exit 1
    echo "download stalled, resuming (try $n)" >&2; sleep $((n < 12 ? n * 5 : 60))
  done
) &
pid=$!
while kill -0 $pid 2>/dev/null; do
  s=$(stat -c %s "$FILE.part" 2>/dev/null || echo 0); show $((s * 100 / SIZE)); sleep 2
done
if ! wait $pid; then printf '\n'; echo "download failed after 30 tries" >&2; exit 1; fi
show 100; printf '\n'
echo "  Checking the download..."
if ! echo "$SHA  $FILE.part" | sha256sum -c - >&2; then rm -f "$FILE.part"; echo "checksum mismatch" >&2; exit 1; fi
mv "$FILE.part" "$FILE"
