#!/bin/sh
# Runs inside the small helper container during install: puts age, the program that encrypts ANI's memory, into
# the ANI storage volume (https://age-encryption.org, release files from github.com/FiloSottile/age).
# Needs VER, SHA_AMD64 and SHA_ARM64 in the environment. Detail goes to the log.
cd /models || exit 1
mkdir -p bin
if [ -x bin/age ] && [ -x bin/age-keygen ]; then exit 0; fi
case "$(uname -m)" in
  x86_64|amd64)  ARCH=amd64; SHA=$SHA_AMD64 ;;
  aarch64|arm64) ARCH=arm64; SHA=$SHA_ARM64 ;;
  *) echo "no age build for $(uname -m)" >&2; exit 1 ;;
esac
PART=age.tar.gz.part
n=0; until wget -q -T 60 -O "$PART" "https://github.com/FiloSottile/age/releases/download/$VER/age-$VER-linux-$ARCH.tar.gz"; do
  n=$((n+1)); [ $n -ge 10 ] && { echo "age download failed" >&2; exit 1; }
  sleep $((n * 3))
done
if ! echo "$SHA  $PART" | sha256sum -c - >&2; then rm -f "$PART"; echo "checksum mismatch" >&2; exit 1; fi
tar -xzf "$PART" -C bin --strip-components 1 age/age age/age-keygen age/LICENSE || exit 1
mv bin/LICENSE bin/age-LICENSE
rm -f "$PART"
chmod 755 bin/age bin/age-keygen
