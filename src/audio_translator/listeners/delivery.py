"""Listener delivery for one Session: LiveKit publisher plus the web server of the pages."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Iterator

import uvicorn

from audio_translator.app import create_app
from audio_translator.listeners import qr
from audio_translator.listeners.preflight import DeliveryError, DeliveryPlan
from audio_translator.listeners.publisher import LiveKitSink, Publisher
from audio_translator.listeners.web import ListenerInfo
from audio_translator.logs import SessionLog


class _Server(uvicorn.Server):
    """Uvicorn inside the Session's event loop: the Session handles Ctrl+C, not uvicorn."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


class Delivery:
    def __init__(self, plan: DeliveryPlan, channels: list[str], log: SessionLog) -> None:
        self.plan = plan
        self.channels = channels
        self.log = log
        self.room = f"session-{uuid.uuid4().hex[:12]}"
        self.publisher = Publisher(
            url=plan.livekit_url,
            api_key=plan.api_key,
            api_secret=plan.api_secret,
            room=self.room,
            channels=channels,
            log=log,
        )
        self._server: _Server | None = None
        self._server_task: asyncio.Task[None] | None = None

    def sink(self, channel: str) -> LiveKitSink:
        return LiveKitSink(self.publisher.feeds[channel])

    def info(self, session_id: str) -> ListenerInfo:
        return ListenerInfo(
            session_id=session_id,
            room=self.room,
            channels=self.channels,
            listener_url=self.plan.listener_url,
            qr_url=self.plan.qr_url,
            livekit_url=self.plan.public_livekit_url,
            wifi=self.plan.wifi,
            make_token=self.publisher.listener_token,
        )

    async def connect(self) -> None:
        """Publish to LiveKit (before the Records exist, so a failure leaves nothing)."""
        try:
            await self.publisher.start()
        except BaseException:
            self.plan.close()
            raise

    async def serve(self, session_id: str) -> None:
        config = uvicorn.Config(
            create_app(self.info(session_id)),
            log_level="warning",
            access_log=False,  # no Listener IP addresses in any log (AK-35)
            lifespan="off",
            server_header=False,
            timeout_graceful_shutdown=1,
        )
        server = _Server(config)
        self._server = server
        self._server_task = asyncio.create_task(
            server.serve(sockets=[self.plan.sock]), name="listener-web"
        )
        while not server.started:
            if self._server_task.done():
                exc = self._server_task.exception()
                raise DeliveryError(f"the Listener page could not start: {exc}")
            await asyncio.sleep(0.01)
        self.log.info("listener page ready", port=self.plan.port)

    def describe(self) -> str:
        """Terminal text: addresses and the QR code of the Listener page (AK-7, AK-9)."""
        lines: list[str] = []
        if self.plan.detected:
            found = ", ".join(f"{c.address} ({c.interface})" for c in self.plan.detected)
            lines.append(f"Network addresses: {found}")
            lines.append(
                f"Using {self.plan.address} (set listeners.address in the config to choose "
                "another)."
                if len(self.plan.detected) > 1
                else f"Using {self.plan.address}."
            )
        lines.append(f"Listener page: {self.plan.listener_url}")
        lines.append(f"QR page:       {self.plan.qr_url}")
        lines.append(qr.terminal(self.plan.listener_url).rstrip("\n"))
        return "\n".join(lines)

    async def finish(self) -> None:
        """Last audio out, pages show "ended", then the web server stops (AK-30)."""
        try:
            await self.publisher.finish()
        finally:
            await self.stop_server()

    async def abort(self) -> None:
        with contextlib.suppress(Exception):
            await self.publisher.close()
        await self.stop_server()

    async def stop_server(self) -> None:
        if self._server is not None and self._server_task is not None:
            self._server.should_exit = True
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server_task, 3)
        self.plan.close()
