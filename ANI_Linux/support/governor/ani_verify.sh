#!/bin/sh
# ANI's signature check (keyless, task 73ad8dae). Runs OUTSIDE the pod, from install.sh and upgrade.sh, BEFORE Podman
# pulls ANI's governor and before anything is taken from a version file:
#
#   sh ani_verify.sh image ghcr.io/agentic-node-interface/ani-governor@sha256:<digest>
#   sh ani_verify.sh blob FILE BUNDLE        FILE is latest.txt, BUNDLE is latest.txt.sigstore.json
#   sh ani_verify.sh identity | issuer | ids prints the pinned signer (the release job checks itself with these)
#
# Exit 0 only when the image digest or the file was signed by ANI's own release job: the GitHub Actions workflow
# .github/workflows/sign-governor.yml in github.com/agentic-node-interface/ani, running on a version tag. Anything
# else exits non-zero and says why on standard error: another repository or workflow, a branch, a missing
# signature, a changed file, no internet, no cosign.
#
# Keyless (Sigstore): nobody holds a signing key. GitHub gives the release job a short-lived identity, Sigstore's
# certificate authority (Fulcio) writes that identity into a certificate valid for minutes, and the signature is
# recorded in Sigstore's public log (Rekor). The check is "the certificate names ANI's release workflow, it was
# issued for GitHub Actions, and the signature is in the log".
#
# cosign does the checking. It is not installed on the computer: it runs from its own image, pinned by sha256 in
# manifest.json "images" like every other program ANI brings, in a box with no write access and no privileges. It
# needs the internet (the registry, and Sigstore's root of trust).
#
# The signer below is fixed here on purpose. No environment variable or argument can change it.
HERE=$(cd "$(dirname "$0")" && pwd)
SCOPE="ghcr.io/agentic-node-interface/ani-governor"   # the only image ANI's signature is accepted for
IDENTITY='^https://github\.com/agentic-node-interface/ani/\.github/workflows/sign-governor\.yml@refs/tags/v[0-9]+(\.[0-9]+)*$'
ISSUER="https://token.actions.githubusercontent.com"
# The SAN names the workflow file that RAN, which for a reusable workflow is the called file, not the caller. So the
# repository the job ran in, and that a tag push started it, are pinned too (gonk review, finding 6). Fixed here too.
REPO="agentic-node-interface/ani"
TRIGGER="push"
PINS="--certificate-github-workflow-repository=$REPO --certificate-github-workflow-trigger=$TRIGGER"   # no spaces: split on purpose

# Names can be re-registered: if the agentic-node-interface account were deleted, someone could take the name, make
# an "ani" repository with the same workflow, and every check above would pass. GitHub's numeric ids are never
# reused, and Fulcio writes them into the certificate (extensions 1.3.6.1.4.1.57264.1.15 = repository id, .17 = owner
# id). cosign has no flag for them, so ids_ok reads them from the certificate in latest.txt's bundle after cosign has
# accepted it. The image check needs no id pin of its own: its digest is only ever taken from a latest.txt that
# passed this check. Numbers from the GitHub API, 2026-12-24 (repos/agentic-node-interface/ani: id, owner.id).
REPO_ID="1491804007"
OWNER_ID="371576362"

# Freeze protection (SIGNING-V1 item 4, Phil 12-24 13:32). Someone between a computer and GitHub can keep serving an
# OLD, genuinely signed latest.txt, so the person never hears of a newer ANI. TUF's answer is a short-lived signed
# timestamp; this is the Sigstore-native form. The time is the notBefore of the signing certificate: Fulcio writes it
# when the job signs, and nobody can get a certificate dated later than its real signing. A weekly job
# (freshness.yml, on main, started by its schedule) signs fresh.txt = "latest.txt with this sha256 is still the
# current one". It cannot sign a release: it is another identity, and fresh.txt only ever names a latest.txt that
# the release job signed. The newest trusted time of the two is printed; upgrade.sh says so when it gets old.
FRESH_IDENTITY='^https://github\.com/agentic-node-interface/ani/\.github/workflows/freshness\.yml@refs/heads/main$'
FRESH_TRIGGER="schedule"
FPINS="--certificate-github-workflow-repository=$REPO --certificate-github-workflow-trigger=$FRESH_TRIGGER"

