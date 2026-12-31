#!/bin/sh
# ANI in-place upgrade. Runs OUTSIDE the pod, from the launcher (launch.sh), before the pod starts:
#
#   sh upgrade.sh check LAUNCHER   at the start: looks for a newer ANI; upgrades in place when automatic upgrades are on
#   sh upgrade.sh look LAUNCHER    looks only: prints "<version> signed|built", "newest", or nothing (could not tell)
#   sh upgrade.sh apply LAUNCHER   upgrades with no question: the person said yes in the chat, or automatic is on
#   sh upgrade.sh watch LAUNCHER   while ANI is open: looks at once, then every 6 hours, tells the governor (ANI_RESTART_IN/OUT)
#   sh upgrade.sh standing FOLDER  sets automatic upgrades on or off when the person said so in the chat (see below)
#   sh upgrade.sh quiet            waits (2 minutes at most) until no question from a phone is being answered
#   sh upgrade.sh trial LAUNCHER   starts the version just installed; if it cannot start, puts the one before it back
#   sh upgrade.sh back LAUNCHER    puts the version before this one back, nothing else (a server: server_upgrade.sh)
#   sh upgrade.sh publish          prints the version file (latest.txt) for the files in this download
#   sh upgrade.sh files            lists the governor's files (paths under governor/), one per line
#   sh upgrade.sh release          prints release.txt: the "file" lines for this download, baked into the image
#
# Signed releases (SIGNING-V1.md, tasks 316a27b4 and 73ad8dae): when the version file carries
# governor=ghcr.io/agentic-node-interface/ani-governor@sha256:<digest>, the version file itself must carry the
# signature of ANI's release job (latest.txt.sigstore.json beside it, checked by ani_verify.sh) before the upgrade is
# even offered, and after the yes the image digest must carry it too, BEFORE Podman pulls. The new governor is then
# pulled by that digest, never built. The file list and every file's sha256 are taken from release.txt INSIDE the
# signed image, not from the version file, and the image's own manifest.json must name the offered version: a
# tampered version file can neither change a file nor relabel an older signed image as newer. A signed install
# (governor.ref is there) is never offered a version file without governor= (no unsigned build there). An install
# too old to check a signature (no ani_verify.sh, or no pinned cosign) is not offered a signed release: it could not
# be verified, so nothing changes.
#
# check exits 0 = nothing changed (start the current version), 10 = upgraded (the launcher starts again, new version).
# The version file (URL below, fixed: no setting can point an install elsewhere) is plain "key=value" lines and "file <path> <sha256>" lines, never run as code.
# Offline, slow or broken source: nothing is said, the current version starts. Any failure before the switch leaves
# the current version exactly as it was. ANI's memory volume and its key are never touched here: the new pod starts
# on the same ones. (The new run_pod.sh moves a key from Podman's secret store into the keyring at its first start.)
#
# Restarting by itself (Phil 2026-12-24, task 1aa8882e; the governor's half is selfrestart.py). The governor only ever
# asks; this script, outside the box, checks and installs, from the one fixed address, and believes nothing the
# governor says but the word "upgrade" or "restart". `ani-permissions allow upgrades` is standing permission for SIGNED
# versions only; a version built from files is always asked about.
#
# "Always keep me updated", typed in the chat (Phil 2026-12-27, task aeb897b0; before that the setting was a terminal
# command only). The governor leaves the one word "on" or "off" in the file "auto" of its out folder; `standing` reads
# that word and runs this install's own `permissions.sh allow|revoke upgrades`. Anything else in the file changes
# nothing. What the box gains by it: signed versions, checked here as always, install without a question. It cannot
# name an address, a version or a file, and no other permission is ever set this way.
#
# Asked in the chat, from the start (Phil 2026-12-27 bootstrapping order: memory, internet permission, functions,
# self-update; task cc1a268c). `check` no longer asks its own yes/Enter question in the terminal before the chat
# opens: it upgrades only when automatic upgrades are on, and otherwise starts the version in place. `watch` then
# looks at once (not six hours in), and the governor asks in the chat: update now, always, or not now. Only where no
# chat can ask (ANI_ASK_UPGRADE=terminal; the install checks use it) is the terminal question still put.
#
# Going back: before the switch the files, the launcher and the image in use are kept in GOVDIR.previous (image tag
# localhost/ani-governor:previous), with a file "unproven" that run_pod.sh removes once the new version can chat.
# `trial` runs from that older copy, so a broken new upgrade.sh cannot stop it. A version that failed is remembered
# in GOVDIR/skip and not offered again. A new version never gains a permission: nothing here writes the settings.
# Needs, from the launcher: IMAGE FILE VOLUME MEMORY KEYNAME GOVDIR (GOV_IMAGE optional).
HERE=$(cd "$(dirname "$0")" && pwd)
URL=https://raw.githubusercontent.com/agentic-node-interface/ani/main/ANI_Linux/support/latest.txt   # no override (SIGNING-V1 item 6)
pin() { sed -n 's/^ *"'"$1"'": *"\([^"]*@sha256:[0-9a-f]\{64\}\)".*/\1/p' "$HERE/manifest.json" | head -n 1; }
HELPER=$(pin helper)   # manifest.json images.helper: the one list, as in run_pod.sh
GOV_IMAGE=${GOV_IMAGE:-localhost/ani-governor:latest}
POD=${POD:-ani}
SCOPE="ghcr.io/agentic-node-interface/ani-governor"   # the only image ANI's signature is accepted for

