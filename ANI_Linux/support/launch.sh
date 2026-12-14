# Opens the ANI chat. Install puts this file in place as the `ani-chat` program, with IMAGE, FILE, VOLUME, MEMORY,
# KEYNAME, GOV_IMAGE and GOVDIR set in the lines above it.
#
# It starts the governor pod (run_pod.sh in GOVDIR): the governor container checks every message before the model
# sees it and keeps ANI's memory; the model container answers on the pod's own loopback, with no published port.
# The memory volume and its key are the same ones as before, so earlier chats are still remembered. A key is made
# only when there is no memory yet, and ANI never erases its memory.
[ "$(uname -s)" = "Darwin" ] && podman machine start >/dev/null 2>&1
GOVDIR=${GOVDIR:-$HOME/.local/share/ani/governor}
if [ ! -f "$GOVDIR/run_pod.sh" ]; then
  echo "ANI's files are missing. Start ANI with Start_ANI to install it again; your memory is kept."
  exit 1
fi
export IMAGE FILE VOLUME MEMORY KEYNAME
[ -n "${GOV_IMAGE:-}" ] && export GOV_IMAGE
exec sh "$GOVDIR/run_pod.sh" "$@"
