# Audio Translator

Live interpretation like a conference interpreter: one Speaker in, translated speech out to Listeners in their chosen Target Language, a few seconds behind.

- Product: [`docs/PRD.md`](docs/PRD.md) · briefing: [`docs/briefing.md`](docs/briefing.md) · terms: [`GLOSSARY.md`](GLOSSARY.md)
- Stack and conventions: [`docs/stack.md`](docs/stack.md) · design: [`docs/design-system.md`](docs/design-system.md)
- Features: [`features/INDEX.md`](features/INDEX.md)

Features are specified locally (`/write-spec`) and built by the Software Factory (`/to-factory`).

## Run locally

Needs uv, Node 22 and Docker (or the LiveKit binary from `scripts/fetch-livekit-server.sh`:
pinned download on Linux, `livekit-server` from the PATH on macOS via `brew install livekit`).

```bash
cp .env.example .env          # then set the values
docker compose up -d livekit  # LiveKit server (dev mode)
uv sync && npm --prefix frontend ci
npm --prefix frontend run build
set -a; . ./.env; set +a       # OPERATOR_PASSWORD, SESSION_SECRET, LiveKit keys
PORT=8000 uv run audio-translator   # web app: Listener page /, QR page /qr, Operator view /operator
```

Everything at once without audio hardware (PROJ-5): LiveKit, the web app with simulated
recording devices and example configs, Operator password `operator-dev-password`:

```bash
npm --prefix frontend run build
scripts/dev.sh                  # Operator view http://localhost:8000/operator
```

Run a Session with fake engines (offline, no GPU), see [`config/README.md`](config/README.md):

```bash
uv run audio-translator session --config config/demo-de-en.yaml          # real time, Ctrl+C stops
uv run audio-translator session --config config/demo-de-en.yaml --fast   # simulated clock
```

Listen on a phone (PROJ-4): LiveKit plus a demo Session with the Listener page on port 8000
(this machine only; for an event see [`docs/venue.md`](docs/venue.md)):

```bash
npm --prefix frontend run build
scripts/dev-listeners.sh        # Listener page http://localhost:8000/, QR page /qr
uv run audio-translator loadtest --url http://localhost:8000/ --listeners 20 --duration 30
```

Replay a test set through the pipeline and get a Lag and quality report, see
[`replay/README.md`](replay/README.md):

```bash
uv run audio-translator replay run replay/fake-short.yaml     # short fake test set (also in the checks)
uv run audio-translator replay run replay/long-talk.yaml      # generated 90-minute talk, both directions
```

Sample input lives in `samples/` (synthetic audio, regenerate with
`uv run python -m audio_translator.samples samples`). Records go to `data/sessions/`.

Checks (the same commands the factory runs, see `.factory/setup.json`):

```bash
uv run ruff check . && uv run ruff format --check . && npm --prefix frontend run lint
uv run mypy && npm --prefix frontend run check
uv run pytest && npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run e2e   # Playwright, starts the app itself
```
