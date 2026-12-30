"""``audio-translator`` without a command: the web app, running until Ctrl+C (PROJ-5).

Listener page, QR page and Operator view on one port. The first Ctrl+C ends a running
Session in order (Records complete, Listener pages show "ended", AK-4) and then the web
server; a second Ctrl+C ends at once.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import socket
import sys
from collections.abc import Iterator

import uvicorn

from audio_translator.app import create_app
from audio_translator.cli import DUPLICATE_SIGNAL_S, _parent_is_uv
from audio_translator.control.api import OperatorAccess
from audio_translator.control.controller import Controller
from audio_translator.control.settings import AppSettings, load_settings
from audio_translator.listeners import qr
from audio_translator.listeners.preflight import DeliveryError, bind_port
from audio_translator.logs import SessionLog, configure_logging

EXIT_OK = 0
EXIT_PORT = 4


class _Server(uvicorn.Server):
    """Uvicorn without its own signal handling: the app ends the Session first."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


def describe(settings: AppSettings, controller: Controller, locked: list[str]) -> str:
    """Terminal text at the start: addresses, QR code, warnings (AK-8, AK-12)."""
    lines: list[str] = []
    if controller.detected:
        found = ", ".join(f"{c.address} ({c.interface})" for c in controller.detected)
        lines.append(f"Network addresses: {found}")
        lines.append(
            f"Using {controller.address} (set AT_ADDRESS to choose another)."
            if len(controller.detected) > 1
            else f"Using {controller.address}."
        )
    if controller.listener_url:
        lines.append(f"Listener page: {controller.listener_url}")
        lines.append(f"QR page:       {controller.qr_url}")
    else:
        lines.append(f"Listener page: unknown address: {controller.address_problem}")
    lines.append(f"Operator view: http://localhost:{settings.port}/operator")
    if controller.listener_url:
        lines.append(qr.terminal(controller.listener_url).rstrip("\n"))
    return "\n".join(lines)


def warnings(settings: AppSettings, locked: list[str]) -> list[str]:
    out = list(settings.problems)
    if locked:
        out.append(
            f"The Operator view is locked: {' and '.join(locked)} "
            f"{'is' if len(locked) == 1 else 'are'} not set or still the example value. "
            "Set them (see .env.example) and restart the app."
        )
    if settings.remote_operator:
        out.append(
            "AT_OPERATOR_REMOTE is on: the Operator view can be reached from the network. "
            "Password and login travel unencrypted (no HTTPS): anyone in the same network "
            "could read them. Use a separate network for the Operator (docs/venue.md)."
        )
    return out


def _bind(settings: AppSettings) -> socket.socket:
    return bind_port(settings.bind_host, settings.port)


async def run_app(settings: AppSettings, logger: logging.Logger) -> int:
    controller = Controller(settings, logger)
    access = OperatorAccess(settings)
    try:
        sock = _bind(settings)
    except DeliveryError as exc:
        print(
            f"The app cannot start: {str(exc).replace('listeners.port', 'PORT')}", file=sys.stderr
        )
        return EXIT_PORT
    app = create_app(controller, controller=controller, access=access)
    config = uvicorn.Config(
        app,
        log_level="warning",
        access_log=False,  # no Listener IP addresses, no cookies in any log (AK-14)
        lifespan="off",
        server_header=False,
        timeout_graceful_shutdown=2,
    )
    server = _Server(config)
    log = SessionLog(logger)
    loop = asyncio.get_running_loop()
    forwarded_by_uv = _parent_is_uv()
    first_at: float | None = None
    stopping: asyncio.Task[None] | None = None

    async def shutdown() -> None:
        try:
            await controller.shutdown()
        finally:
            server.should_exit = True

    def on_signal() -> None:
        nonlocal first_at, stopping
        now = loop.time()
        if first_at is None:
            first_at = now
            log.info("app stopping")
            stopping = asyncio.create_task(shutdown(), name="shutdown")
        elif forwarded_by_uv and now - first_at < DUPLICATE_SIGNAL_S:
            return
        else:
            log.warning("app aborted (second stop request)")
            if stopping is not None:
                stopping.cancel()
            loop.create_task(controller.abort()).add_done_callback(
                lambda _t: setattr(server, "should_exit", True)
            )

    signals = (signal.SIGINT, signal.SIGTERM)
    for sig in signals:
        loop.add_signal_handler(sig, on_signal)
    try:
        for line in warnings(settings, access.locked):
            print(f"Warning: {line}", file=sys.stderr, flush=True)
        print(describe(settings, controller, access.locked), flush=True)
        log.info("app ready", port=settings.port, operator_locked=bool(access.locked))
        await server.serve(sockets=[sock])
        if stopping is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await stopping
        await controller.abort()  # nothing left normally; never leave a Session behind
    finally:
        for sig in signals:
            loop.remove_signal_handler(sig)
        sock.close()
    print("Audio Translator stopped.", flush=True)
    return EXIT_OK


def serve() -> int:
    logger = configure_logging("INFO")
    settings = load_settings()
    with asyncio.Runner() as runner:
        return runner.run(run_app(settings, logger))
