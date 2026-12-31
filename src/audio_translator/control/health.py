"""Health of a running Session for the Operator view (PROJ-5, AK-36 to AK-42)."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from audio_translator.levels import LevelMeter
from audio_translator.listeners.publisher import Publisher
from audio_translator.logs import SessionLog
from audio_translator.replay.stats import percentile

DEGRADED_WINDOW_S = 60.0
LAG_WINDOW_S = 300.0
LAG_WARN_S = 3.0
LAG_CRITICAL_S = 5.0
STAGES = ("vad", "recognition", "translation", "synthesis")
DELIVERY_POLL_S = 2.0
DELIVERY_TIMEOUT_S = 2.0


class StageHealth:
    """``Failed`` if the last call failed, ``Degraded`` if one failed in the last 60 s (AK-37)."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self.last_ok: bool | None = None
        self.last_reason: str | None = None
        self._failures: deque[float] = deque()
        self.calls = 0

    def record(self, reason: str | None) -> None:
        self.calls += 1
        self.last_ok = reason is None
        if reason is not None:
            self.last_reason = reason
            self._failures.append(self._now())

    def state(self) -> dict[str, Any]:
        now = self._now()
        while self._failures and self._failures[0] < now - DEGRADED_WINDOW_S:
            self._failures.popleft()
        if self.last_ok is False:
            state = "Failed"
        elif self._failures:
            state = "Degraded"
        else:
            state = "OK"
        return {
            "state": state,
            "reason": self.last_reason if state != "OK" else None,
            "calls": self.calls,
        }


def lag_level(lag_s: float | None) -> str | None:
    """``normal`` up to 3 s, ``warning`` above, ``critical`` above 5 s (AK-40)."""
    if lag_s is None:
        return None
    if lag_s > LAG_CRITICAL_S:
        return "critical"
    if lag_s > LAG_WARN_S:
        return "warning"
    return "normal"


def lag_stats(lags: list[tuple[float, float]], now_s: float) -> dict[str, Any]:
    """Last Lag, median and p95 of the last 5 minutes and the history (AK-39, EC-12).

    ``lags``: (output start, Lag start to start) per spoken Segment, as in lag.csv; the same
    percentile as the replay report.
    """
    recent = [(t, lag) for t, lag in lags if t >= now_s - LAG_WINDOW_S]
    values = [round(lag, 3) for _t, lag in recent]
    last = round(lags[-1][1], 3) if lags else None
    return {
        "last_s": last,
        "level": lag_level(last),
        "median_s": round(percentile(values, 50), 3) if values else None,
        "p95_s": round(percentile(values, 95), 3) if values else None,
        "history": [[round(t, 1), v] for (t, _lag), v in zip(recent, values, strict=True)],
        "window_s": LAG_WINDOW_S,
    }


class InputHealth:
    """Level of the running Session's input (AK-36, EC-11)."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.meter = LevelMeter()

    def state(self) -> dict[str, Any]:
        return {"name": self.name, **self.meter.snapshot()}


class DeliveryMonitor:
    """Asks LiveKit every 2 s for the participants: Listener count and OK / Failed (AK-41/42).

    The count is never written anywhere (no Records, no log).
    """

    def __init__(self, publisher: Publisher, log: SessionLog) -> None:
        self._publisher = publisher
        self._log = log
        self.ok: bool | None = None
        self.listeners: int | None = None
        self.checked_at: float | None = None
        self.reason: str | None = None
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="delivery-monitor")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task

    async def _run(self) -> None:
        from livekit import api

        from audio_translator.listeners.preflight import http_url

        pub = self._publisher
        lk = api.LiveKitAPI(http_url(pub.url), pub.api_key, pub.api_secret)
        try:
            while True:
                try:
                    reply = await asyncio.wait_for(
                        lk.room.list_participants(api.ListParticipantsRequest(room=pub.room_name)),
                        DELIVERY_TIMEOUT_S,
                    )
                    others = [p for p in reply.participants if p.identity != pub.identity]
                    self.listeners = len(others)
                    if pub.connected:
                        self.ok, self.reason = True, None
                    else:
                        self.ok, self.reason = False, "the Session is not connected to LiveKit"
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.ok = False
                    self.listeners = None
                    self.reason = (
                        "LiveKit does not answer"
                        if isinstance(exc, TimeoutError)
                        else f"LiveKit not reachable ({type(exc).__name__})"
                    )
                self.checked_at = time.monotonic()
                await asyncio.sleep(DELIVERY_POLL_S)
        finally:
            with contextlib.suppress(Exception):
                await lk.aclose()

    def state(self) -> dict[str, Any]:
        stale = self.checked_at is None or time.monotonic() - self.checked_at > 5.0
        if self.ok is None:
            return {"state": "Starting", "listeners": None, "reason": None}
        return {
            "state": "OK" if self.ok and not stale else "Failed",
            "listeners": self.listeners if self.ok and not stale else None,
            "reason": self.reason if not self.ok else ("no answer" if stale else None),
        }
