#!/usr/bin/env bash
# Development and acceptance: LiveKit server (dev keys, this machine only) plus a demo Session
# with Listener delivery on $PORT (default 8000). Ctrl+C stops both.
#
#   scripts/dev-listeners.sh                 # Listener page: http://localhost:$PORT/
#
# The demo is the generated 90-minute talk de→en with fake engines (made on first use in
# data/dev/). From Session second 60 to 80 the translation fails on purpose: Passthrough
# ("Originalton" on the page), then it returns. Settings via environment:
#   PORT            port of the Listener page (default 8000)
#   LIVEKIT_PORT    port of the LiveKit server (default 7880); an already running one is used
#   DEMO_OUTAGE     "from-until" in seconds, e.g. 60-80 (default); "none" for no outage
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PORT="${PORT:-8000}"
LIVEKIT_PORT="${LIVEKIT_PORT:-7880}"
DEMO_OUTAGE="${DEMO_OUTAGE:-60-80}"
DIR="$ROOT/data/dev"
mkdir -p "$DIR"

LK_PID=""
cleanup() {
  if [ -n "$LK_PID" ]; then kill "$LK_PID" 2>/dev/null || true; fi
}
trap cleanup EXIT

if curl -fsS -m 2 "http://127.0.0.1:$LIVEKIT_PORT/" >/dev/null 2>&1; then
  echo "Using the LiveKit server on port $LIVEKIT_PORT (dev keys expected)."
else
  BIN="$(scripts/fetch-livekit-server.sh)"
  "$BIN" --dev --bind 127.0.0.1 --port "$LIVEKIT_PORT" --rtc.tcp_port "$((LIVEKIT_PORT + 1))" \
    --rtc.port_range_start 50000 --rtc.port_range_end 50200 >"$DIR/livekit.log" 2>&1 &
  LK_PID=$!
  for _ in $(seq 1 100); do
    curl -fsS -m 1 "http://127.0.0.1:$LIVEKIT_PORT/" >/dev/null 2>&1 && break
    sleep 0.1
  done
  echo "LiveKit server started on port $LIVEKIT_PORT (log: $DIR/livekit.log)."
fi

TALK="$DIR/long-talk-de-en"
if [ ! -f "$TALK/audio.wav" ]; then
  uv run --frozen audio-translator replay generate replay/long-talk/generator.yaml \
    --direction de-en --out "$TALK"
fi

OUTAGE=""
if [ "$DEMO_OUTAGE" != "none" ]; then
  OUTAGE=", fail_from_s: ${DEMO_OUTAGE%-*}, fail_until_s: ${DEMO_OUTAGE#*-}"
fi
cat >"$DIR/session.yaml" <<YAML
# Written by scripts/dev-listeners.sh
session: {source_language: de, target_language: en, seed: 42}
input: {type: file, path: $TALK/audio.wav}
timeouts: {stage_timeout_s: 4.0}
engines:
  recognition: {engine: fake, script: $TALK/script.yaml}
  translation: {engine: fake, wordlist: $ROOT/replay/long-talk/wordlist-de-en.yaml$OUTAGE}
  synthesis: {engine: fake, chars_per_second: 14}
records: {dir: $DIR/sessions}
listeners:
  enabled: true
  address: localhost
  port: $PORT
  wifi: {ssid: "Demo-Gast", password: "demo-passwort"}
YAML

export LIVEKIT_URL="ws://localhost:$LIVEKIT_PORT" LIVEKIT_API_KEY=devkey LIVEKIT_API_SECRET=secret
uv run --frozen audio-translator session --config "$DIR/session.yaml" &
SESSION_PID=$!
# Ctrl+C or a stop signal ends the Session gracefully (pages show "ended"), then LiveKit
trap 'kill -TERM "$SESSION_PID" 2>/dev/null || true' INT TERM
while kill -0 "$SESSION_PID" 2>/dev/null; do
  wait "$SESSION_PID" || true
done