version_of() { sed -n 's/.*"version": *"\([0-9][0-9.]*\)".*/\1/p' "$1" | head -n 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

# The governor's files, ONE list for install.sh, publish and the uninstaller: the Containerfile, every file its COPY
# lines put in the image (a folder: each file in it), and the scripts that run outside the pod. A file added to the
# Containerfile is published and installed with no other list to change (an upgrade whose build lacked files failed).
PREV="${GOVDIR:-}.previous"
PREV_IMAGE="localhost/ani-governor:previous"
HOST_FILES="run_pod.sh server_key.sh server_upgrade.sh upgrade.sh permissions.sh users.sh pair.sh memory.sh containment_check.sh event_check.sh model_restart.sh ani_verify.sh searxng/settings.yml"
gov_files() {
  echo Containerfile
  tr -d '\r' < "$HERE/Containerfile" | sed -n 's/^COPY  *\(.*\)  *[^ ]*$/\1/p' | tr ' ' '\n' | while read -r f; do
    case "$f" in
      "") ;;
      */) for g in "$HERE/$f"*; do [ -f "$g" ] && echo "$f${g##*/}"; done ;;
      *) echo "$f" ;;
    esac
  done
  for f in $HOST_FILES; do echo "$f"; done
}
if [ "${1:-}" = files ]; then gov_files; exit 0; fi
# release.txt cannot carry its own sha256; the image's signature covers it.
release() { gov_files | grep -vx release.txt | while read -r f; do echo "file governor/$f $(sha "$HERE/$f")"; done
  echo "file launch.sh $(sha "$HERE/../launch.sh")"; }
if [ "${1:-}" = release ]; then release; exit 0; fi

if [ "${1:-}" = publish ]; then
  S=$(cd "$HERE/.." && pwd)
  echo "# ANI version source. The launcher fetches this file to see whether a newer ANI exists. Regenerate it with:"
  echo "#   sh ANI_Linux/support/governor/upgrade.sh publish > ANI_Linux/support/latest.txt"
  echo "version=$(version_of "$HERE/manifest.json")"
  echo "base=https://raw.githubusercontent.com/agentic-node-interface/ani/main/ANI_Linux/support/"
  echo "image=$(pin model)"                    # manifest.json images.model, the pin install.sh uses too
  # The signed governor, once CI has built, pushed and signed it (ANI_GOVERNOR_REF=<SCOPE>@sha256:...).
  [ -n "${ANI_GOVERNOR_REF:-}" ] && echo "governor=$ANI_GOVERNOR_REF"
  # A model change, when there is one: "model <old file> <new file> <url> <sha256> <bytes>", or for a split model
  # "model2 <old file> <first part> <url> <sha256> <bytes> [<part> <url> <sha256> <bytes>]...". None in this version.
  gov_files | while read -r f; do echo "file governor/$f $(sha "$HERE/$f")"; done
  echo "file launch.sh $(sha "$S/launch.sh")"
  exit 0
