#!/bin/sh
# ANI memory tool. Runs OUTSIDE the pod, by the person, never by ANI. Install puts it in place as the `ani-memory`
# program, next to ani-permissions.
#
#   ani-memory delete                        delete ANI's memory and the key that locks it, after you type yes
#   ani-memory show [PERSON]                 print what ANI remembers: the facts, then the days of chats
#   ani-memory export FOLDER [PERSON|--all]  write it as plain text files into FOLDER, which must be new or empty
#
# delete stops ANI if it is open, removes the memory volume ($MEMORY, default ani-memory) and removes the memory key
# ($KEYNAME, default ani-memory-key) from the desktop keyring (secret-tool, app=ani) and from Podman's secret store
# (where earlier versions, and computers with no keyring, keep it). Nothing else: the AI model (its own volume),
# ANI's permissions and ANI itself stay. The next start is a first run: ANI makes a new key and an empty memory.
# ANI itself can never delete its memory (Phil, 2026-12-13); this tool is the person's way to do it without
# uninstalling (V1 memory plan, 2026-12-18).
#
# show and export never change the memory. The host may have no age, so the reading is done by memory_export.py in a
# one-shot container of the governor image ($GOV_IMAGE), like ani-users: no network, no capabilities, read-only root,
# the memory volume mounted read-only. The key goes in as a file, never as an argument or environment value: from the
# keyring through a private tmpfs file (deleted when this ends), else Podman's secret store (--secret), as run_pod.sh
# does. PERSON is an id or name from ani-users list (default: you, the owner); --all exports everyone, a folder each.
# export: FOLDER is made (0700) or must be empty; files are 0600. The container writes straight into FOLDER: rootless
# Podman maps the container's root to your own account, so the files are yours, as the memory volume's files are.
# A memory that cannot be opened (key missing or wrong) writes nothing, and a folder made for it is taken away again.
POD=${POD:-ani}
MEMORY=${MEMORY:-ani-memory}
KEYNAME=${KEYNAME:-ani-memory-key}
GOV_IMAGE=${GOV_IMAGE:-localhost/ani-governor:latest}

usage() { echo "Use: ani-memory delete | show [PERSON] | export FOLDER [PERSON | --all]"; }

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

# --- show and export ---------------------------------------------------------------------------------------------
# The key, as kept by run_pod.sh: one line "b64:" + base64 (an older raw value is read as it is).
kr_get() { v=$(timeout 15 secret-tool lookup app ani key "$KEYNAME" 2>/dev/null)
  case "$v" in b64:*) printf '%s' "${v#b64:}" | base64 -d 2>/dev/null ;; *) printf '%s' "$v" ;; esac; }
KEYDIR=""
forget_key() { [ -n "$KEYDIR" ] && { rm -f "$KEYDIR/key"; rmdir "$KEYDIR" 2>/dev/null; }; KEYDIR=""; }

# Sets KEYOPT, how the key reaches the container. No key at all is not an error here: the reader then says the
# memory cannot be opened (or that there is none yet).
key_option() {
  KEYOPT=""
  if command -v secret-tool >/dev/null 2>&1; then
    k=$(kr_get)
    if [ -n "$k" ]; then
      KEYDIR=$(mktemp -d "${XDG_RUNTIME_DIR:-/dev/shm}/ani-memory.XXXXXX") || return 1
      chmod 700 "$KEYDIR"
      (umask 077; printf '%s\n' "$k" > "$KEYDIR/key") || return 1
      k=""
      KEYOPT="-v $KEYDIR/key:/run/secrets/ani-memory-key:ro,z"
      return 0
    fi
  fi
  in_podman && KEYOPT="--secret $KEYNAME,target=ani-memory-key"
  return 0
}

# Podman, the governor image and the memory volume must be there. $1: what to say when there is no memory.
ready() {
  has_podman || { echo "Podman is not installed, so ANI is not either.${1:+ $1}"; exit 1; }
  podman image exists "$GOV_IMAGE" >/dev/null 2>&1 || { echo "ANI is not installed (no governor image).${1:+ $1}"; exit 1; }
  has_volume || { echo "There is no ANI memory on this computer.${1:+ $1}"; return 1; }
  return 0
}

