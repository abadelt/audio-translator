#!/usr/bin/env bash
# Downloads the LiveKit server binary (same version as docker-compose.yml) to
# .cache/livekit-server/, for tests and machines without Docker. Checks the SHA-256.
# On macOS there is no pinned download: the script uses livekit-server from the PATH
# (Homebrew: brew install livekit).
#   scripts/fetch-livekit-server.sh            → prints the path of the binary
set -euo pipefail

VERSION="1.14.1"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIR="$ROOT/.cache/livekit-server/$VERSION"
BIN="$DIR/livekit-server"

if [ "$(uname -s)" = "Darwin" ]; then
  if FOUND="$(command -v livekit-server)"; then
    echo "$FOUND"
    exit 0
  fi
  echo "livekit-server not found in the PATH. On macOS install it with: brew install livekit" >&2
  exit 1
fi

case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) ARCH=linux_amd64; SHA=29343c0fec9fd0ef87e68fd339eb7aae4b8c9c22217db7b5695bb0290f91eb54 ;;
  Linux-aarch64 | Linux-arm64) ARCH=linux_arm64; SHA=b1c0e69aee187f43b31bf819abd269458a1d592cea10a6b2e7b839739740d21b ;;
  *) echo "No pinned LiveKit server binary for $(uname -s)-$(uname -m); use Docker (docker compose up -d livekit)." >&2; exit 1 ;;
esac

if [ -x "$BIN" ]; then
  echo "$BIN"
  exit 0
fi
mkdir -p "$DIR"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
URL="https://github.com/livekit/livekit/releases/download/v$VERSION/livekit_${VERSION}_${ARCH}.tar.gz"
curl -fsSL --retry 3 -o "$TMP/livekit.tgz" "$URL"
echo "$SHA  $TMP/livekit.tgz" | sha256sum -c --quiet -
tar -xzf "$TMP/livekit.tgz" -C "$TMP" livekit-server
install -m 0755 "$TMP/livekit-server" "$BIN"
echo "$BIN"