case "${1:-}" in
  identity) echo "$IDENTITY"; exit 0 ;;
  issuer) echo "$ISSUER"; exit 0 ;;
  ids) echo "$REPO_ID $OWNER_ID"; exit 0 ;;
  fresh-identity) echo "$FRESH_IDENTITY"; exit 0 ;;
esac

# cert_hex BUNDLE: the bundle's one certificate as hex bytes, each with a space before it (" 30 82 ..."), or nothing.
cert_hex() {
  j=$(tr -d ' \n\r\t' < "$1")
  [ "$(printf %s "$j" | grep -o '"rawBytes"' | wc -l | tr -d ' ')" = 1 ] || return 1
  c=$(printf %s "$j" | sed -n 's/.*"certificate":{"rawBytes":"\([A-Za-z0-9+/=]*\)".*/\1/p
    s/.*"x509CertificateChain":{"certificates":\[{"rawBytes":"\([A-Za-z0-9+/=]*\)".*/\1/p' | head -n 1)
  [ -n "$c" ] || return 1
  printf %s "$c" | base64 -d 2>/dev/null | od -An -v -tx1 | tr '\n' ' ' | tr -s ' '
}
# signed_at BUNDLE: the certificate's notBefore as seconds since 1970 (UTC). Validity is SEQUENCE { UTCTime notBefore,
# UTCTime notAfter } = 30 1e 17 0d <13 bytes YYMMDDHHMMSSZ> 17 0d ..., matched byte by byte. Anything else: nothing.
signed_at() {
  h=$(cert_hex "$1") || return 1
  t=$(printf ' %s ' "$h" | sed -n 's/.* 30 1e 17 0d \(\(3[0-9] \)\{12\}\)5a 17 0d .*/\1/p' | head -n 1)
  [ -n "$t" ] || return 1
  t=$(printf %s "$t" | sed 's/3\([0-9]\) */\1/g')   # the 12 ASCII digits
  [ ${#t} = 12 ] || return 1
  y=${t%??????????}; y=$(( 2000 + ${y#0} )); r=${t#??}
  m=${r%????????}; r=${r#??}; d=${r%??????}; r=${r#??}; H=${r%????}; r=${r#??}; M=${r%??}; S=${r#??}
  m=${m#0}; d=${d#0}; H=${H#0}; M=${M#0}; S=${S#0}
  # days since 1970-01-01 (Howard Hinnant's days_from_civil): integers only, no date(1) differences between systems
  [ "$m" -le 2 ] && y=$((y - 1))
  yoe=$((y % 400)); era=$((y / 400))
  if [ "$m" -gt 2 ]; then mp=$((m - 3)); else mp=$((m + 9)); fi
  doy=$(( (153 * mp + 2) / 5 + d - 1 )); doe=$(( yoe * 365 + yoe / 4 - yoe / 100 + doy ))
  echo $(( (era * 146097 + doe - 719468) * 86400 + H * 3600 + M * 60 + S ))
}
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum < "$1" | cut -d' ' -f1
  else shasum -a 256 < "$1" | cut -d' ' -f1; fi; }

# ext OIDLAST VALUE: the hex of one whole non-critical extension, SEQUENCE { OID 1.3.6.1.4.1.57264.1.<n>,
# OCTET STRING { UTF8String VALUE } }, exactly as Fulcio writes it. Ids are short decimal strings, so every length is
# one byte. A git ref or repository name cannot carry these bytes (control characters), so a match is the extension.
ext() { n=${#2}; printf '30%02x060a2b0601040183bf3001%s04%02x0c%02x%s' $((n + 16)) "$1" $((n + 2)) "$n" \
  "$(printf %s "$2" | od -An -v -tx1 | tr -d ' \n')"; }
ids_ok() {  # ids_ok BUNDLE : the bundle holds exactly one certificate and it names ANI's repository and owner ids
  j=$(tr -d ' \n\r\t' < "$1")
  [ "$(printf %s "$j" | grep -o '"rawBytes"' | wc -l | tr -d ' ')" = 1 ] || return 1
  c=$(printf %s "$j" | sed -n 's/.*"certificate":{"rawBytes":"\([A-Za-z0-9+/=]*\)".*/\1/p
    s/.*"x509CertificateChain":{"certificates":\[{"rawBytes":"\([A-Za-z0-9+/=]*\)".*/\1/p' | head -n 1)
  [ -n "$c" ] || return 1
  h=$(printf %s "$c" | base64 -d 2>/dev/null | od -An -v -tx1 | tr -d ' \n')
  case "$h" in *"$(ext 0f "$REPO_ID")"*) ;; *) return 1 ;; esac
  case "$h" in *"$(ext 11 "$OWNER_ID")"*) ;; *) return 1 ;; esac
}

pin() { sed -n 's/^ *"'"$1"'": *"\([^"]*@sha256:[0-9a-f]\{64\}\)".*/\1/p' "$HERE/manifest.json" | head -n 1; }
COSIGN=$(pin cosign)
[ -n "$COSIGN" ] || { echo "ani_verify: no pinned cosign in manifest.json, nothing can be checked" >&2; exit 1; }
box() {
  podman run --rm --read-only --tmpfs /tmp -e HOME=/tmp --cap-drop all --security-opt no-new-privileges \
    --security-opt label=disable "$@"
}

case "${1:-}" in
  image)
    ref=${2:-}; d=${ref#"$SCOPE"@sha256:}
    { [ "$d" != "$ref" ] && [ ${#d} = 64 ] && case "$d" in *[!0-9a-f]*) false ;; esac; } ||
      { echo "ani_verify: not ANI's governor by digest: $ref" >&2; exit 1; }
    box "$COSIGN" verify --certificate-identity-regexp "$IDENTITY" --certificate-oidc-issuer "$ISSUER" \
      $PINS "$ref" >/dev/null
    ;;
  blob)
    f=${2:-}; b=${3:-}
    [ -f "$f" ] && [ -s "$b" ] || { echo "ani_verify: the file or its signature is missing" >&2; exit 1; }
    f=$(cd "$(dirname "$f")" && pwd)/$(basename "$f"); b=$(cd "$(dirname "$b")" && pwd)/$(basename "$b")
    # Read-only mounts; user 0 inside the box is the person's own user outside it (rootless), so it can read them.
    box --user 0 -v "$f:/in/blob:ro" -v "$b:/in/bundle:ro" "$COSIGN" verify-blob --bundle /in/bundle \
      --certificate-identity-regexp "$IDENTITY" --certificate-oidc-issuer "$ISSUER" \
      $PINS /in/blob >/dev/null || exit 1
    ids_ok "$b" || { echo "ani_verify: signed, but not by ANI's own repository (GitHub repository or owner id differs)" >&2; exit 1; }
    ;;
  fresh)
    # fresh LATEST BUNDLE [FRESH FRESH_BUNDLE]: LATEST must pass the blob check above (exit 1 otherwise); prints the
    # newest trusted time anyone vouched that it is current: its own signing, or a fresh.txt naming its sha256 and
    # signed by the weekly job. A missing, unsigned or mismatched fresh.txt is ignored, never trusted.
    sh "$0" blob "${2:-}" "${3:-}" || exit 1
    t=$(signed_at "$3") || { echo "ani_verify: no signing time in the bundle" >&2; exit 1; }
    fr=${4:-}; fb=${5:-}
    if [ -f "$fr" ] && [ -s "$fb" ] && [ "$(sed -n 's/^latest_sha256=//p' "$fr" | head -n 1 | tr -d '\r')" = "$(sha256 "$2")" ]; then
      fr=$(cd "$(dirname "$fr")" && pwd)/$(basename "$fr"); fb=$(cd "$(dirname "$fb")" && pwd)/$(basename "$fb")
      if box --user 0 -v "$fr:/in/blob:ro" -v "$fb:/in/bundle:ro" "$COSIGN" verify-blob --bundle /in/bundle \
          --certificate-identity-regexp "$FRESH_IDENTITY" --certificate-oidc-issuer "$ISSUER" \
          $FPINS /in/blob >/dev/null 2>&1 && ids_ok "$fb"; then
        f=$(signed_at "$fb") && [ "$f" -gt "$t" ] && t=$f
      fi
    fi
    echo "$t"
    ;;
  *) echo "usage: sh ani_verify.sh image REF | blob FILE BUNDLE | fresh LATEST BUNDLE [FRESH BUNDLE] | identity | issuer | ids | fresh-identity" >&2; exit 2 ;;
esac
