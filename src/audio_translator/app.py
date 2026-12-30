"""FastAPI application: Operator API, Listener and Operator frontends."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from audio_translator.listeners.web import ListenerInfo, router

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app(listeners: ListenerInfo | None = None) -> FastAPI:
    """``listeners``: the running Session's delivery (PROJ-4); None when no Session runs."""
    app = FastAPI(title="Audio Translator", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(router(listeners))

    if FRONTEND_DIST.is_dir():

        @app.get("/qr", include_in_schema=False)
        async def qr_page() -> Response:
            return FileResponse(FRONTEND_DIST / "qr.html", headers={"Cache-Control": "no-cache"})

        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app


app = create_app()
