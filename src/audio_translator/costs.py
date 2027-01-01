"""Estimated costs of cloud engines and the budget cap of a Session (PROJ-6, AK-25 to AK-31).

The app only estimates: what the service reports (tokens), otherwise what was sent (audio
seconds, characters). The bill from the provider is binding.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

USD_TO_EUR = 0.86
"""Fixed exchange rate of the default prices (as of 2026-12-31, an estimate)."""
EU_SURCHARGE = 1.10
"""Processing at the EU address costs 10 % more."""
WARN_SHARE = 0.8
DEFAULT_CAP_EUR = 10.0
OVERSHOOT_EUR = 0.10
"""Requests already running when the cap is reached may exceed it by this much (AK-29)."""


def eur(usd: float) -> float:
    """Default price in € from the list price in $ (fixed rate, EU surcharge)."""
    return round(usd * USD_TO_EUR * EU_SURCHARGE, 6)


PRICE_RECOGNITION_EUR_PER_MIN = eur(0.008)
PRICE_INPUT_EUR_PER_MTOK = eur(0.15)
PRICE_OUTPUT_EUR_PER_MTOK = eur(0.60)
PRICE_SYNTHESIS_EUR_PER_MCHAR = eur(13.0)

BUDGET_STAGE = "budget"
BUDGET_REASON = "Budget cap reached"


class CostMeter:
    """Costs so far per stage, the cap, the warning at 80 % and every extension.

    Session time comes from ``now`` (monotonic, EC-12); wall-clock time is only written for
    people reading the Records. Thread-safe: the Operator view reads it from the web app.
    """

    def __init__(
        self, cap_eur: float = DEFAULT_CAP_EUR, now: Callable[[], float] = time.monotonic
    ) -> None:
        self.step_eur = cap_eur
        self.cap_eur = cap_eur
        self._now = now
        self._lock = threading.Lock()
        self.stages: dict[str, float] = {}
        self.usage: dict[str, dict[str, float]] = {}
        self.requests: dict[str, int] = {}
        self.paid: set[str] = set()
        self.extensions: list[dict[str, Any]] = []
        self.warned_at_s: float | None = None
        self.reached_at_s: float | None = None
        self.on_reached: Callable[[], None] | None = None
        self.on_extended: Callable[[], None] | None = None

    # --- engines ----------------------------------------------------------------------------

    def register(self, stage: str) -> None:
        """A paid engine runs in this Session (the Operator view shows the costs)."""
        with self._lock:
            self.paid.add(stage)
            self.stages.setdefault(stage, 0.0)

    @property
    def active(self) -> bool:
        return bool(self.paid)

    @property
    def total_eur(self) -> float:
        return sum(self.stages.values())

    def allow(self) -> bool:
        """May a paid request be sent? False from the cap on (until extended)."""
        return self.reached_at_s is None

    def add(self, stage: str, cost_eur: float, **usage: float) -> None:
        """Add the cost of one request (or a piece of audio)."""
        fire = False
        with self._lock:
            self.stages[stage] = self.stages.get(stage, 0.0) + max(cost_eur, 0.0)
            bucket = self.usage.setdefault(stage, {})
            for key, value in usage.items():
                bucket[key] = bucket.get(key, 0.0) + value
            if cost_eur > 0 or usage:
                self.requests[stage] = self.requests.get(stage, 0) + 1
            total = self.total_eur
            if self.warned_at_s is None and total >= WARN_SHARE * self.cap_eur:
                self.warned_at_s = self._now()
            if self.reached_at_s is None and total >= self.cap_eur:
                self.reached_at_s = self._now()
                fire = True
        if fire and self.on_reached is not None:
            self.on_reached()

    # --- Operator ---------------------------------------------------------------------------

    def extend(self, seen_cap_eur: float | None = None) -> bool:
        """ "Continue for another €10" (AK-30): the cap rises by the configured step.

        Only while the cap is reached; ``seen_cap_eur`` is the cap the Operator saw, so a
        double click or a second Operator view raises it only once (EC-10).
        """
        with self._lock:
            if self.reached_at_s is None:
                return False
            if seen_cap_eur is not None and abs(seen_cap_eur - self.cap_eur) > 1e-9:
                return False
            old = self.cap_eur
            self.cap_eur = round(old + self.step_eur, 6)
            self.extensions.append(
                {
                    "at_s": round(self._now(), 3),
                    "at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "amount_eur": self.step_eur,
                    "cap_eur": self.cap_eur,
                    "spent_eur": round(self.total_eur, 4),
                }
            )
            total = self.total_eur
            self.reached_at_s = None if total < self.cap_eur else self._now()
            if total < WARN_SHARE * self.cap_eur:
                self.warned_at_s = None
        if self.on_extended is not None:
            self.on_extended()
        return True

    def state(self) -> dict[str, Any]:
        """For the Operator view (AK-25, AK-28)."""
        with self._lock:
            total = self.total_eur
            level = (
                "reached"
                if self.reached_at_s is not None
                else "warning"
                if total >= WARN_SHARE * self.cap_eur
                else "normal"
            )
            return {
                "total_eur": round(total, 4),
                "cap_eur": round(self.cap_eur, 4),
                "step_eur": round(self.step_eur, 4),
                "share": round(total / self.cap_eur, 4) if self.cap_eur > 0 else 0.0,
                "level": level,
                "stages": {k: round(v, 4) for k, v in sorted(self.stages.items())},
                "extensions": len(self.extensions),
            }

    def record(self) -> dict[str, Any]:
        """For session.json and the summary (AK-31)."""
        with self._lock:
            return {
                "estimated_total_eur": round(self.total_eur, 4),
                "stages_eur": {k: round(v, 4) for k, v in sorted(self.stages.items())},
                "usage": {
                    k: {u: round(v, 3) for u, v in sorted(b.items())}
                    for k, b in sorted(self.usage.items())
                },
                "requests": dict(sorted(self.requests.items())),
                "cap_eur": round(self.cap_eur, 4),
                "initial_cap_eur": round(self.step_eur, 4),
                "warned_at_s": None if self.warned_at_s is None else round(self.warned_at_s, 3),
                "reached_at_s": None if self.reached_at_s is None else round(self.reached_at_s, 3),
                "cap_extensions": list(self.extensions),
                "note": "estimate; the bill from Mistral is binding",
            }


# --- monthly spending of replay runs (AK-33, AK-34) -------------------------------------------

DEFAULT_MONTHLY_CAP_EUR = 50.0


def month_key(now: datetime | None = None) -> str:
    return (now or datetime.now()).strftime("%Y-%m")


class SpendingLedger:
    """Spending of replay runs per month on this machine (a JSON file next to the runs)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return {"months": {}}
        if not isinstance(data, dict) or not isinstance(data.get("months"), dict):
            return {"months": {}}
        return data

    def spent(self, month: str | None = None) -> float:
        entry = self._read()["months"].get(month or month_key(), {})
        value = entry.get("eur", 0.0) if isinstance(entry, dict) else 0.0
        return float(value) if isinstance(value, int | float) else 0.0

    def add(self, run: str, eur_amount: float, month: str | None = None) -> None:
        """Count the cost of one recording (written at once, so aborted runs count too)."""
        if eur_amount <= 0:
            return
        data = self._read()
        key = month or month_key()
        entry = data["months"].setdefault(key, {"eur": 0.0, "runs": {}})
        entry["eur"] = round(float(entry.get("eur", 0.0)) + eur_amount, 6)
        runs = entry.setdefault("runs", {})
        runs[run] = round(float(runs.get(run, 0.0)) + eur_amount, 6)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", "utf-8")
        os.replace(tmp, self.path)
        with contextlib.suppress(OSError):
            os.chmod(self.path, 0o644)