fi

# A question from a phone or another program is being answered while this file is there (api.py).
quiet() { i=0; while [ $i -lt "${ANI_QUIET_TRIES:-60}" ] && podman exec "$POD-api" test -e /apilog/busy 2>/dev/null; do
  i=$((i+1)); sleep 2; done; }
if [ "${1:-}" = quiet ]; then quiet; exit 0; fi

# standing FOLDER: exit 0 = the setting was changed, 1 = nothing to do or nothing done.
standing() {
  f="$1/auto"
  [ -f "$f" ] && [ ! -L "$f" ] || return 1
  w=$(head -c 8 "$f" 2>/dev/null | head -n 1 | tr -d '\r'); rm -f "$f"
  case "$w" in
    on) sh "$HERE/permissions.sh" allow upgrades >/dev/null 2>&1 ;;
    off) sh "$HERE/permissions.sh" revoke upgrades >/dev/null 2>&1 ;;
    *) return 1 ;;
  esac
}
if [ "${1:-}" = standing ]; then [ -n "${2:-}" ] && [ -d "$2" ] || exit 1; standing "$2"; exit $?; fi

# Put the version before this one back: files, launcher, image. Memory and key are not touched.
put_back() {
  [ -f "$PREV/run_pod.sh" ] && [ -f "$PREV/launcher" ] || return 1
  podman pod rm -f "$POD" >/dev/null 2>&1; podman rm -f "$POD-model" >/dev/null 2>&1
  bad=$(cat "$PREV/unproven" 2>/dev/null)
  rm -rf "$GOVDIR.failed" "$GOVDIR.back"
  cp -Rp "$PREV" "$GOVDIR.back" || { rm -rf "$GOVDIR.back"; return 1; }
  rm -f "$GOVDIR.back/launcher" "$GOVDIR.back/unproven" "$GOVDIR.back/no-image"
  [ ! -f "$GOVDIR/fresh.seen" ] || cp "$GOVDIR/fresh.seen" "$GOVDIR.back/fresh.seen"    # never forget a newer date
  echo "$bad" > "$GOVDIR.back/skip"
  cp -p "$PREV/launcher" "$LAUNCHER.new" || return 1
  if [ -f "$PREV/no-image" ]; then podman untag "$GOV_IMAGE" >/dev/null 2>&1       # run_pod.sh makes it again
  else podman tag "$PREV_IMAGE" "$GOV_IMAGE" >/dev/null 2>&1 || return 1; fi
  mv "$GOVDIR" "$GOVDIR.failed" && mv "$GOVDIR.back" "$GOVDIR" && mv "$LAUNCHER.new" "$LAUNCHER" || return 1
  rm -rf "$GOVDIR.failed"; rm -f "$PREV/unproven"
}
MODE=${1:-}; LAUNCHER=${2:-}
case "$MODE" in check|look|apply|watch|trial|back) [ -n "$LAUNCHER" ] && [ -n "${GOVDIR:-}" ] ;; *) false ;; esac ||
  { echo "usage: sh upgrade.sh check LAUNCHER | publish"; exit 2; }

# back: 0 = the version before this one is in place again (and this one is in "skip", not offered again).
if [ "$MODE" = back ]; then put_back; exit $?; fi
if [ "$MODE" = trial ]; then
  shift 2
  ANI_UPGRADED=1 ANI_TRIAL=1 "$LAUNCHER" "$@"; rc=$?
  [ -f "$PREV/unproven" ] || exit $rc            # it started; what came after is an ordinary close
  # Closed by the person before it was up (window, Ctrl-C), "ANI is already open", or not 18: not a broken version.
  case $rc in 0|3|129|130|143) exit $rc ;; esac
  printf '\nThe new version of ANI could not start.\n'
  put_back || { echo "The version before it could not be put back either. Start ANI with Start_ANI to install it again; your memory is kept."; exit $rc; }
  echo "The version you had before is back, and your memory is kept. Starting it."
  unset ANI_TRIAL
  ANI_UPGRADED=1 exec "$LAUNCHER" "$@"
