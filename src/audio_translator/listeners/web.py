"""HTTP API of the Listener page and the QR page (served while the Session runs)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass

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


class Channel(BaseModel):
    id: str
    name: str
    code: str


class SessionInfo(BaseModel):
    state: str
    channels: list[Channel]
    livekit_url: str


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


def router(info: ListenerInfo | None) -> APIRouter:
    api = APIRouter(prefix="/api")

    def need() -> ListenerInfo:
        if info is None:
            raise HTTPException(404, "no Session is running", headers=NO_STORE)
        return info

    @api.get("/session")
    async def session(response: Response) -> SessionInfo:
        current = need()
        response.headers.update(NO_STORE)
        return SessionInfo(
            state="running",
            channels=[channel_info(c) for c in current.channels],
            livekit_url=current.livekit_url,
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
        current = need()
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
        current = need()
        body = qr.svg(current.listener_url, f"QR code: {current.listener_url}")
        return Response(body, media_type="image/svg+xml", headers=NO_STORE)

    @api.get("/qr/wifi.svg")
    async def wifi_qr() -> Response:
        current = need()
        if current.wifi is None:
            raise HTTPException(404, "no Wi-Fi in the Session config", headers=NO_STORE)
        body = qr.svg(qr.wifi_payload(current.wifi), f"Wi-Fi QR code: {current.wifi.ssid}")
        return Response(body, media_type="image/svg+xml", headers=NO_STORE)

    return api
