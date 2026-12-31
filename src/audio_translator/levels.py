"""Input level for the Operator view (PROJ-5, AK-21, AK-22, EC-11).

The meter keeps the peak of the last moments, whether there was any sound above
``NO_SIGNAL_DBFS`` in the last ``NO_SIGNAL_S`` seconds, and whether the input clipped in the
last ``TOO_LOUD_HOLD_S`` seconds. It only reads samples: nothing is stored or passed on.
"""

from __future__ import annotations

import math
import time
from array import array
from collections import deque
from collections.abc import Callable
from typing import Any

NO_SIGNAL_DBFS = -60.0
NO_SIGNAL_S = 5.0
TOO_LOUD_HOLD_S = 2.0
CLIP_LEVEL = 32000
"""A sample at or above this (about -0.2 dBFS) counts as overdriven."""
WINDOW_S = 0.15
"""The level shown is the peak of this last stretch of time."""
FULL_SCALE = 32768.0
FLOOR_DBFS = -90.0
_NO_SIGNAL_AMPLITUDE = FULL_SCALE * 10 ** (NO_SIGNAL_DBFS / 20)


def peak_dbfs(peak: int) -> float:
    if peak <= 0:
        return FLOOR_DBFS
    return max(FLOOR_DBFS, 20 * math.log10(peak / FULL_SCALE))


def peak_of(samples: array[int]) -> int:
    if not samples:
        return 0
    return max(abs(min(samples)), abs(max(samples)))


class LevelMeter:
    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._recent: deque[tuple[float, int]] = deque()
        self._started = now()
        self._last_signal = self._started
        self._loud_until = 0.0
        self._fed = False

    def feed(self, samples: array[int]) -> None:
        now = self._now()
        peak = peak_of(samples)
        self._fed = True
        self._recent.append((now, peak))
        while self._recent and self._recent[0][0] < now - WINDOW_S:
            self._recent.popleft()
        if peak > _NO_SIGNAL_AMPLITUDE:
            self._last_signal = now
        if peak >= CLIP_LEVEL:
            self._loud_until = now + TOO_LOUD_HOLD_S

    def snapshot(self) -> dict[str, Any]:
        now = self._now()
        fresh = [p for t, p in self._recent if t >= now - WINDOW_S]
        peak = max(fresh) if fresh else 0
        return {
            "dbfs": round(peak_dbfs(peak), 1) if self._fed else None,
            "no_signal": now - self._last_signal >= NO_SIGNAL_S,
            "too_loud": now < self._loud_until,
        }