fi

automatic() { [ "$(sh "$GOVDIR/permissions.sh" upgrades 2>/dev/null)" = on ]; }

if [ "$MODE" = watch ]; then
  IN=${ANI_RESTART_IN:?}; OUT=${ANI_RESTART_OUT:?}      # on this computer; the governor can only read IN
  EVERY=${ANI_LOOK_EVERY:-21600}; next=$(( $(date +%s) + ${ANI_LOOK_FIRST:-0} )); last=0; word=unknown; ov=""; os=no
  # The offer the governor reads: the version, whether it is a signed one, and whether it installs without a question.
  offer() { auto=off; [ "$os" = yes ] && automatic && auto=on
    printf 'version=%s\nauto=%s\nsigned=%s\n' "$ov" "$auto" "$os" > "$IN/offer.new" && mv "$IN/offer.new" "$IN/offer"; }
  while sleep "${ANI_WATCH_STEP:-5}" && [ -d "$IN" ]; do
    if [ -f "$OUT/ready" ]; then rm -f "$PREV/unproven" "$OUT/ready"; fi
    # "always keep me updated" / "stop automatic updates" in the chat: set it, and say so in the offer at once.
    if standing "$OUT" && [ -n "$ov" ] && [ -f "$IN/offer" ]; then offer; fi
    now=$(date +%s); asked=""
    if [ -f "$OUT/check" ]; then rm -f "$OUT/check"; asked=1; fi
    [ -n "$asked" ] || [ "$now" -ge "$next" ] || continue
    if [ -z "$asked" ] || [ $((now - last)) -ge 60 ]; then      # the box cannot make this computer look more often
      got=$(sh "$GOVDIR/upgrade.sh" look "$LAUNCHER" 2>/dev/null); last=$now; next=$((now + EVERY))
      case "$got" in
        *" signed"|*" built")
          os=no; case "$got" in *" signed") os=yes ;; esac
          word=newer; ov=${got% *}; offer ;;
        newest) word=newest; ov=""; rm -f "$IN/offer" ;;
        *) word=unknown ;;
      esac
    fi
    echo "$now $$ $word" > "$IN/checked.new" && mv "$IN/checked.new" "$IN/checked"
  done
  exit 0
fi
fetch() {  # fetch URL [OUT]: short timeout, quiet
  if command -v curl >/dev/null 2>&1; then curl -fsSL --max-time 5 ${2:+-o "$2"} "$1" 2>/dev/null
  elif command -v wget >/dev/null 2>&1; then wget -q -T 5 -O "${2:--}" "$1" 2>/dev/null
  else return 1; fi
}
W=$(mktemp -d) || exit 0
# Freeze protection (SIGNING-V1 item 4). fresh.seen = "<newest time ANI's signatures vouched the version file was
# current> <when that was last checked>", seconds since 1970. Someone in between can serve an old, genuinely signed
# version file forever, which looks exactly like being offline, so after 30 days without a newer vouched time ANI says
# so at every start, whatever else happens here. Checked at most once a day (each check runs the pinned cosign).
SEEN_FILE="$GOVDIR/fresh.seen"
NOW=$(date +%s)
seen() { w=${1:-}; set -- $(head -n 1 "$SEEN_FILE" 2>/dev/null | tr -d '\r'); s=${1:-0}; c=${2:-0}
  case "$s$c" in *[!0-9]*) s=0; c=0 ;; esac; if [ "$w" = checked ]; then echo "$c"; else echo "$s"; fi; }
