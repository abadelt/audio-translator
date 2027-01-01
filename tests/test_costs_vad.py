"""Silero VAD (AK-8, AK-9), cost meter and budget cap (AK-25 to AK-31, EC-10), replay costs
(AK-32 to AK-34). No key, no internet."""

from __future__ import annotations

import io
import json
from array import array
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from audio_translator.audio import SAMPLE_RATE, AudioFrame, read_wav
from audio_translator.costs import CostMeter, SpendingLedger, month_key
from audio_translator.engines.base import EngineContext
from audio_translator.engines.registry import is_cloud
from audio_translator.engines.silero import make_silero_vad
from audio_translator.logs import SessionLog
from audio_translator.replay import cloud
from audio_translator.replay.harness import EXIT_BUDGET, confirm_costs

REPO = Path(__file__).resolve().parents[1]
SPEECH = REPO / "tests" / "fixtures" / "mistral" / "speech-de.wav"
FRAME = 320


def vad_ctx() -> EngineContext:
    return EngineContext(
        stage="vad", base_dir=REPO, seed=1, source_language="de", target_language="en",
        stage_timeout_s=4.0, now=lambda: 0.0, log=SessionLog(),
    )  # fmt: skip


def noise(seconds: float, peak_dbfs: float, seed: int = 3) -> np.ndarray[Any, Any]:
    rng = np.random.default_rng(seed)
    n = int(seconds * SAMPLE_RATE)
    hum = np.sin(np.arange(n) / SAMPLE_RATE * 2 * np.pi * 50) * 0.5
    sig = rng.normal(0, 1, n) * 0.5 + hum
    # a door, a cough of the room: some louder clicks
    for at in rng.integers(0, n - 200, 6):
        sig[at : at + 200] += rng.normal(0, 3, 200)
    out: np.ndarray[Any, Any] = sig / np.max(np.abs(sig)) * (10 ** (peak_dbfs / 20))
    return out


async def spans(signal: np.ndarray[Any, Any]) -> list[tuple[float, float]]:
    vad = make_silero_vad({}, vad_ctx())
    pcm = np.clip(signal * 32767, -32768, 32767).astype(np.int16)
    out: list[tuple[float, float]] = []
    for i in range(0, len(pcm) - FRAME + 1, FRAME):
        frame = AudioFrame(i / SAMPLE_RATE, array("h", pcm[i : i + FRAME].tobytes()))
        span = await vad.detect(frame)
        if span is not None:
            if out and span.start_s - out[-1][1] < 0.05:
                out[-1] = (out[-1][0], span.end_s)
            else:
                out.append((span.start_s, span.end_s))
    return out


async def test_room_noise_alone_is_not_speech() -> None:
    assert await spans(noise(8.0, -33.0)) == []


async def test_speech_and_pauses_are_found_in_room_noise() -> None:
    speech = np.frombuffer(read_wav(SPEECH).samples.tobytes(), dtype=np.int16) / 32768.0
    speech = speech[: 3 * SAMPLE_RATE]
    lead, gap = 1.5, 1.2
    total = noise(lead + len(speech) / SAMPLE_RATE * 2 + gap + 1.5, -33.0)
    a = int(lead * SAMPLE_RATE)
    b = a + len(speech) + int(gap * SAMPLE_RATE)
    total[a : a + len(speech)] += speech
    total[b : b + len(speech)] += speech
    found = await spans(total)
    assert found, "no speech found"
    first_speech = a / SAMPLE_RATE
    assert found[0][0] >= first_speech - 0.1  # the noise before is not speech
    gap_start = (a + len(speech)) / SAMPLE_RATE
    gap_end = b / SAMPLE_RATE
    # the 1.2 s pause between the two parts is a pause (≥ 400 ms without speech in it)
    covered = [s for s in found if s[0] < gap_end - 0.4 and s[1] > gap_start + 0.4]
    assert covered == [], found
    assert any(s[0] >= gap_end - 0.1 for s in found)  # speech after the pause is found again


def test_silero_is_local_and_not_a_cloud_engine() -> None:
    assert not is_cloud("vad", "silero")
    assert is_cloud("recognition", "mistral")
    assert not is_cloud("translation", "fake")


# --- cost meter (AK-25 to AK-31) ------------------------------------------------------------


