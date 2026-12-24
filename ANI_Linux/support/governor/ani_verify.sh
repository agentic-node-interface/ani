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

case "${1:-}" in
  identity) echo "$IDENTITY"; exit 0 ;;
  issuer) echo "$ISSUER"; exit 0 ;;
  ids) echo "$REPO_ID $OWNER_ID"; exit 0 ;;
esac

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
  *) echo "usage: sh ani_verify.sh image REF | blob FILE BUNDLE | identity | issuer | ids" >&2; exit 2 ;;
esac
