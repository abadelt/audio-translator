"""Replay runs with cloud engines (PROJ-6): cost estimate, monthly cap, costs and response
times per recording (AK-32 to AK-34, AK-37)."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from audio_translator.costs import (
    PRICE_INPUT_EUR_PER_MTOK,
    PRICE_OUTPUT_EUR_PER_MTOK,
    PRICE_RECOGNITION_EUR_PER_MIN,
    PRICE_SYNTHESIS_EUR_PER_MCHAR,
    SpendingLedger,
)
from audio_translator.engines.registry import is_cloud
from audio_translator.replay.stats import percentile

SPENDING_ENV = "AT_REPLAY_SPENDING"
SEGMENTS_PER_MIN = 14.0
"""Typical Segments per minute of a talk (from the PROJ-2 runs)."""
INPUT_TOKENS_PER_SEGMENT = 130.0
OUTPUT_TOKENS_PER_SEGMENT = 15.0
SPOKEN_CHARS_PER_MIN = 900.0
STAGES = ("recognition", "translation", "synthesis")


def spending_path() -> Path:
    """One file for all replay runs on this machine (AK-34)."""
    env = os.environ.get(SPENDING_ENV)
    if env:
        return Path(env).expanduser()
    return Path.home() / ".audio-translator" / "replay-spending.json"


def ledger() -> SpendingLedger:
    return SpendingLedger(spending_path())


def _option(engine: dict[str, Any], stage: str, key: str, default: float) -> float:
    choice = (engine.get("engines") or {}).get(stage)
    if isinstance(choice, dict) and isinstance(choice.get(key), int | float):
        return float(choice[key])
    return default


def cloud_stages(engine: dict[str, Any]) -> list[str]:
    engines = engine.get("engines") or {}
    out = []
    for stage in STAGES:
        choice = engines.get(stage)
        name = choice.get("engine") if isinstance(choice, dict) else None
        if isinstance(name, str) and is_cloud(stage, name):
            out.append(stage)
    return out


def estimate_eur(engine: dict[str, Any], audio_s: float) -> dict[str, Any] | None:
    """Estimated costs of a run from the audio length and the prices (AK-32); None without
    cloud engines."""
    stages = cloud_stages(engine)
    if not stages:
        return None
    minutes = audio_s / 60.0
    per: dict[str, float] = {}
    if "recognition" in stages:
        price = _option(
            engine, "recognition", "price_eur_per_minute", PRICE_RECOGNITION_EUR_PER_MIN
        )
        per["recognition"] = minutes * price
    if "translation" in stages:
        tin = _option(
            engine, "translation", "price_eur_per_million_input_tokens", PRICE_INPUT_EUR_PER_MTOK
        )
        tout = _option(
            engine, "translation", "price_eur_per_million_output_tokens", PRICE_OUTPUT_EUR_PER_MTOK
        )
        segments = minutes * SEGMENTS_PER_MIN
        per["translation"] = (
            segments * (INPUT_TOKENS_PER_SEGMENT * tin + OUTPUT_TOKENS_PER_SEGMENT * tout) / 1e6
        )
    if "synthesis" in stages:
        price = _option(
            engine, "synthesis", "price_eur_per_million_chars", PRICE_SYNTHESIS_EUR_PER_MCHAR
        )
        per["synthesis"] = minutes * SPOKEN_CHARS_PER_MIN * price / 1e6
    total = sum(per.values())
    return {"total_eur": round(total, 4), "stages_eur": {k: round(v, 4) for k, v in per.items()}}


def read_costs(records_dir: Path) -> dict[str, Any] | None:
    """Estimated costs of one Session (session.json, PROJ-6)."""
    try:
        info = json.loads((records_dir / "session.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    costs = info.get("costs") if isinstance(info, dict) else None
    return costs if isinstance(costs, dict) else None


def read_stage_times(records_dir: Path) -> dict[str, list[float]]:
    try:
        data = json.loads((records_dir / "stage-times.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: [float(x) for x in v] for k, v in data.items() if isinstance(v, list)}


def summarize_times(times: dict[str, list[float]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for stage in (*STAGES, *sorted(set(times) - set(STAGES))):
        values = times.get(stage) or []
        if values:
            out[stage] = {
                "count": len(values),
                "median_s": round(percentile(values, 50), 3),
                "p95_s": round(percentile(values, 95), 3),
            }
    return out


def combine(blocks: Sequence[dict[str, list[float]]]) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for block in blocks:
        for stage, values in block.items():
            out.setdefault(stage, []).extend(values)
    return out