stale() {
  [ "$MODE" = check ] || return 0
  [ -f "$GOVDIR/governor.ref" ] && [ "$(seen)" -gt 0 ] && [ $((NOW - $(seen))) -gt 2592000 ] || return 0
  printf '\nANI could not confirm for %s days that it is the newest version. If this computer is online, something\n' \
    $(( (NOW - $(seen)) / 86400 ))
  printf 'may be holding back ANI'"'"'s updates. See https://github.com/agentic-node-interface/ani for the newest version.\n'
}
trap 'stale; rm -rf "$W"' EXIT
fetch "$URL" "$W/latest.txt" || exit 0
val() { sed -n "s/^$1=//p" "$W/latest.txt" | head -n 1 | tr -d '\r'; }
NEW=$(val version); BASE=$(val base); NIMAGE=$(val image)
CUR=$(version_of "$GOVDIR/manifest.json")
case "$NEW" in ""|*[!0-9.]*) exit 0 ;; esac
case "$BASE" in https://*|file://*) ;; *) exit 0 ;; esac
case "$NIMAGE" in ""|*[!A-Za-z0-9./:_@-]*) NIMAGE=$IMAGE ;; esac
# The INSTALLED checker and its pinned cosign do the checking, never anything from the version file or the download.
VERIFY="$GOVDIR/ani_verify.sh"
can_verify() { [ -f "$VERIFY" ] && grep -q '"cosign": *"[^"]*@sha256:[0-9a-f]\{64\}"' "$GOVDIR/manifest.json" 2>/dev/null; }
GREF=$(val governor)
if [ -n "$GREF" ]; then
  d=${GREF#"$SCOPE"@sha256:}
  [ "$d" != "$GREF" ] && [ ${#d} = 64 ] || exit 0
  case "$d" in *[!0-9a-f]*) exit 0 ;; esac
  can_verify || exit 0
elif [ -f "$GOVDIR/governor.ref" ]; then exit 0
elif [ -n "${ANI_SIGNED_ONLY:-}" ]; then exit 0      # a server (server_upgrade.sh): never a version built from files
fi
[ -n "$CUR" ] || CUR=0
# Signed install: once a day, have the installed checker vouch for this version file (its own signature, or the weekly
# fresh.txt naming it) and keep the newest time. A failed check changes nothing and is tried again at the next start.
LATEST_OK=
if [ -n "$GREF" ] && [ -f "$GOVDIR/governor.ref" ] && [ $((NOW - $(seen checked))) -ge 86400 ] &&
    fetch "$URL.sigstore.json" "$W/latest.txt.sigstore.json"; then
  FURL=${URL%latest.txt}fresh.txt
  fetch "$FURL" "$W/fresh.txt" && fetch "$FURL.sigstore.json" "$W/fresh.txt.sigstore.json" || rm -f "$W/fresh.txt"
  t=$(sh "$VERIFY" fresh "$W/latest.txt" "$W/latest.txt.sigstore.json" "$W/fresh.txt" "$W/fresh.txt.sigstore.json" 2>/dev/null)
  case "$t" in ""|*[!0-9]*) ;; *)
    LATEST_OK=1; [ "$t" -gt "$(seen)" ] || t=$(seen); echo "$t $NOW" > "$SEEN_FILE" ;; esac
fi
[ "$NEW" != "$CUR" ] && [ "$(printf '%s\n%s\n' "$CUR" "$NEW" | sort -V | tail -n 1)" = "$NEW" ] ||
  { [ "$MODE" != look ] || echo newest; exit 0; }
# A newer signed version is named: the version file must be signed by ANI's release job, or nothing is said at all.
if [ -n "$GREF" ] && [ -z "$LATEST_OK" ]; then
  fetch "$URL.sigstore.json" "$W/latest.txt.sigstore.json" || exit 0
  sh "$VERIFY" blob "$W/latest.txt" "$W/latest.txt.sigstore.json" >/dev/null 2>&1 || exit 0
fi

# This version was tried here and could not start: wait for the next one.
[ "$(head -n 1 "$GOVDIR/skip" 2>/dev/null)" != "$NEW" ] || exit 0
if [ "$MODE" = look ]; then if [ -n "$GREF" ]; then echo "$NEW signed"; else echo "$NEW built"; fi; exit 0; fi

