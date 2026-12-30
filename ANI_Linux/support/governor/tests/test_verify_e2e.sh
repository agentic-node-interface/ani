#!/bin/sh
# ani_verify.sh against the real thing (opt-in: ANI_VERIFY_E2E=1; needs Podman and the internet). The stand-in tests
# in .github/tests/test_install_checks.sh prove the order of the steps; this proves the pinned cosign itself accepts
# the right keyless signer and refuses everything else. ANI has no signed release yet, so the "right signer" cases
# use a COPY of ani_verify.sh whose fixed signer is swapped for the one that really signed a public artifact:
#   image: ghcr.io/stefanprodan/podinfo 6.7.1, signed keylessly by its GitHub Actions release workflow on a tag
#          (the same kind of signer ANI's release job is);
#   file:  fixtures/signed-by-someone-else.txt, cosign v3.1.7's own checksum file with its .sigstore.json bundle.
# The real ani_verify.sh must refuse both: neither was signed by ANI's release job.
[ "${ANI_VERIFY_E2E:-}" = 1 ] || { echo "skipped (set ANI_VERIFY_E2E=1; needs Podman and the internet)"; exit 0; }
G=$(cd "$(dirname "$0")/.." && pwd); FX="$G/tests/fixtures"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
PASS=0; FAIL=0
check() { if eval "$2" >/dev/null 2>&1; then PASS=$((PASS+1)); echo "ok   $1"; else FAIL=$((FAIL+1)); echo "FAIL $1"; fi; }
IMG="ghcr.io/stefanprodan/podinfo@sha256:862ca45e61b32392f7941a1bdfdbe5ff8b6899070135f1bdca1c287d0057fc94"
# The file fixture was signed by a Google service account, so its certificate has no GitHub repository or owner id to
# pin. Its stand-in "file" therefore leaves out the id check too (IDS=off); "fileids" is the same stand-in with the id
# check kept, and must refuse the file cosign accepts. The real ani_verify.sh is never changed.
variant() {  # [IDS=off] variant NAME SCOPE IDENTITY ISSUER [REPO TRIGGER] : a copy of ani_verify.sh with another fixed signer
  mkdir -p "$T/$1"; cp "$G/manifest.json" "$T/$1/"   # no REPO: no GitHub pins (the file fixture is not GitHub-signed)
  awk -v s="$2" -v i="$3" -v o="$4" -v r="${5:-}" -v t="${6:-}" -v ids="${IDS:-on}" '
    ids == "off" && /^    ids_ok "\$b" \|\| / { next }
    /^SCOPE=/ { print "SCOPE=\"" s "\""; next }
    /^REPO=/ { print "REPO=\"" r "\""; next }
    /^TRIGGER=/ { print "TRIGGER=\"" t "\""; next }
    /^PINS=/ && r == "" { print "PINS="; next }
    /^IDENTITY=/ { print "IDENTITY=\047" i "\047"; next }
    /^ISSUER=/ { print "ISSUER=\"" o "\""; next } { print }' "$G/ani_verify.sh" > "$T/$1/ani_verify.sh"
}
GH="https://token.actions.githubusercontent.com"
variant img ghcr.io/stefanprodan/podinfo '^https://github\\.com/stefanprodan/podinfo/\\.github/workflows/release\\.yml@refs/tags/[0-9]+(\\.[0-9]+)*$' "$GH" stefanprodan/podinfo push
variant imgrepo ghcr.io/stefanprodan/podinfo '^https://github\\.com/stefanprodan/podinfo/\\.github/workflows/release\\.yml@refs/tags/[0-9]+(\\.[0-9]+)*$' "$GH" agentic-node-interface/ani push
variant imgtrig ghcr.io/stefanprodan/podinfo '^https://github\\.com/stefanprodan/podinfo/\\.github/workflows/release\\.yml@refs/tags/[0-9]+(\\.[0-9]+)*$' "$GH" stefanprodan/podinfo workflow_call
variant imgani ghcr.io/stefanprodan/podinfo "$(sh "$G/ani_verify.sh" identity | sed 's/\\/\\\\/g')" "$GH"
variant imgissuer ghcr.io/stefanprodan/podinfo '^https://github\\.com/stefanprodan/podinfo/\\.github/workflows/release\\.yml@refs/tags/[0-9]+(\\.[0-9]+)*$' "https://accounts.google.com"
IDS=off; variant file x '^keyless@projectsigstore\\.iam\\.gserviceaccount\\.com$' "https://accounts.google.com"
IDS=on; variant fileids x '^keyless@projectsigstore\\.iam\\.gserviceaccount\\.com$' "https://accounts.google.com"
cp "$FX/signed-by-someone-else.txt" "$T/changed.txt"; echo "one more line" >> "$T/changed.txt"

check "image signed by its GitHub release workflow on a tag: accepted when that workflow is the fixed signer" \
  'sh "$T/img/ani_verify.sh" image "$IMG"'
check "the same image when ANI's release workflow is the fixed signer: refused" '! sh "$T/imgani/ani_verify.sh" image "$IMG"'
check "the same image, right workflow but the job ran in another repository: refused" '! sh "$T/imgrepo/ani_verify.sh" image "$IMG"'
check "the same image, right workflow but another trigger (workflow_call): refused" '! sh "$T/imgtrig/ani_verify.sh" image "$IMG"'
check "the same image, right workflow but another issuer: refused" '! sh "$T/imgissuer/ani_verify.sh" image "$IMG"'
check "the real ani_verify.sh refuses an image that is not ANI's governor" '! sh "$G/ani_verify.sh" image "$IMG"'
check "an ANI governor digest that nobody signed: refused" \
  '! sh "$G/ani_verify.sh" image "ghcr.io/agentic-node-interface/ani-governor@sha256:$(printf %064d 7)"'
check "file with its bundle: accepted when its real signer is the fixed signer" \
  'sh "$T/file/ani_verify.sh" blob "$FX/signed-by-someone-else.txt" "$FX/signed-by-someone-else.txt.sigstore.json"'
check "the same file and signer with the GitHub id check kept: refused by that check, after cosign accepted it" \
  '! sh "$T/fileids/ani_verify.sh" blob "$FX/signed-by-someone-else.txt" "$FX/signed-by-someone-else.txt.sigstore.json" 2> "$T/ids.err" &&
   grep -q "Verified OK" "$T/ids.err" && grep -q "repository or owner id differs" "$T/ids.err"'
check "the same file with one line added: refused" \
  '! sh "$T/file/ani_verify.sh" blob "$T/changed.txt" "$FX/signed-by-someone-else.txt.sigstore.json"'
check "the real ani_verify.sh refuses a file signed by someone else" \
  '! sh "$G/ani_verify.sh" blob "$FX/signed-by-someone-else.txt" "$FX/signed-by-someone-else.txt.sigstore.json"'
check "a bundle that is not a signature: refused" \
  'echo "{}" > "$T/empty.json"; ! sh "$T/file/ani_verify.sh" blob "$FX/signed-by-someone-else.txt" "$T/empty.json"'
echo "$PASS passed, $FAIL failed"; [ "$FAIL" = 0 ]
