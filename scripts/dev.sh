#!/usr/bin/env bash
# Development and acceptance: LiveKit server (dev keys, this machine only) plus the web app
# with the Operator view (PROJ-5) on $PORT (default 8000). Ctrl+C stops both.
#
#   scripts/dev.sh
#     Listener page:  http://localhost:$PORT/
#     QR page:        http://localhost:$PORT/qr
#     Operator view:  http://localhost:$PORT/operator   (password: $OPERATOR_PASSWORD,
#                                                        default "operator-dev-password")
#
# No audio hardware needed: the app uses simulated recording devices from
# data/dev/devices.yaml (edit the file to plug devices in or out, they are read anew) and the
# example configs in data/dev/configs/ (written on every start, edit or add your own):
#   talk-de-en.yaml        90-minute talk de→en, Listener delivery, translation outage 60–80 s
#   demo-de-en.yaml        45-second sample de→en, Listener delivery (ends by itself)
#   microphone-de-en.yaml  the simulated device "Demo microphone" (the talk, live)
#   unplug-de-en.yaml      a device that disappears after 20 s (input lost)
#   no-delivery-de-en.yaml no Listener delivery (tile "Off")
#   missing-device.yaml    names a device that is not connected
#   broken.yaml            invalid (listed with field and reason)
#   livekit.yaml           no "session" section: not listed
#   mistral-de-en.yaml     Mistral engines (PROJ-6), German speech → English (ends by itself)
#   mistral-en-de.yaml     Mistral engines, English speech → German
#   mistral-budget-de-en.yaml  Mistral engines with a tiny budget cap (0.002 €): reaches the cap
#   mistral-talk-de-en.yaml    Mistral engines on the 90-minute talk (words from its script)
# Without MISTRAL_API_KEY the Mistral configs use the simulated Mistral service
# (docs/mistral.md), started here on MISTRAL_SIM_PORT (default 8790, control port +1).
# Settings via environment (see .env.example): PORT, LIVEKIT_PORT (default 7880; an already
# running server is used), OPERATOR_PASSWORD, SESSION_SECRET, AT_OPERATOR_REMOTE, HOST.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PORT="${PORT:-8000}"
LIVEKIT_PORT="${LIVEKIT_PORT:-7880}"
DIR="$ROOT/data/dev"
CONFIGS="$DIR/configs"
mkdir -p "$DIR" "$CONFIGS"

