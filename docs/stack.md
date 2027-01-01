# Stack

_Decided in `/init` on 2026-12-16. Architecture constraints: [briefing §5](briefing.md), [ADR 0001](adr/0001-cascaded-pipeline-behind-channel-level-engine-contract.md)._

- **Product form:** on-premise web application (one process) with a real-time audio pipeline, plus a self-hosted WebRTC SFU
- **Language / runtime:** Python 3.12 (backend, pipeline, engines); TypeScript (frontend)
- **Framework:** FastAPI on asyncio (Uvicorn). Pydantic v2 for config and data models
- **Audio delivery:** self-hosted LiveKit server (Docker). The backend publishes one audio track per Language Channel through the LiveKit Python SDK (`livekit`); the browser uses `livekit-client`
- **UI:** Vite + Svelte + TypeScript, built as static files and served by FastAPI. Two entry points: Listener page and Operator view
- **Data storage:** no database. Session and engine config as YAML files (validated with Pydantic); transcripts and translations as text files per Session in a data folder
- **Login:** none for Listeners. Operator view: one password from `OPERATOR_PASSWORD`, signed session cookie
- **Tests:**
  - Python: pytest + pytest-asyncio
  - Frontend: Vitest
  - End to end: Playwright (`@playwright/test`, starts the app itself)
- **Lint / types:** ruff (lint + format), mypy (strict); ESLint + `svelte-check`
- **Package managers:** uv (Python, `uv.lock`), npm (frontend, `package-lock.json`)
- **Hosting:** Docker Compose (app + `livekit-server`) on a Linux host or laptop at the venue; the same setup on the dev machine

## Stack-Packs

keine (the factory only offers `nextjs` and `supabase`; the conventions are below)

## Conventions

- **Layout:**
  - `src/audio_translator/`: Python package, `src` layout
  - `tests/`: pytest
  - `frontend/`: Vite app with `src/listener/` and `src/operator/`; `frontend/e2e/` holds the Playwright tests
  - `config/`: example configs
- **Engine contract first:** every stage (VAD, recognition, translation, speech synthesis) and every channel-level engine is a typed interface (`Protocol`). Concrete engines (fake, CPU, cloud, GPU) are chosen by config, never imported directly by pipeline code.
- **Fake engines are first-class:** each stage has a deterministic fake engine that can simulate configurable slowness and failures. Tests run offline by default. Tests that need cloud keys or real models carry the pytest markers `cloud` and `slow` and do not run in the standard `test` check.
- **Asyncio only:** no blocking calls in the event loop. CPU-heavy work goes to a thread or process pool. Every stage and Language Channel runs as its own supervised task, and a failure never takes down other channels.
- **Time in the pipeline:** monotonic clock (`time.monotonic_ns`), injectable for tests (fake clock), so timing and Lag tests are deterministic.
- **Glossary terms** (`GLOSSARY.md`) are used in code, UI and logs, e.g. `Segment`, `LanguageChannel` and `Passthrough`, not `chunk`, `stream` or `bypass`.
- **Playwright is pinned** to the exact version of the factory image (`@playwright/test` 1.65.0, image `mcr.microsoft.com/playwright:v1.65.0-noble`), whose browsers it uses. Upgrade both together, never just one.
- **Docker Compose** holds only the LiveKit server so far: dev mode with its well-known key, image pinned, ports on loopback only (`docker-compose.yml`). Real events use `docker-compose.venue.yml` with own keys and LAN-reachable ports ([`docs/venue.md`](venue.md)). Tests and machines without Docker use the same LiveKit version as a binary (`scripts/fetch-livekit-server.sh`, checksum-pinned, fetched by the factory's install step). The app runs through `uv run audio-translator`; an app container is added once real events need it.
- **Secrets** only from environment variables (`.env` locally, never committed). `.env.example` lists every variable.
- **Logs:** structured (JSON) with Session, Language Channel and Segment IDs. No Listener-related personal data.

## Environment Variables

| Variable | Purpose |
|---|---|
| `OPERATOR_PASSWORD` | Password for the Operator view |
| `SESSION_SECRET` | Key for signing the Operator session cookie |
| `LIVEKIT_URL` | URL of the LiveKit server (e.g. `ws://localhost:7880`) |
| `LIVEKIT_API_KEY` / `LIVEKIT_API_SECRET` | LiveKit API credentials (must match the LiveKit server config) |
| `AT_CONFIG` | Path to the Session/engine config (YAML) |
| `AT_DATA_DIR` | Folder for transcripts and translations |
| `AT_CONFIG_DIR` | Folder of the Session configs the Operator chooses from (PROJ-5, default `config/`) |
| `AT_ADDRESS`, `PORT`, `HOST` | Address of the Listener page / QR code, port and bind address of the web app (PROJ-5) |
| `AT_WIFI_SSID` / `AT_WIFI_PASSWORD` / `AT_WIFI_SECURITY` | Guest Wi-Fi on the QR page (PROJ-5) |
| `AT_OPERATOR_REMOTE` | `1`: Operator view also from other devices (PROJ-5, default off) |
| `AT_SIMULATED_DEVICES` | YAML file with simulated recording devices for tests (PROJ-5) |
| `MISTRAL_API_KEY` | Key for the Mistral engines (PROJ-6); only from the environment, never logged |
| `AT_MISTRAL_ENDPOINT` | Tests/development only: address of the simulated Mistral service on this machine (PROJ-6; other addresses are refused) |
| `AT_REPLAY_SPENDING` | File with the monthly replay spending (PROJ-6, default `~/.audio-translator/replay-spending.json`) |
