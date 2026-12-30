"""Checks before a Session with Listener delivery starts (AK-3 to AK-8, AK-37, EC-9).

Every check runs before the Records are created: a failure ends the command with a message
and leaves nothing behind.
"""

from __future__ import annotations

import asyncio
import errno
import os
import socket
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from audio_translator.app import FRONTEND_DIST
from audio_translator.config import LoadedConfig, WifiSection
from audio_translator.listeners.network import (
    Candidate,
    candidates,
    choose,
    is_loopback,
    route_address,
)

DEFAULT_LIVEKIT_URL = "ws://localhost:7880"
DEV_KEYS = {("devkey", "secret")}
"""The well-known keys of ``livekit-server --dev`` (public, so only for localhost)."""
LIVEKIT_CHECK_S = 5.0
PORT_PROBE_S = 0.5
"""Wait for a connection when probing whether the Listener page port is taken (AK-6)."""


class DeliveryError(Exception):
    """Listener delivery cannot start; the message says why and what to do."""


@dataclass
class DeliveryPlan:
    address: str
    port: int
    sock: socket.socket
    livekit_url: str
    """URL the Session uses to reach LiveKit (``LIVEKIT_URL``)."""
    public_livekit_url: str
    """URL the phones use to reach LiveKit (host replaced by ``address`` if local)."""
    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)
    wifi: WifiSection | None
    detected: list[Candidate]
    """All candidate addresses when the address was detected (empty if from the config)."""

    @property
    def host(self) -> str:
        return f"[{self.address}]" if ":" in self.address else self.address

    @property
    def listener_url(self) -> str:
        return f"http://{self.host}:{self.port}/"

    @property
    def qr_url(self) -> str:
        return f"http://{self.host}:{self.port}/qr"

    def close(self) -> None:
        self.sock.close()


def resolve_address(configured: str | None) -> tuple[str, list[Candidate]]:
    if configured is not None:
        return configured, []
    found = candidates()
    chosen = choose(found, route_address())
    if chosen is None:
        raise DeliveryError(
            "no network address found on this machine (no network connection?). "
            "Connect the machine to the venue network or set listeners.address in the config."
        )
    return chosen.address, found


def public_url(livekit_url: str, address: str) -> str:
    parts = urlsplit(livekit_url)
    if parts.hostname is None or not is_loopback(parts.hostname):
        return livekit_url  # LiveKit runs elsewhere: the phones use the same address
    host = f"[{address}]" if ":" in address else address
    netloc = f"{host}:{parts.port}" if parts.port else host
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def http_url(livekit_url: str) -> str:
    parts = urlsplit(livekit_url)
    scheme = {"ws": "http", "wss": "https"}.get(parts.scheme, parts.scheme)
    return urlunsplit((scheme, parts.netloc, parts.path, "", ""))


def _port_in_use_error(port: int) -> DeliveryError:
    return DeliveryError(
        f"port {port} for the Listener page is already in use. Stop the program "
        f"that uses it or set another port with listeners.port."
    )


