"""Lag statistics from the Lag records (``lag.csv``) of Sessions."""

from __future__ import annotations

import csv
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CUT_REASONS = ("punctuation", "pause", "max_length", "end_of_input")
LENGTH_BANDS: tuple[tuple[str, float, float], ...] = (
    ("<1.5", 0.0, 1.5),
    ("1.5-3", 1.5, 3.0),
    ("3-5", 3.0, 5.0),
    (">=5", 5.0, math.inf),
)
"""Segment length bands (end minus start at the Speaker), lower bound inclusive."""


@dataclass(frozen=True)
class SegmentRow:
    """One row of a Lag record."""

    segment: int
    start_s: float
    end_s: float
    cut_reason: str
    status: str
    lag_start_s: float | None
    lag_end_s: float | None
    failed_stage: str = ""
    failed_reason: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def passthrough(self) -> bool:
        """Not spoken because the Language Channel was in Passthrough (PROJ-3)."""
        return self.status == "passthrough"

    @property
    def length_s(self) -> float:
        return self.end_s - self.start_s


def _num(value: str) -> float | None:
    return float(value) if value.strip() else None


def read_lag_record(path: Path) -> list[SegmentRow]:
    rows: list[SegmentRow] = []
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            rows.append(
                SegmentRow(
                    segment=int(row["segment"]),
                    start_s=float(row["speaker_start_s"]),
                    end_s=float(row["speaker_end_s"]),
                    cut_reason=row["cut_reason"],
                    status=row["status"],
                    lag_start_s=_num(row["lag_start_s"]),
                    lag_end_s=_num(row["lag_end_s"]),
                    failed_stage=row.get("failed_stage") or "",
                    failed_reason=row.get("failed_reason") or "",
                )
            )
    return rows


def percentile(values: Sequence[float], p: float) -> float:
    """Percentile with linear interpolation between closest ranks (numpy/Excel default).

    ``percentile([1..20], 50) == 10.5`` and ``percentile([1..20], 95) == 19.05``.
    """
    if not values:
        raise ValueError("percentile of no values")
    data = sorted(values)
    h = (len(data) - 1) * p / 100.0
    lo = math.floor(h)
    hi = min(lo + 1, len(data) - 1)
    return data[lo] + (h - lo) * (data[hi] - data[lo])


def _r(value: float) -> float:
    return round(value, 4)


def lag_summary(values: Sequence[float], *, with_max: bool = True) -> dict[str, float] | None:
    """Median, p95 (and maximum) of Lag values; None when there are none."""
    if not values:
        return None
    out = {"median": _r(percentile(values, 50)), "p95": _r(percentile(values, 95))}
    if with_max:
        out["max"] = _r(max(values))
    return out


def overview(rows: Iterable[SegmentRow]) -> dict[str, Any]:
    """Counts and Lag (start- and end-based) of a group of Segments (AK-8, AK-13).

    ``passthrough`` Segments are counted on their own: neither ``failed`` nor in the Lag.
    """
    rows = list(rows)
    ok = [r for r in rows if r.ok]
    passthrough = sum(r.passthrough for r in rows)
    skipped = sum(r.status == "skipped" for r in rows)  # PROJ-6, EC-4: only filler words
    failed = len(rows) - len(ok) - passthrough - skipped
    out: dict[str, Any] = {
        "segments": len(rows),
        "ok": len(ok),
        "failed": failed,
        "passthrough": passthrough,
        "failed_pct": _r(100.0 * failed / len(rows)) if rows else 0.0,
        "lag_start": lag_summary([r.lag_start_s for r in ok if r.lag_start_s is not None]),
        "lag_end": lag_summary([r.lag_end_s for r in ok if r.lag_end_s is not None]),
    }
    if skipped:
        out["skipped"] = skipped
    return out


def by_cut_reason(rows: Sequence[SegmentRow]) -> dict[str, dict[str, Any]]:
    """Start-based Lag (median, p95) per cut reason (AK-10)."""
    out: dict[str, dict[str, Any]] = {}
    for reason in CUT_REASONS:
        group = [r for r in rows if r.cut_reason == reason]
        out[reason] = {
            "segments": len(group),
            "lag_start": lag_summary(
                [r.lag_start_s for r in group if r.ok and r.lag_start_s is not None],
                with_max=False,
            ),
        }
    return out


def band_of(length_s: float) -> str:
    for name, lo, hi in LENGTH_BANDS:
        if lo - 1e-9 <= length_s < hi - 1e-9:
            return name
    return LENGTH_BANDS[-1][0]


def by_length(rows: Sequence[SegmentRow]) -> dict[str, dict[str, Any]]:
    """Share and start-based Lag (median, p95) per Segment length band (AK-11)."""
    out: dict[str, dict[str, Any]] = {}
    for name, _lo, _hi in LENGTH_BANDS:
        group = [r for r in rows if band_of(r.length_s) == name]
        out[name] = {
            "segments": len(group),
            "share_pct": _r(100.0 * len(group) / len(rows)) if rows else 0.0,
            "lag_start": lag_summary(
                [r.lag_start_s for r in group if r.ok and r.lag_start_s is not None],
                with_max=False,
            ),
        }
    return out


def per_minute(
    rows: Sequence[SegmentRow],
    duration_s: float,
    sections: Sequence[tuple[str, float, float]] = (),
) -> list[dict[str, Any]]:
    """Start-based Lag per minute of speaking time, by the minute a Segment starts (AK-12).

    Minutes without spoken Segments have ``lag_start`` None (shown as empty). ``sections``
    (name, start, end) label each minute for generated talks.
    """
    minutes = max(1, math.ceil(duration_s / 60.0 - 1e-9))
    if rows:
        minutes = max(minutes, int(max(r.start_s for r in rows) // 60) + 1)
    out: list[dict[str, Any]] = []
    for m in range(minutes):
        group = [r for r in rows if m * 60.0 <= r.start_s < (m + 1) * 60.0]
        lags = [r.lag_start_s for r in group if r.ok and r.lag_start_s is not None]
        section = None
        for name, start, end in sections:
            if start <= m * 60.0 + 30.0 < end:
                section = name
                break
        out.append(
            {
                "minute": m + 1,
                "segments": len(group),
                "forced_cuts": sum(1 for r in group if r.cut_reason == "max_length"),
                "lag_start": (
                    {"median": _r(percentile(lags, 50)), "max": _r(max(lags))} if lags else None
                ),
                "section": section,
            }
        )
    return out