if [ "$MODE" = check ] && [ -n "$GREF" ] && automatic; then
  printf '\nA newer version of ANI is ready (%s, you have %s), and automatic upgrades are on. Your memory is kept.\n' "$NEW" "$CUR"
elif [ "$MODE" = check ]; then
  # The chat asks (selfrestart.py, told by `watch` right after the start). Here only where no chat can.
  [ "${ANI_ASK_UPGRADE:-chat}" = terminal ] || exit 0
  # Only ask when someone is there to answer (ANI_TEST_TTY lets the tests answer on standard input).
  [ -t 0 ] || [ -n "${ANI_TEST_TTY:-}" ] || exit 0
  printf '\nA newer version of ANI is ready (%s, you have %s). Your memory is kept.\n' "$NEW" "$CUR"
  printf 'Type yes to upgrade now, or press Enter to start this version: '
  read -r answer || exit 0
  case "$(printf '%s' "$answer" | tr 'A-Z' 'a-z' | tr -d ' ')" in yes|y) ;; *) exit 0 ;; esac
fi

no() { printf '\nThe upgrade did not work, nothing was changed. Starting the version you have.\n'; exit 0; }
echo "Upgrading ANI. This needs the internet and can take a few minutes."
# 1. Download and check every file. Only known kinds of names are accepted.
mkdir -p "$W/new/governor"
if [ -n "$GREF" ]; then
  # Signed: the digest must carry the signature of ANI's release job, then it is pulled by that digest, and the file
  # list and the version are taken from INSIDE it.
  sh "$VERIFY" image "$GREF" >/dev/null 2>&1 || no
  podman pull -q "$GREF" >/dev/null 2>&1 || no
  podman run --rm --network none --entrypoint cat "$GREF" /governor/release.txt > "$W/new/governor/release.txt" 2>/dev/null || no
  podman run --rm --network none --entrypoint cat "$GREF" /governor/manifest.json > "$W/image-manifest.json" 2>/dev/null || no
  [ "$(version_of "$W/image-manifest.json")" = "$NEW" ] || no
  grep '^file ' "$W/new/governor/release.txt" | tr -d '\r' > "$W/files"
else
  grep '^file ' "$W/latest.txt" | tr -d '\r' > "$W/files"
fi
[ -s "$W/files" ] || no
while read -r _ f want; do
  # governor/NAME, governor/FOLDER/NAME (one level: tools/, searxng/) or launch.sh; plain characters only.
  case "$f" in *..*|*[!A-Za-z0-9_./-]*|governor/*/*/*) no ;; governor/[A-Za-z_]*/[A-Za-z_]*|governor/[A-Za-z_]*|launch.sh) ;; *) no ;; esac
  case "$want" in *[!0-9a-f]*|"") no ;; esac
  mkdir -p "$(dirname "$W/new/$f")" || no
  fetch "$BASE$f" "$W/new/$f" || no
  [ "$(sha "$W/new/$f")" = "$want" ] || no
done < "$W/files"
[ -f "$W/new/governor/Containerfile" ] && [ -f "$W/new/governor/run_pod.sh" ] && [ -f "$W/new/launch.sh" ] || no
# 2. Build the new governor; get the new chat engine only if it changed.
if [ -n "$GREF" ]; then
  podman tag "$GREF" "localhost/ani-governor:$NEW" >/dev/null 2>&1 || no
  echo release.txt >> "$W/govlist"
else
  podman build -q -t "localhost/ani-governor:$NEW" -f "$W/new/governor/Containerfile" "$W/new/governor" >/dev/null 2>&1 || no