LK_PID=""
SIM_PID=""
cleanup() {
  if [ -n "$LK_PID" ]; then kill "$LK_PID" 2>/dev/null || true; fi
  if [ -n "$SIM_PID" ]; then kill "$SIM_PID" 2>/dev/null || true; fi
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

cat >"$DIR/devices.yaml" <<YAML
# Simulated recording devices (AT_SIMULATED_DEVICES), written by scripts/dev.sh.
# Delete an entry to unplug the device; add it again to plug it in.
devices:
  - {name: Demo microphone, file: $TALK/audio.wav}
  - {name: Silent input, signal: silence}
  - {name: Loud input, signal: tone, level_dbfs: 0}
  - {name: Quiet tone, signal: tone, level_dbfs: -30}
YAML

engines() {
  local script="$1" outage="${2:-}"
  cat <<YAML
engines:
  recognition: {engine: fake, script: $script}
  translation: {engine: fake, wordlist: $ROOT/replay/long-talk/wordlist-de-en.yaml$outage}
  synthesis: {engine: fake, chars_per_second: 14}
YAML
}
common="timeouts: {stage_timeout_s: 4.0}
records: {dir: $DIR/sessions}"

cat >"$CONFIGS/talk-de-en.yaml" <<YAML
# 90-minute talk de→en; the translation fails from second 60 to 80 (Passthrough, then back)
session: {source_language: de, target_language: en, seed: 42}
input: {type: file, path: $TALK/audio.wav}
$common
$(engines "$TALK/script.yaml" ", fail_from_s: 60, fail_until_s: 80")
listeners: {enabled: true}
YAML

cat >"$CONFIGS/demo-de-en.yaml" <<YAML
# 45-second sample de→en (ends by itself)
session: {source_language: de, target_language: en, seed: 42}
input: {type: file, path: $ROOT/samples/demo-de/audio.wav}
$common
engines:
  recognition: {engine: fake, script: $ROOT/samples/demo-de/script.yaml}
  translation: {engine: fake, wordlist: $ROOT/samples/wordlist-de-en.yaml}
  synthesis: {engine: fake, chars_per_second: 14}
listeners: {enabled: true}
YAML

cat >"$CONFIGS/microphone-de-en.yaml" <<YAML
# The simulated device "Demo microphone" plays the 90-minute talk live
session: {source_language: de, target_language: en, seed: 42}
input: {type: device, device: Demo microphone}
$common
$(engines "$TALK/script.yaml")
listeners: {enabled: true}
YAML

cat >"$CONFIGS/unplug-de-en.yaml" <<YAML
# The input disappears after 20 s: the Session ends with the device as the cause
session: {source_language: de, target_language: en, seed: 42}
input: {type: simulated_device, path: $TALK/audio.wav, disconnect_after_s: 20}
$common
$(engines "$TALK/script.yaml")
listeners: {enabled: true}
YAML

cat >"$CONFIGS/no-delivery-de-en.yaml" <<YAML
# No delivery to Listeners: the Session runs, Listener pages keep their message
session: {source_language: de, target_language: en, seed: 42}
input: {type: file, path: $TALK/audio.wav}
$common
$(engines "$TALK/script.yaml")
YAML

cat >"$CONFIGS/missing-device.yaml" <<YAML
# Names a device that is not connected
session: {source_language: de, target_language: en, seed: 42}
input: {type: device, device: USB Mixer}
$common
$(engines "$TALK/script.yaml")
listeners: {enabled: true}
YAML

cat >"$CONFIGS/broken.yaml" <<YAML
# Invalid on purpose: the same language twice and no time limit
session: {source_language: de, target_language: de}
input: {type: file, path: $ROOT/samples/demo-de/audio.wav}
$(engines "$ROOT/samples/demo-de/script.yaml")
YAML

cp "$ROOT/config/livekit-venue.yaml" "$CONFIGS/livekit.yaml"

mistral() {
  local src="$1" dst="$2" audio="$3" cap="${4:-10}"
  cat <<YAML
session: {source_language: $src, target_language: $dst, seed: 42}
input: {type: file, path: $audio}
timeouts: {stage_timeout_s: 4.0, channel_timeout_s: 6.0}
budget: {cap_eur: $cap}
records: {dir: $DIR/sessions}
engines:
  vad: {engine: silero}
  recognition: {engine: mistral}
  translation: {engine: mistral}
  synthesis: {engine: mistral}
listeners: {enabled: true}
YAML
}
{ echo "# Mistral engines (PROJ-6): German speech → English"
  mistral de en "$ROOT/samples/mistral-de/speech-de.wav"; } >"$CONFIGS/mistral-de-en.yaml"
{ echo "# Mistral engines (PROJ-6): English speech → German"
  mistral en de "$ROOT/samples/mistral-en/speech-en.wav"; } >"$CONFIGS/mistral-en-de.yaml"
{ echo "# Mistral engines with a tiny budget cap: Passthrough \"Budget cap reached\", then continue"
  mistral de en "$TALK/audio.wav" 0.002; } >"$CONFIGS/mistral-budget-de-en.yaml"
{ echo "# Mistral engines on the 90-minute talk"
  mistral de en "$TALK/audio.wav"; } >"$CONFIGS/mistral-talk-de-en.yaml"

if [ -z "${MISTRAL_API_KEY:-}" ]; then
  SIM_PORT="${MISTRAL_SIM_PORT:-8790}"
  uv run --frozen audio-translator mistral-sim --port "$SIM_PORT" --control-port "$((SIM_PORT + 1))" \
    --track "de=$TALK/audio.wav,$TALK/script.yaml" --wordlist "$ROOT/replay/long-talk/wordlist-de-en.yaml" \
    >"$DIR/mistral-sim.log" 2>&1 &
  SIM_PID=$!
  for _ in $(seq 1 100); do
    curl -fsS -m 1 "http://127.0.0.1:$((SIM_PORT + 1))/_sim/state" >/dev/null 2>&1 && break
    sleep 0.1
  done
  export AT_MISTRAL_ENDPOINT="http://127.0.0.1:$SIM_PORT" MISTRAL_API_KEY=sim-key
  echo "Simulated Mistral service on port $SIM_PORT (faults: port $((SIM_PORT + 1)), docs/mistral.md)."
fi

export LIVEKIT_URL="ws://localhost:$LIVEKIT_PORT" LIVEKIT_API_KEY=devkey LIVEKIT_API_SECRET=secret
export OPERATOR_PASSWORD="${OPERATOR_PASSWORD:-operator-dev-password}"
export SESSION_SECRET="${SESSION_SECRET:-dev-only-cookie-key-not-for-events}"
export AT_ADDRESS="${AT_ADDRESS:-localhost}" HOST="${HOST:-0.0.0.0}" PORT
export AT_CONFIG_DIR="$CONFIGS" AT_SIMULATED_DEVICES="$DIR/devices.yaml"
export AT_WIFI_SSID="${AT_WIFI_SSID:-Demo-Gast}" AT_WIFI_PASSWORD="${AT_WIFI_PASSWORD:-demo-passwort}"
echo "Operator password: $OPERATOR_PASSWORD"

uv run --frozen audio-translator &
APP_PID=$!
# Ctrl+C or a stop signal ends a running Session gracefully (pages show "ended"), then LiveKit
trap 'kill -TERM "$APP_PID" 2>/dev/null || true' INT TERM
while kill -0 "$APP_PID" 2>/dev/null; do
  wait "$APP_PID" || true
done
