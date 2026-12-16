"""Simulated slowness, failures and hangs, shared by all fake engines."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field

from audio_translator.errors import EngineError


class FakeBehaviorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delay_ms: float = Field(default=0, ge=0)
    """Extra delay of every call."""
    jitter_ms: float = Field(default=0, ge=0)
    """Random extra delay per call, uniform in [0, jitter_ms], reproducible with the seed."""
    fail_every: int | None = Field(default=None, ge=1)
    """Every n-th call fails (calls are counted from 1)."""
    fail_calls: list[int] = Field(default_factory=list)
    """These call numbers fail."""
    fail_from_s: float | None = Field(default=None, ge=0)
    """Calls from this Session second on fail ..."""
    fail_until_s: float | None = Field(default=None, gt=0)
    """... until (excluding) this Session second."""
    hang: bool = False
    """Every call hangs (never answers)."""
    hang_calls: list[int] = Field(default_factory=list)
    """These call numbers hang."""
    call_delays_ms: dict[int, float] = Field(default_factory=dict)
    """Extra delay for single call numbers, e.g. ``{2: 1500}``."""


class FakeBehavior:
    """Runtime state: call counter and seeded random generator."""

    def __init__(
        self, config: FakeBehaviorConfig, *, seed: int, name: str, now: Callable[[], float]
    ) -> None:
        self.config = config
        self.calls = 0
        self._now = now
        self.rng = random.Random(f"{seed}:{name}")

    def failing_at(self, session_time: float) -> bool:
        cfg = self.config
        if cfg.fail_from_s is None and cfg.fail_until_s is None:
            return False
        start = cfg.fail_from_s if cfg.fail_from_s is not None else 0.0
        end = cfg.fail_until_s if cfg.fail_until_s is not None else float("inf")
        return start <= session_time < end

    def next_call(self) -> tuple[int, float, str | None, bool]:
        """Count a call. Returns (call number, delay in s, failure reason or None, hangs)."""
        self.calls += 1
        n = self.calls
        cfg = self.config
        jitter = self.rng.uniform(0.0, cfg.jitter_ms) if cfg.jitter_ms > 0 else 0.0
        delay_ms = cfg.delay_ms + jitter + cfg.call_delays_ms.get(n, 0.0)
        reason: str | None = None
        if cfg.fail_every is not None and n % cfg.fail_every == 0:
            reason = f"simulated failure (every {cfg.fail_every}. call, call {n})"
        elif n in cfg.fail_calls:
            reason = f"simulated failure (call {n})"
        elif self.failing_at(self._now()):
            reason = f"simulated outage (call {n} at {self._now():.3f} s)"
        hangs = cfg.hang or n in cfg.hang_calls
        return n, delay_ms / 1000.0, reason, hangs

    async def run(self) -> int:
        """Apply delay, hang and failure for one call; returns the call number."""
        n, delay, reason, hangs = self.next_call()
        if hangs:
            await asyncio.Event().wait()  # never answers
        if delay > 0:
            await asyncio.sleep(delay)
        if reason is not None:
            raise EngineError(reason)
        return n