def test_warning_cap_and_extension() -> None:
    t = [0.0]
    meter = CostMeter(1.0, now=lambda: t[0])
    reached: list[float] = []
    meter.on_reached = lambda: reached.append(t[0])
    meter.register("translation")
    meter.add("translation", 0.5, input_tokens=100)
    assert meter.state()["level"] == "normal"
    t[0] = 10
    meter.add("translation", 0.31)
    assert meter.state()["level"] == "warning"  # 81 %
    assert meter.allow()
    t[0] = 20
    meter.add("synthesis", 0.2)
    assert meter.state()["level"] == "reached"
    assert not meter.allow()
    assert reached == [20]
    # double click or two Operator views: only once (EC-10)
    assert meter.extend(seen_cap_eur=1.0)
    assert not meter.extend(seen_cap_eur=1.0)
    assert meter.cap_eur == 2.0
    assert meter.allow()
    rec = meter.record()
    assert rec["estimated_total_eur"] == pytest.approx(1.01)
    assert set(rec["stages_eur"]) == {"translation", "synthesis"}
    assert len(rec["cap_extensions"]) == 1
    assert rec["cap_extensions"][0]["at_s"] == 20
    assert rec["cap_extensions"][0]["cap_eur"] == 2.0
    # it can be extended again and again (AK-30)
    meter.add("translation", 1.0)
    assert meter.extend()
    assert meter.cap_eur == 3.0
    assert not meter.extend()  # not reached: nothing to extend


def test_meter_uses_the_monotonic_session_clock() -> None:
    t = [5.0]
    meter = CostMeter(0.1, now=lambda: t[0])
    meter.add("recognition", 0.2)
    assert meter.record()["reached_at_s"] == 5.0


def test_no_paid_engine_means_no_cost_display() -> None:
    assert not CostMeter(10).active


# --- replay: estimate, confirmation, monthly cap (AK-32 to AK-34) ---------------------------


STAGES = {
    "recognition": {"engine": "mistral"},
    "translation": {"engine": "mistral"},
    "synthesis": {"engine": "mistral"},
}
MISTRAL = {"engines": STAGES}


def test_estimate_from_audio_length_and_prices() -> None:
    est = cloud.estimate_eur(MISTRAL, 3600)
    assert est is not None
    assert set(est["stages_eur"]) == {"recognition", "translation", "synthesis"}
    assert est["stages_eur"]["recognition"] == pytest.approx(60 * 0.00757, rel=0.01)
    assert 0.5 < est["total_eur"] < 3.0
    assert cloud.estimate_eur({"engines": {"translation": {"engine": "fake"}}}, 3600) is None
    dear = {
        "engines": {**STAGES, "recognition": {"engine": "mistral", "price_eur_per_minute": 1.0}}
    }
    assert cloud.estimate_eur(dear, 600)["stages_eur"]["recognition"] == pytest.approx(10)  # type: ignore[index]


def prep(total: float, cap: float = 50.0) -> Any:
    return SimpleNamespace(
        cost_estimate={"total_eur": total, "stages_eur": {"recognition": total}},
        audio_total_s=600.0,
        config=SimpleNamespace(monthly_cap_eur=cap),
    )


def test_confirmation_and_monthly_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AT_REPLAY_SPENDING", str(tmp_path / "spending.json"))
    out, err = io.StringIO(), io.StringIO()
    # shows estimate, run time and spending of the month, then asks
    assert (
        confirm_costs(prep(1.0), yes=False, cap=None, out=out, err=err, ask=lambda _q: "j") is None
    )
    text = out.getvalue()
    assert "geschätzte Kosten 1 €" in text
    assert "Laufzeit 10 min" in text
    assert "bisher: 0 € von 50 €" in text
    assert (
        confirm_costs(prep(1.0), yes=False, cap=None, out=out, err=err, ask=lambda _q: "")
        == EXIT_BUDGET
    )
    assert confirm_costs(prep(1.0), yes=True, cap=None, out=out, err=err) is None
    # spending of this month plus the estimate above the cap: not started
    cloud.ledger().add("run-a", 45.0)
    err = io.StringIO()
    assert confirm_costs(prep(6.0), yes=True, cap=None, out=out, err=err) == EXIT_BUDGET
    message = err.getvalue()
    assert "45" in message and "6" in message and "50" in message
    # the cap can be changed
    assert confirm_costs(prep(6.0), yes=True, cap=100.0, out=out, err=err) is None
    assert confirm_costs(prep(6.0, cap=40.0), yes=True, cap=None, out=out, err=err) == EXIT_BUDGET


def test_ledger_counts_all_runs_and_starts_anew_each_month(tmp_path: Path) -> None:
    ledger = SpendingLedger(tmp_path / "s.json")
    ledger.add("run-1", 1.5, month="2026-11")
    ledger.add("run-2", 0.5, month="2026-12")
    ledger.add("run-2", 0.25, month="2026-12")  # an aborted run counts what it used
    assert ledger.spent("2026-12") == pytest.approx(0.75)
    assert ledger.spent("2026-11") == pytest.approx(1.5)
    assert ledger.spent("2027-01") == 0.0
    data = json.loads((tmp_path / "s.json").read_text())
    assert data["months"]["2026-12"]["runs"]["run-2"] == pytest.approx(0.75)
    assert len(month_key()) == 7


def test_stage_time_summary() -> None:
    times = cloud.combine([{"translation": [0.4, 0.5]}, {"translation": [0.6], "synthesis": [0.5]}])
    summary = cloud.summarize_times(times)
    assert summary["translation"]["count"] == 3
    assert summary["translation"]["median_s"] == pytest.approx(0.5)
    assert "p95_s" in summary["translation"]
