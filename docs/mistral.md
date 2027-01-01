# Mistral engines without a key: the simulated service (PROJ-6)

The Mistral engines (`engine: mistral`, see [`config/README.md`](../config/README.md)) normally
talk to `https://api.eu.mistral.ai` with the key from `MISTRAL_API_KEY`. For tests and
development there is a **simulated Mistral service** on this machine. It answers on the same
paths as Mistral (live recognition over a WebSocket, chat completions, speech synthesis as a
stream) and is built from the recorded real answers in
[`tests/fixtures/mistral/`](../tests/fixtures/mistral/): text pieces and their timing,
translations, PCM speech and the error bodies.

```bash
uv run audio-translator mistral-sim --port 8790 --control-port 8791 &
export AT_MISTRAL_ENDPOINT=http://127.0.0.1:8790 MISTRAL_API_KEY=sim-key
uv run audio-translator session --config config/mistral-de-en.yaml
```

- `AT_MISTRAL_ENDPOINT` only accepts addresses on this machine (`127.0.0.1`, `localhost`,
  `::1`); anything else is refused at the start. Without it the engines always use the EU
  address.
- The simulated service accepts only the key `sim-key` (any other key: "invalid API key").
- It knows the recordings in `samples/mistral-de/`, `samples/mistral-en/` and `samples/demo-*`
  (found by their audio, so reconnects and new Sessions line up) and translates with
  `samples/wordlist-de-en.yaml`. Further recordings: `--track LANG=AUDIO,SCRIPT` (a fake
  recognition script with the words), other word lists: `--wordlist`. Unknown audio gets words
  from `--script LANG=PATH` by elapsed time.
- `scripts/dev.sh` starts the simulated service by itself when `MISTRAL_API_KEY` is not set
  and writes Mistral configs into `data/dev/configs/`.

## Simulating problems

Faults are set at any time over the control port (it keeps answering while the service is
"offline"):

```bash
# every service, or one of realtime | chat | speech
curl -X POST localhost:8791/_sim/faults -d '{"service": "chat", "mode": "error", "count": 2}'
curl -X POST localhost:8791/_sim/faults -d '{"service": "speech", "mode": "slow", "delay_s": 3}'
curl -X POST localhost:8791/_sim/faults -d '{"max_duration_s": 30}'   # live connection ends after 30 s
curl -X POST localhost:8791/_sim/offline -d '{"seconds": 60}'          # no connection for 60 s
curl -X DELETE localhost:8791/_sim/faults                              # everything back to normal
curl localhost:8791/_sim/state
```

| Mode | Effect |
|---|---|
| `ok` | normal answers |
| `slow` | every answer `delay_s` later |
| `error` | server error (HTTP 500) |
| `bad_key` | key refused (HTTP 401, "invalid API key") |
| `no_credit` | no credit (HTTP 402) |
| `rate_limit` | too many requests (HTTP 429) |
| `drop` | the live recognition connection is closed now |
| `hang` | no answer at all |
| `stall` | the speech stream stops after the first piece |
| `filter` | the translation is blocked by the content filter |
| `mute` | live recognition only: the open connection stays open but sends no more text (also every new connection until cleared; a muted connection stays mute) |
| `dead` | internet gone behind the router: open live connections fall silent without being closed (no answer to pings), new requests get no answer; with `delay_s` the network is back after that long |

When a live connection is (re)opened during a pause, the service waits for sound before it
looks for the place in a known recording, so silence never switches it to "unknown recording".

The live recognition notices both faults by itself: a heartbeat (`heartbeat_s`, default 5 s)
finds a dead connection even when nobody speaks, and speech (VAD) without any text for the
stage timeout (`no_text_after_s`, at least `no_text_min_speech_s` = 1.5 s of speech) counts as
"no text from recognition": Passthrough, the connection is rebuilt, and the translation comes
back by itself once text comes again.

`count` limits a fault to that many requests (connections); without it the fault stays until
it is cleared. In tests the service runs in the same process (`MistralSim` in
`src/audio_translator/mistral_sim.py`).

## Tests against the real service

Tests marked `cloud` talk to the real EU address and need `MISTRAL_API_KEY`; they are skipped
in the standard run and cost a few cents:

```bash
MISTRAL_API_KEY=... uv run pytest -m cloud
```
