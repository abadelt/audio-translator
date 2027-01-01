"""Shared parts of the Mistral engines (PROJ-6): address, key, errors, HTTP session.

Only the EU address is ever used (AK-12). For tests and development the environment may
point to a local simulated service (loopback only, never another Mistral address).
The key comes only from ``MISTRAL_API_KEY`` (AK-11) and is never part of a message.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from audio_translator.errors import ConfigError, EngineError, ServiceProblem
from audio_translator.logs import redact

EU_ENDPOINT = "https://api.eu.mistral.ai"
ENDPOINT_ENV = "AT_MISTRAL_ENDPOINT"
KEY_ENV = "MISTRAL_API_KEY"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
CHECK_TIMEOUT_S = 10.0
CONNECT_TIMEOUT_S = 5.0

SERVICE_NAMES = {
    "recognition": "Mistral recognition (Voxtral Realtime)",
    "translation": "Mistral translation",
    "synthesis": "Mistral speech synthesis (Voxtral TTS)",
}


def endpoint() -> str:
    """The base URL: the EU address, or a local simulated service for tests (AK-12)."""
    value = os.environ.get(ENDPOINT_ENV, "").strip()
    if not value:
        return EU_ENDPOINT
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https", "ws", "wss") or parts.hostname not in LOCAL_HOSTS:
        raise ConfigError(
            "engine",
            f"{ENDPOINT_ENV} may only point to a local simulated service "
            "(http://127.0.0.1:<port>); Mistral is only used at its EU address",
        )
    return value.rstrip("/")


def check_endpoint() -> None:
    """Raise a ConfigError at build time when the endpoint setting is not allowed."""
    endpoint()


def api_key() -> str | None:
    value = os.environ.get(KEY_ENV, "").strip()
    return value or None


def ws_url(path: str) -> str:
    base = endpoint()
    if base.startswith("https://"):
        base = "wss://" + base.removeprefix("https://")
    elif base.startswith("http://"):
        base = "ws://" + base.removeprefix("http://")
    return base + path


class MistralError(EngineError):
    """A failed Mistral request. ``str()`` is the short cause for the tiles (AK-21)."""

    def __init__(
        self,
        cause: str,
        *,
        kind: str,
        retryable: bool = False,
        status: int | None = None,
        detail: str | None = None,
        retry_after_s: float | None = None,
    ) -> None:
        self.cause = cause
        self.kind = kind
        """``setup`` (fix the setup), ``unreachable`` (temporary) or ``segment`` (this one)."""
        self.retryable = retryable
        self.status = status
        if detail:
            detail = redact(detail)
        self.detail = detail
        self.retry_after_s = retry_after_s
        super().__init__(cause if not detail else f"{cause} ({detail})")


def missing_key() -> MistralError:
    return MistralError("MISTRAL_API_KEY not set", kind="setup")


def budget_reached() -> MistralError:
    return MistralError("budget cap reached", kind="segment")


def _body_info(body: Any) -> tuple[str, str, str]:
    """(type, code, message) of a Mistral error body."""
    if isinstance(body, dict):
        typ = str(body.get("type") or "")
        code = str(body.get("code") or "")
        message = body.get("message") or body.get("detail") or ""
        if isinstance(message, dict | list):
            message = json.dumps(message)[:200]
        return typ, code, str(message)[:200]
    if isinstance(body, str):
        return "", "", body.strip()[:200]
    return "", "", ""


def classify(status: int, body: Any, headers: Any = None) -> MistralError:
    """Turn an HTTP error answer into a short, understandable cause (AK-16, AK-21, EC-13)."""
    typ, code, message = _body_info(body)
    retry_after: float | None = None
    if headers is not None:
        with contextlib.suppress(TypeError, ValueError):
            retry_after = float(headers.get("retry-after") or "")
    if status == 401:
        return MistralError("invalid API key", kind="setup", status=status)
    if status == 402 or code == "2300" or "credit" in message.lower():
        return MistralError("no credit", kind="setup", status=status)
    if status == 429:
        return MistralError(
            "rate limit",
            kind="unreachable",
            retryable=True,
            status=status,
            retry_after_s=retry_after,
        )
    if status == 403 and typ == "guardrail_violation":
        return MistralError("blocked by content filter", kind="segment", status=status)
    if typ == "invalid_model" or "invalid model" in message.lower():
        return MistralError("model not available", kind="setup", status=status, detail=message)
    if typ == "invalid_voice" or ("voice" in message.lower() and status == 404):
        return MistralError("voice not available", kind="setup", status=status, detail=message)
    if status == 403:
        return MistralError(
            "access denied", kind="setup", status=status, detail=message or "HTTP 403"
        )
    if status >= 500:
        return MistralError(
            "server error",
            kind="unreachable",
            retryable=True,
            status=status,
            detail=f"HTTP {status}",
        )
    return MistralError(
        "invalid request", kind="segment", status=status, detail=message or f"HTTP {status}"
    )


def connection_error(exc: BaseException) -> MistralError:
    if isinstance(exc, TimeoutError | asyncio.TimeoutError):
        return MistralError("timeout", kind="unreachable", retryable=True)
    return MistralError("no connection", kind="unreachable", retryable=True)


REMEDIES = {
    "MISTRAL_API_KEY not set": (
        "Set MISTRAL_API_KEY in the environment of the app (docs/venue.md) and restart it."
    ),
    "invalid API key": (
        "Check MISTRAL_API_KEY (Mistral console → API keys), set the right key and restart the app."
    ),
    "no credit": "Top up the credit or raise the spending limit in the Mistral console (Billing).",
    "rate limit": "Wait a moment and try again; check the limits of the Mistral workspace.",
    "model not available": "Choose a model that is available at the EU address in the config.",
    "voice not available": "Choose an existing voice (voice_id) in the config.",
    "access denied": (
        "The key may not use this service or model at the EU address: check the workspace "
        "in the Mistral console or choose another model in the config."
    ),
    "no connection": (
        "Check the internet connection of this machine (and the firewall), then try again."
    ),
    "timeout": "Mistral did not answer in time: check the internet connection and try again.",
    "server error": "Mistral has a problem right now: try again in a moment.",
    "invalid request": "Check the options of this engine in the config.",
    "budget cap reached": "Raise the budget cap in the config.",
}


def problem(stage: str, error: MistralError, extra: str = "") -> ServiceProblem:
    """The start-check message: service, cause and remedy (AK-16, AK-17)."""
    remedy = REMEDIES.get(error.cause, "Check the setup of this engine.")
    if extra:
        remedy = f"{extra} {remedy}"
    cause = "no answer in time" if error.cause == "timeout" else str(error)
    kind = "unreachable" if error.kind == "unreachable" else "setup"
    return ServiceProblem(SERVICE_NAMES.get(stage, stage), cause, remedy, kind)


class HttpClient:
    """One aiohttp session per engine, created in the running event loop on first use."""

    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=None, connect=CONNECT_TIMEOUT_S)
            )
        return self._session

    def headers(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}", "Accept-Encoding": "identity"}

    async def aclose(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None


async def read_error(response: aiohttp.ClientResponse) -> MistralError:
    try:
        text = await response.text()
    except Exception:
        text = ""
    body: Any = text
    with contextlib.suppress(ValueError):
        body = json.loads(text)
    return classify(response.status, body, response.headers)


async def with_retry[T](
    call: Callable[[], Awaitable[T]], *, deadline: float, now: Callable[[], float] = time.monotonic
) -> T:
    """One retry after a short failure or a rate limit, if the stage time limit allows (EC-6)."""
    try:
        return await call()
    except MistralError as exc:
        if not exc.retryable:
            raise
        wait = min(exc.retry_after_s or 0.3, 1.0)
        if now() + wait + 0.5 > deadline:
            raise
        await asyncio.sleep(wait)
    return await call()