def _someone_listens(host: str, port: int) -> bool:
    """True if a program accepts connections on host:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(PORT_PROBE_S)
        try:
            probe.connect((host, port))
        except OSError:
            return False
        return True


def bind_port(address: str, port: int) -> socket.socket:
    """Take the port now and keep it until the web server uses it (AK-6).

    SO_REUSEADDR lets a new Session start right after the last one ended (TIME_WAIT). On
    macOS/BSD it also lets 0.0.0.0 and 127.0.0.1 share a port with another program, so the
    port is first probed: if anything accepts connections on it, it is in use.
    """
    host = "127.0.0.1" if is_loopback(address) else "0.0.0.0"
    probes = ["127.0.0.1"]
    if not is_loopback(address) and ":" not in address:
        probes.append(address)
    if any(_someone_listens(probe, port) for probe in probes):
        raise _port_in_use_error(port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
        sock.listen(128)
    except OSError as exc:
        sock.close()
        if exc.errno == errno.EADDRINUSE:
            raise _port_in_use_error(port) from None
        raise DeliveryError(f"cannot open port {port} for the Listener page: {exc}") from None
    sock.setblocking(False)
    return sock


async def check_livekit(url: str, key: str, secret: str) -> None:
    """Reach the LiveKit server and check that it accepts the keys (AK-3, AK-4)."""
    from livekit import api

    hint = (
        "Start it (docker compose up -d livekit, see docs/venue.md) or set LIVEKIT_URL to "
        "its address."
    )
    timeout = aiohttp.ClientTimeout(total=LIVEKIT_CHECK_S)
    try:
        async with api.LiveKitAPI(http_url(url), key, secret, timeout=timeout) as lk:
            await asyncio.wait_for(
                lk.room.list_rooms(api.ListRoomsRequest()), LIVEKIT_CHECK_S + 0.5
            )
    except (api.TwirpError, aiohttp.ClientResponseError) as exc:
        code = getattr(exc, "code", "")
        if exc.status in (401, 403) or code in ("unauthenticated", "permission_denied"):
            raise DeliveryError(
                f"the LiveKit server at {url} rejected the keys: LIVEKIT_API_KEY and "
                "LIVEKIT_API_SECRET do not match the keys of the LiveKit server."
            ) from None
        raise DeliveryError(
            f"the LiveKit server at {url} answered with an error (HTTP {exc.status})."
        ) from None
    except (TimeoutError, aiohttp.ClientError, OSError) as exc:
        reason = "no answer within 5 s" if isinstance(exc, TimeoutError) else str(exc)
        raise DeliveryError(
            f"the LiveKit server at {url} is not reachable ({reason}). {hint}"
        ) from None


def livekit_settings(
    address: str, env: dict[str, str], address_hint: str = "listeners.address: localhost"
) -> tuple[str, str, str]:
    """URL and keys of LiveKit from the environment; the development keys only on localhost."""
    key = env.get("LIVEKIT_API_KEY", "")
    secret = env.get("LIVEKIT_API_SECRET", "")
    missing = [n for n, v in (("LIVEKIT_API_KEY", key), ("LIVEKIT_API_SECRET", secret)) if not v]
    if missing:
        raise DeliveryError(
            f"{' and '.join(missing)} not set. Set the LiveKit keys in the environment "
            "(see .env.example and docs/venue.md)."
        )
    if (key, secret) in DEV_KEYS and not is_loopback(address):
        raise DeliveryError(
            f"the LiveKit development keys cannot be used on the network (address {address}). "
            "Set your own LIVEKIT_API_KEY and LIVEKIT_API_SECRET (see docs/venue.md), "
            f"or use {address_hint} for a test on this machine only."
        )
    return env.get("LIVEKIT_URL") or DEFAULT_LIVEKIT_URL, key, secret


async def preflight(
    loaded: LoadedConfig, *, simulated: bool, env: dict[str, str] | None = None
) -> DeliveryPlan:
    """All checks in order; returns the plan with the port already taken."""
    env = dict(os.environ) if env is None else env
    cfg = loaded.config.listeners
    if simulated:
        raise DeliveryError(
            "Listener delivery needs real time: run without --fast and with "
            "session.clock: realtime."
        )
    if not (FRONTEND_DIST / "index.html").is_file():
        raise DeliveryError(
            "the Listener page is not built. Run: npm --prefix frontend ci && "
            "npm --prefix frontend run build"
        )
    address, detected = resolve_address(cfg.address)
    livekit_url, key, secret = livekit_settings(address, env)
    sock = bind_port(address, cfg.port)
    try:
        await check_livekit(livekit_url, key, secret)
    except BaseException:
        sock.close()
        raise
    return DeliveryPlan(
        address=address,
        port=cfg.port,
        sock=sock,
        livekit_url=livekit_url,
        public_livekit_url=public_url(livekit_url, address),
        api_key=key,
        api_secret=secret,
        wifi=cfg.wifi,
        detected=detected,
    )
