# Audio Translator

Live interpretation like a conference interpreter: one Speaker in, translated speech out to Listeners in their chosen Target Language, a few seconds behind.

- Product: [`docs/PRD.md`](docs/PRD.md) · briefing: [`docs/briefing.md`](docs/briefing.md) · terms: [`GLOSSARY.md`](GLOSSARY.md)
- Stack and conventions: [`docs/stack.md`](docs/stack.md) · design: [`docs/design-system.md`](docs/design-system.md)
- Features: [`features/INDEX.md`](features/INDEX.md)

Features are specified locally (`/write-spec`) and built by the Software Factory (`/to-factory`).

## Run locally

Needs uv, Node 22 and Docker.

```bash
cp .env.example .env          # then set the values
docker compose up -d livekit  # LiveKit server (dev mode)
uv sync && npm --prefix frontend ci
npm --prefix frontend run build
PORT=8000 uv run audio-translator   # http://localhost:8000, /health
```

Checks (the same commands the factory runs, see `.factory/setup.json`):

```bash
uv run ruff check . && uv run ruff format --check . && npm --prefix frontend run lint
uv run mypy && npm --prefix frontend run check
uv run pytest && npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run e2e   # Playwright, starts the app itself
```