fi
[ "$NIMAGE" = "$IMAGE" ] || podman pull -q "$NIMAGE" >/dev/null 2>&1 || no
# 3. The model: fetched only if this version names a new one for the model this computer has.
NFILE=$FILE
# A split model (parts over GitHub's 2 GiB file limit) is a "model2" line: the first part as in "model", then four
# words per further part. Versions before model2 look only for "model ", so they skip it and keep their model
# rather than fetch half of one.
m=$(grep "^model2 $FILE " "$W/latest.txt" | head -n 1 | tr -d '\r')
[ -n "$m" ] || m=$(grep "^model $FILE " "$W/latest.txt" | head -n 1 | tr -d '\r')
if [ -n "$m" ]; then
  set -- $m
  [ $(( ($# - 6) % 4 )) = 0 ] || no
  NFILE=$3; NURL=$4; NSHA=$5; NSIZE=$6; shift 6; MORE="$*"; chk="$NFILE$NSHA$NSIZE"
  while [ $# -ge 4 ]; do chk="$chk$1$3$4"; shift 4; done
  case "$chk" in *[!A-Za-z0-9._-]*) no ;; esac
  [ -n "$HELPER" ] || no                                 # no helper pin in manifest.json: never pull an unpinned image
  echo "Getting the new AI model (the long part)."
  podman run --rm -v "$VOLUME:/models" -e FILE="$NFILE" -e URL="$NURL" -e SHA="$NSHA" -e SIZE="$NSIZE" -e MORE="$MORE" \
    "$HELPER" sh /models/get_model.sh || no
fi
# 4. Keep the version in use, whole, so it can come back (put_back) if the new one cannot start.
rm -rf "$PREV.new"
cp -Rp "$GOVDIR" "$PREV.new" && cp -p "$LAUNCHER" "$PREV.new/launcher" && echo "$NEW" > "$PREV.new/unproven" &&
  rm -f "$PREV.new/skip" || { rm -rf "$PREV.new"; no; }
if podman image exists "$GOV_IMAGE" 2>/dev/null; then podman tag "$GOV_IMAGE" "$PREV_IMAGE" >/dev/null 2>&1 || { rm -rf "$PREV.new"; no; }
else : > "$PREV.new/no-image"; fi
trap "" HUP INT TERM     # a window closed now must not leave half of each version
rm -rf "$PREV"; mv "$PREV.new" "$PREV" || no
# 5. The switch: stop the old pod, put the new files in place, rewrite the launcher. Memory and key stay as they are.
undo() { put_back && no; printf '\nThe upgrade stopped half way. Start ANI with Start_ANI to install it again; your memory is kept.\n'; exit 0; }
[ "$MODE" = check ] || quiet
podman pod rm -f "$POD" >/dev/null 2>&1
podman tag "localhost/ani-governor:$NEW" "$GOV_IMAGE" >/dev/null 2>&1 || undo
grep '^file governor/' "$W/files" | sed 's/^file governor\///; s/ .*//' >> "$W/govlist"
while read -r f; do
  mkdir -p "$GOVDIR/$(dirname "$f")" && cp "$W/new/governor/$f" "$GOVDIR/.new" && mv "$GOVDIR/.new" "$GOVDIR/$f" || undo
done < "$W/govlist"
rm -f "$GOVDIR/skip"
cp "$W/govlist" "$GOVDIR/files.txt" || undo   # for the uninstaller
# The signed digest this version came from: run_pod.sh pulls that same digest again if the image is ever missing
# (a digest cannot be moved), instead of building an unsigned one from these files. A built version has no such file.
if [ -n "$GREF" ]; then echo "$GREF" > "$GOVDIR/governor.ref"; else rm -f "$GOVDIR/governor.ref"; fi
{
  echo '#!/bin/sh'
  echo "IMAGE='$NIMAGE'; FILE='$NFILE'; VOLUME='$VOLUME'; MEMORY='$MEMORY'; KEYNAME='$KEYNAME'"
  echo "GOV_IMAGE='$GOV_IMAGE'; GOVDIR='$GOVDIR'"
  tr -d '\r' < "$W/new/launch.sh"
} > "$LAUNCHER.new" && chmod +x "$LAUNCHER.new" && mv "$LAUNCHER.new" "$LAUNCHER" || undo
echo "ANI is upgraded to $NEW."
exit 10
