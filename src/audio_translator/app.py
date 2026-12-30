"""FastAPI application: Listener page, QR page and (in the web app) the Operator view."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from audio_translator.listeners.web import ListenerInfo, ListenerPages, router

if TYPE_CHECKING:
    from audio_translator.control.api import OperatorAccess
    from audio_translator.control.controller import Controller

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
NO_CACHE = {"Cache-Control": "no-cache"}
OPERATOR_PATHS = ("/operator", "/api/operator", "/assets/operator")


def is_operator_path(path: str) -> bool:
    """The Operator view, its API and its own script and style files (PROJ-5, AK-7)."""
    return any(path == p or path.startswith((p + "/", p + ".", p + "-")) for p in OPERATOR_PATHS)


def create_app(
    listeners: ListenerInfo | ListenerPages | None = None,
    *,
    controller: Controller | None = None,
    access: OperatorAccess | None = None,
) -> FastAPI:
    """``listeners``: the running Session's delivery (``session`` command, PROJ-4) or the web
    app's controller (PROJ-5). The Operator view exists only with ``controller``."""
    app = FastAPI(title="Audio Translator", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def operator_gate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """No Operator view in the ``session`` command (AK-5) or for other devices (AK-7)."""
        if is_operator_path(request.url.path) and (access is None or not access.reachable(request)):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        return await call_next(request)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(router(listeners))

    if controller is not None and access is not None:
        from audio_translator.control.api import operator_router

        app.include_router(operator_router(controller, access))

    if FRONTEND_DIST.is_dir():

        @app.get("/qr", include_in_schema=False)
        async def qr_page() -> Response:
            return FileResponse(FRONTEND_DIST / "qr.html", headers=NO_CACHE)

        if controller is not None:

            @app.get("/operator", include_in_schema=False)
            async def operator_page() -> Response:
                return FileResponse(FRONTEND_DIST / "operator.html", headers=NO_CACHE)

        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app


app = create_app()
