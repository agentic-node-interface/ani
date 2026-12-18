#!/bin/sh
# ANI memory tool. Runs OUTSIDE the pod, by the person, never by ANI. Install puts it in place as the `ani-memory`
# program, next to ani-permissions.
#
#   ani-memory delete          delete ANI's memory and the key that locks it, after you type yes
#   ani-memory show            (not in this version yet; in the chat, type /memory)
#   ani-memory export FOLDER   (not in this version yet)
#
# delete stops ANI if it is open, removes the memory volume ($MEMORY, default ani-memory) and removes the memory key
# ($KEYNAME, default ani-memory-key) from the desktop keyring (secret-tool, app=ani) and from Podman's secret store
# (where earlier versions, and computers with no keyring, keep it). Nothing else: the AI model (its own volume),
# ANI's permissions and ANI itself stay. The next start is a first run: ANI makes a new key and an empty memory.
# ANI itself can never delete its memory (Phil, 2026-12-13); this tool is the person's way to do it without
# uninstalling (V1 memory plan, 2026-12-18).
POD=${POD:-ani}
MEMORY=${MEMORY:-ani-memory}
KEYNAME=${KEYNAME:-ani-memory-key}

usage() { echo "Use: ani-memory delete | show | export FOLDER"; }

has_podman() { command -v podman >/dev/null 2>&1; }
has_volume() { has_podman && podman volume exists "$MEMORY" >/dev/null 2>&1; }
in_podman() { has_podman && podman secret inspect "$KEYNAME" >/dev/null 2>&1; }
# The key's value is only tested for being there, never printed or kept.
in_keyring() { command -v secret-tool >/dev/null 2>&1 &&
  [ -n "$(timeout 15 secret-tool lookup app ani key "$KEYNAME" 2>/dev/null)" ]; }
running() { has_podman && { podman pod exists "$POD" >/dev/null 2>&1 ||
  podman container exists "$POD-model" >/dev/null 2>&1 || podman container exists "$POD-discovery" >/dev/null 2>&1; }; }

delete() {
  # Only ever the memory volume. A name that is empty or looks like the model's volume is refused outright.
  case "$MEMORY" in
    ""|*models*) echo "ANI's memory volume name ('$MEMORY') does not look right. Nothing was changed."; exit 2 ;;
  esac
  vol=0; kr=0; ps=0
  has_volume && vol=1
  in_keyring && kr=1
  in_podman && ps=1
  if [ $vol = 0 ] && [ $kr = 0 ] && [ $ps = 0 ]; then
    echo "There is no ANI memory on this computer to delete. Nothing was changed."
    exit 0
  fi
  echo "This deletes everything ANI remembers about you, for good:"
  [ $vol = 1 ] && echo "  - ANI's memory of your chats and the facts it knows about you (Podman volume $MEMORY)"
  [ $kr = 1 ] && echo "  - the key that locks that memory, in your keyring"
  [ $ps = 1 ] && echo "  - the key that locks that memory, in Podman's secret store"
  echo "ANI is stopped first if it is open. Your AI model, ANI's permissions and ANI itself are kept."
  echo "Next time you open ANI, it starts as if meeting you for the first time. This cannot be undone."
  printf "Type yes to delete it: "
  IFS= read -r sure || sure=""     # exactly "yes": no spaces trimmed, no other case
  if [ "$sure" != yes ]; then echo "Nothing was changed."; exit 1; fi

  if running; then
    echo "Stopping ANI..."
    # One name per call: Podman 4.9 removes nothing if one is missing (as in run_pod.sh's cleanup).
    podman pod rm -f "$POD" >/dev/null 2>&1
    podman rm -f "$POD-model" >/dev/null 2>&1
    podman rm -f "$POD-discovery" >/dev/null 2>&1
    if running; then echo "ANI could not be stopped. Close the ANI chat and run this again. Nothing was deleted."; exit 1; fi
    echo "ANI is stopped."
  else
    echo "ANI is not running."
  fi

  # The memory first: if it cannot go, the key stays too, so nothing is left half done.
  if [ $vol = 1 ] || has_volume; then
    podman volume rm "$MEMORY" >/dev/null 2>&1
    if has_volume; then echo "ANI's memory could not be removed (Podman volume $MEMORY). The key was kept."; exit 1; fi
    echo "Removed ANI's memory."
  else
    echo "ANI's memory was already gone."
  fi

  left=""
  if [ $kr = 1 ] || in_keyring; then
    timeout 15 secret-tool clear app ani key "$KEYNAME" >/dev/null 2>&1
    if in_keyring; then left="$left keyring"; echo "The key in your keyring could not be removed.";
    else echo "Removed the memory key from your keyring."; fi
  else
    echo "There was no memory key in your keyring."
  fi
  if [ $ps = 1 ] || in_podman; then
    podman secret rm "$KEYNAME" >/dev/null 2>&1
    if in_podman; then left="$left podman"; echo "The key in Podman's secret store could not be removed.";
    else echo "Removed the memory key from Podman's secret store."; fi
  else
    echo "There was no memory key in Podman's secret store."
  fi
  if [ -n "$left" ]; then
    echo "ANI's memory is deleted, but its old key is still there. Run ani-memory delete again to remove it."
    exit 1
  fi
  echo "Done. ANI's memory is deleted. Next time you open ANI, it starts fresh."
  exit 0
}

case "${1:-}" in
  delete) delete ;;
  show) echo "This version of ani-memory can't show the memory yet. In the ANI chat, type /memory to see it."; exit 3 ;;
  export) echo "This version of ani-memory can't export the memory yet."; exit 3 ;;
  help|-h|--help) usage; exit 0 ;;
  *) usage; exit 2 ;;
esac
