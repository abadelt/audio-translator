"""HTTP API of the Listener page and the QR page.

The ``session`` command serves them while its Session runs (PROJ-4); the web app serves them
all the time and tells the pages whether a Session is waiting, running or ended (PROJ-5).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from audio_translator.config import WifiSection
from audio_translator.listeners import qr

LANGUAGE_NAMES = {"de": "Deutsch", "en": "English", "fr": "Français", "nl": "Nederlands"}
"""Name of each language in that language (AK-15)."""

NO_STORE = {"Cache-Control": "no-store"}


@dataclass
class ListenerInfo:
    """What the pages need to know about the running Session."""

    session_id: str
    room: str
    channels: list[str]
    listener_url: str
    qr_url: str
    livekit_url: str
    wifi: WifiSection | None
    make_token: Callable[[str], str]


ListenerState = Literal["waiting", "running", "ended"]


@dataclass
class QrTarget:
    listener_url: str
    wifi: WifiSection | None


class ListenerPages(Protocol):
    """Where the pages get the current Session from (the web app, PROJ-5)."""

    def listener_state(self) -> tuple[ListenerState, ListenerInfo | None]: ...

    def qr_target(self) -> QrTarget | None: ...


class _OneSession:
    """The ``session`` command: one Session, or none at all (404 as in PROJ-4)."""

    def __init__(self, info: ListenerInfo | None) -> None:
        self.info = info

    def listener_state(self) -> tuple[ListenerState, ListenerInfo | None]:
        return ("running" if self.info else "waiting"), self.info

    def qr_target(self) -> QrTarget | None:
        if self.info is None:
            return None
        return QrTarget(self.info.listener_url, self.info.wifi)


class Channel(BaseModel):
    id: str
    name: str
    code: str


class SessionInfo(BaseModel):
    state: str
    channels: list[Channel]
    livekit_url: str
    session_id: str | None = None


class TokenRequest(BaseModel):
    channel: str


class TokenResponse(BaseModel):
    token: str
    livekit_url: str


class Wifi(BaseModel):
    ssid: str
    password: str | None
    security: str


class QrInfo(BaseModel):
    listener_url: str
    wifi: Wifi | None


def channel_info(code: str) -> Channel:
    return Channel(id=code, name=LANGUAGE_NAMES.get(code, code.upper()), code=code.upper())


def router(source: ListenerInfo | ListenerPages | None) -> APIRouter:
    api = APIRouter(prefix="/api")
    always = source is not None and not isinstance(source, ListenerInfo)
    """The web app answers /api/session also without a running Session (PROJ-5, AK-44)."""
    pages: ListenerPages = (
        _OneSession(source) if source is None or isinstance(source, ListenerInfo) else source
    )

    def need() -> ListenerInfo:
        _state, info = pages.listener_state()
        if info is None:
            raise HTTPException(404, "no Session is running", headers=NO_STORE)
        return info

    def need_qr() -> QrTarget:
        target = pages.qr_target()
        if target is None:
            raise HTTPException(404, "no Session is running", headers=NO_STORE)
        return target

    @api.get("/session")
    async def session(response: Response) -> SessionInfo:
        state, current = pages.listener_state()
        if current is None and not always:
            raise HTTPException(404, "no Session is running", headers=NO_STORE)
        response.headers.update(NO_STORE)
        if current is None or state != "running":
            return SessionInfo(state=state, channels=[], livekit_url="")
        return SessionInfo(
            state="running",
            channels=[channel_info(c) for c in current.channels],
            livekit_url=current.livekit_url,
            session_id=current.session_id,
        )

    @api.post("/token")
    async def token(request: TokenRequest, response: Response) -> TokenResponse:
        """A listen-only access key; the identity is random, nothing about the device."""
        current = need()
        if request.channel not in current.channels:
            raise HTTPException(404, "unknown Language Channel", headers=NO_STORE)
        response.headers.update(NO_STORE)
        return TokenResponse(
            token=current.make_token(f"listener-{uuid.uuid4().hex}"),
            livekit_url=current.livekit_url,
        )

    @api.get("/qr")
    async def qr_info(response: Response) -> QrInfo:
        current = need_qr()
        response.headers.update(NO_STORE)
        wifi = current.wifi
        return QrInfo(
            listener_url=current.listener_url,
            wifi=Wifi(ssid=wifi.ssid, password=wifi.password, security=wifi.security)
            if wifi
            else None,
        )

    @api.get("/qr/listener.svg")
    async def listener_qr() -> Response:
        current = need_qr()
        body = qr.svg(current.listener_url, f"QR code: {current.listener_url}")
        return Response(body, media_type="image/svg+xml", headers=NO_STORE)

    @api.get("/qr/wifi.svg")
    async def wifi_qr() -> Response:
        current = need_qr()
        if current.wifi is None:
            raise HTTPException(404, "no Wi-Fi configured", headers=NO_STORE)
        body = qr.svg(qr.wifi_payload(current.wifi), f"Wi-Fi QR code: {current.wifi.ssid}")
        return Response(body, media_type="image/svg+xml", headers=NO_STORE)

    return api