# Runs memory_export.py in the one-shot container. $OUT: the export folder, mounted at /export (else none).
reader() {
  z=$(date +%z); zs=${z%????}; zh=${z#?}; zm=${zh#??}; zh=${zh%??}   # local time, as run_pod.sh gives the chat
  if [ "$zs" = "-" ]; then ZONE="LOC$zh:$zm"; else ZONE="LOC-$zh:$zm"; fi
  key_option || { echo "ani-memory could not get the memory key ready. Nothing was written."; return 1; }
  set -- --entrypoint python3 "$GOV_IMAGE" /governor/memory_export.py "$@"
  # label=disable: SELinux lets the container write the folder without relabelling it (as run_pod.sh's folders).
  [ -n "$OUT" ] && set -- --security-opt label=disable -v "$OUT:/export" "$@"
  # shellcheck disable=SC2086
  podman run --rm --network none --cap-drop=all --security-opt no-new-privileges --read-only -e "TZ=$ZONE" \
    -v "$MEMORY:/memory:ro" $KEYOPT "$@"
  rc=$?
  forget_key
  case $rc in 0|3|4|5|6|7) return $rc ;; esac
  echo "ani-memory could not read the memory with this ANI. Open ANI once, then try again. Nothing was changed."
  return $rc
}

show() {
  [ $# -le 1 ] || { usage; exit 2; }
  case "${1:-}" in -*) usage; exit 2 ;; esac
  ready "" || exit 0
  OUT=""
  reader show "$@"
  exit $?
}

export_memory() {
  dir=${1:-}
  [ -n "$dir" ] && [ $# -le 2 ] || { usage; exit 2; }
  shift
  case "${1:-}" in --all|"") ;; -*) usage; exit 2 ;; esac
  case "$dir" in *:*|*,*) echo "Choose a folder whose name has no : or , in it. Nothing was exported."; exit 2 ;; esac
  made=0
  if [ -e "$dir" ] || [ -L "$dir" ]; then
    [ -d "$dir" ] || { echo "$dir is not a folder. Nothing was exported."; exit 1; }
    inside=$(ls -A -- "$dir" 2>/dev/null) || { echo "$dir cannot be read. Nothing was exported."; exit 1; }
    [ -z "$inside" ] || {
      echo "$dir is not empty. Choose a new folder, or an empty one, so nothing of yours is mixed in. Nothing was exported."
      exit 1; }
  else
    made=1
  fi
  ready "Nothing was exported." || exit 1
  if [ $made = 1 ]; then
    mkdir -m 700 -- "$dir" 2>/dev/null || { echo "$dir could not be made. Nothing was exported."; exit 1; }
  fi
  chmod 700 "$dir"
  OUT=$(cd -- "$dir" && pwd -P)
  case "$OUT" in
    *:*|*,*) [ $made = 1 ] && rmdir -- "$dir"; echo "Choose a folder whose full path has no : or , in it. Nothing was exported."; exit 2 ;;
    /*) ;;
    *) [ $made = 1 ] && rmdir -- "$dir"; echo "$dir could not be opened. Nothing was exported."; exit 1 ;;
  esac
  reader export /export "$@"
  rc=$?
  if [ $rc != 0 ]; then
    [ $made = 1 ] && rmdir -- "$dir" 2>/dev/null
    exit $rc
  fi
  echo "Saved in $dir. These files are not encrypted: keep them somewhere safe, and delete them when you are done."
  exit 0
}

trap forget_key EXIT
trap 'exit 130' INT TERM

case "${1:-}" in
  delete) delete ;;
  show) shift; show "$@" ;;
  export) shift; export_memory "$@" ;;
  help|-h|--help) usage; exit 0 ;;
  *) usage; exit 2 ;;
esac
