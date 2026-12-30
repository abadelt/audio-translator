"""PROJ-5: Source Language switch and original audio by hand in the Session (simulated clock)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from helpers import base_config, lag_rows, log_entries, make_input, prepare, read_output
from test_passthrough import LONG_TALK
from test_session import setup

from audio_translator.audio import SAMPLE_RATE, read_wav
from audio_translator.clock import VirtualTimeEventLoop
from audio_translator.passthrough import attenuate, gain_from_db
from audio_translator.session import Session, SessionOutcome

Action = tuple[float, Callable[[Session], object]]


def run_with(session: Session, actions: list[Action]) -> SessionOutcome:
    async def main() -> SessionOutcome:
        loop = asyncio.get_running_loop()
        for at, action in actions:
            loop.call_later(at, action, session)
        return await session.run(asyncio.Event())

    with asyncio.Runner(loop_factory=VirtualTimeEventLoop) as runner:
        return runner.run(main())


def info(rec: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((rec / "session.json").read_text("utf-8"))
    return data


def long_config(tmp: Path) -> dict[str, Any]:
    return setup(tmp, LONG_TALK)


def to_en(s: Session) -> object:
    return s.set_source_language("en")


def to_de(s: Session) -> object:
    return s.set_source_language("de")


def play(s: Session) -> object:
    return s.play_original()


def resume(s: Session) -> object:
    return s.resume_translation()


def segment_starts(rec: Path) -> list[float]:
    return [float(r["speaker_start_s"]) for r in lag_rows(rec)]


def test_ak31_ak32_ak34_same_language_plays_the_original(tmp_path: Path) -> None:
    cfg = long_config(tmp_path)
    session = prepare(cfg, tmp_path)
    outcome = run_with(session, [(6.0, to_en), (14.0, to_de)])
    rec = outcome.records_dir
    data = info(rec)
    # AK-34: each switch with time and language; no Passthrough, no failure
    assert [s["language"] for s in data["source_language_switches"]] == ["en", "de"]
    assert [round(s["at_s"]) for s in data["source_language_switches"]] == [6, 14]
    assert data["passthrough_periods"]["en"] == []
    assert outcome.failed == 0 and outcome.passthrough == 0
    original = data["original_audio"]["en"]
    assert len(original) == 1
    start, end = original[0]["start_s"], original[0]["end_s"]
    # AK-31: the Segments from before the click are spoken first, then the original
    assert start >= 6.0
    # AK-32: the original ends within 1 s after switching back
    assert 14.0 <= end < 15.0
    # AK-34: no Segment while the Speaker spoke the Target Language; AK-32: nothing twice
    starts = segment_starts(rec)
    assert starts and not [s for s in starts if 6.0 <= s < 14.0]
    assert [s for s in starts if s >= 14.0], "translation resumes after switching back"
    rows = lag_rows(rec)
    assert all(r["status"] == "ok" for r in rows)
    texts = (rec / "transcript.txt").read_text("utf-8")
    assert len(rows) == len([ln for ln in texts.splitlines() if not ln.startswith("#")])
    # AK-31: normal volume, no notice tone: the output equals the input in that period
    out = read_output(rec / "output-en.wav").samples
    src = read_wav(Path(cfg["input"]["path"])).samples
    a, b = round((start + 0.1) * SAMPLE_RATE), round((end - 0.1) * SAMPLE_RATE)
    assert out[a:b] == src[a:b]
    assert any(out[a:b])
    markers = [ln for ln in (rec / "translation.txt").read_text("utf-8").splitlines() if "[" in ln]
    assert any("Source Language en at 6.0 s" in m for m in markers)
    assert any("Source Language de at 14.0 s" in m for m in markers)


def test_ak35_switch_ends_passthrough_and_starts_fresh(tmp_path: Path) -> None:
    cfg = long_config(tmp_path)
    cfg["engines"]["translation"]["fail_from_s"] = 3
    cfg["engines"]["translation"]["fail_until_s"] = 9
    session = prepare(cfg, tmp_path)
    outcome = run_with(session, [(8.0, to_en), (12.0, to_de)])
    data = info(outcome.records_dir)
    periods = data["passthrough_periods"]["en"]
    assert len(periods) == 1, "back in translation without a new failure"
    assert periods[0]["end_s"] <= 8.5  # the Passthrough ended with the switch
    original = data["original_audio"]["en"][0]
    assert abs(original["start_s"] - periods[0]["end_s"]) < 0.1
    after = [r for r in lag_rows(outcome.records_dir) if float(r["speaker_start_s"]) >= 12.0]
    assert after and all(r["status"] == "ok" for r in after)


def test_ak53_ak54_ak56_play_original_by_hand(tmp_path: Path) -> None:
    cfg = long_config(tmp_path)
    session = prepare(cfg, tmp_path)
    outcome = run_with(session, [(5.0, play)])
    rec = outcome.records_dir
    periods = info(rec)["passthrough_periods"]["en"]
    assert len(periods) == 1
    p = periods[0]
    # AK-53: at once (the speech in progress ends within one 50 ms step), reason Operator
    assert 5.0 <= p["start_s"] < 5.1
    assert (p["stage"], p["reason"], p["automatic_return"]) == ("operator", "Operator", False)
    # AK-54: no automatic return although the engines work: it ends with the Session
    assert p["end_s"] >= info(rec)["input_end_s"] - 0.1
    later = [r for r in lag_rows(rec) if float(r["speaker_start_s"]) > 5.0]
    assert later and all(r["status"] == "passthrough" for r in later)
    # AK-56: log names the Passthrough with the reason Operator
    started = [e for e in log_entries(rec) if e["msg"] == "passthrough started"]
    assert started and started[0]["stage"] == "operator" and started[0]["reason"] == "Operator"
    # AK-53: after the notice tone only the original (attenuated) plays, no translation
    out = read_output(rec / "output-en.wav").samples
    src = read_wav(Path(cfg["input"]["path"])).samples
    a = round((p["start_s"] + 0.5) * SAMPLE_RATE)
    b = round((p["end_s"] - 0.1) * SAMPLE_RATE)
    assert out[a:b] == attenuate(src[a:b], gain_from_db(-12.0))


def test_ak55_resume_returns_like_proj3(tmp_path: Path) -> None:
    cfg = long_config(tmp_path)
    session = prepare(cfg, tmp_path)
    outcome = run_with(session, [(4.0, play), (12.0, resume)])
    rec = outcome.records_dir
    periods = info(rec)["passthrough_periods"]["en"]
    assert len(periods) == 1
    end = periods[0]["end_s"]
    assert end > 12.0
    rows = lag_rows(rec)
    # only Segments that start after the click count: the first ok one starts after it
    ok_after = [r for r in rows if r["status"] == "ok" and float(r["speaker_start_s"]) > 4.0]
    assert ok_after
    assert all(float(r["speaker_start_s"]) >= 12.0 for r in ok_after)
    counted = [
        r for r in rows if r["status"] == "passthrough" and float(r["speaker_start_s"]) >= 12.0
    ]
    assert len(counted) == session.recover_after - 1  # the last of them is spoken


def test_ec13_play_original_during_failure_passthrough(tmp_path: Path) -> None:
    cfg = long_config(tmp_path)
    cfg["engines"]["translation"]["fail_from_s"] = 3
    cfg["engines"]["translation"]["fail_until_s"] = 6
    session = prepare(cfg, tmp_path)
    outcome = run_with(session, [(7.0, play)])
    rec = outcome.records_dir
    periods = info(rec)["passthrough_periods"]["en"]
    assert len(periods) == 1, "no second period"
    p = periods[0]
    assert p["stage"] == "translation"
    assert {"stage": "operator", "reason": "Operator"} in p["more_reasons"]
    assert p["automatic_return"] is False
    tones = [e for e in log_entries(rec) if e["msg"] == "passthrough started"]
    assert len(tones) == 1, "no second notice tone"


def test_ec14_switch_keeps_the_hand_switched_original(tmp_path: Path) -> None:
    cfg = long_config(tmp_path)
    session = prepare(cfg, tmp_path)
    outcome = run_with(session, [(4.0, play), (8.0, to_en), (12.0, to_de)])
    data = info(outcome.records_dir)
    periods = data["passthrough_periods"]["en"]
    assert len(periods) == 2
    assert periods[0]["end_s"] <= 8.5
    assert periods[1]["stage"] == "operator" and 12.0 <= periods[1]["start_s"] < 13.0
    assert periods[1]["automatic_return"] is False
    assert len(data["original_audio"]["en"]) == 1


def test_ec15_resume_lifts_only_the_operator_reason(tmp_path: Path) -> None:
    cfg = long_config(tmp_path)
    cfg["passthrough"] = {"simulated_triggers": [{"at_s": 3.0, "reason": "budget cap"}]}
    session = prepare(cfg, tmp_path)
    outcome = run_with(session, [(5.0, play), (8.0, resume)])
    periods = info(outcome.records_dir)["passthrough_periods"]["en"]
    assert len(periods) == 1
    assert periods[0]["reason"] == "budget cap"
    assert periods[0]["automatic_return"] is False
    assert {"stage": "operator", "reason": "Operator"} in periods[0]["more_reasons"]
    assert periods[0]["end_s"] >= info(outcome.records_dir)["input_end_s"] - 0.1


def test_ec16_no_original_by_hand_while_the_original_plays(tmp_path: Path) -> None:
    session = prepare(long_config(tmp_path), tmp_path)
    results: list[object] = []
    run_with(
        session,
        [(3.0, to_en), (5.0, lambda s: results.append(s.play_original())), (7.0, to_de)],
    )
    assert results == [False]


def test_ec2_quick_switching_the_last_click_wins(tmp_path: Path) -> None:
    cfg = long_config(tmp_path)
    session = prepare(cfg, tmp_path)
    actions: list[Action] = [
        (5.0, to_en),
        (5.2, to_de),
        (5.4, to_en),
        (5.6, to_de),
        (5.8, to_en),
        (6.0, to_de),
    ]
    outcome = run_with(session, actions)
    rec = outcome.records_dir
    assert info(rec)["source_language_switches"][-1]["language"] == "de"
    after = [r for r in lag_rows(rec) if float(r["speaker_start_s"]) >= 6.0]
    assert after and all(r["status"] == "ok" for r in after), "not stuck in silence"


def test_ak30_set_language_before_the_run_starts_in_original(tmp_path: Path) -> None:
    session = prepare(long_config(tmp_path), tmp_path)
    assert session.set_source_language("en") is True
    assert session.set_source_language("en") is False
    outcome = run_with(session, [])
    assert outcome.segments == 0
    assert info(outcome.records_dir)["original_audio"]["en"][0]["start_s"] == 0.0


def test_ak37_stage_outcomes_are_reported(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["fail_calls"] = [2]
    session = prepare(cfg, tmp_path)
    seen: list[tuple[str, str | None]] = []
    session.on_stage = lambda stage, reason: seen.append((stage, reason))
    outcome = run_with(session, [])
    stages = {s for s, _ in seen}
    assert {"vad", "recognition", "translation", "synthesis"} <= stages
    assert [r for s, r in seen if s == "translation" and r is not None]
    assert len(session.lags) == outcome.ok
    lag = lag_rows(outcome.records_dir)
    spoken = [float(r["lag_start_s"]) for r in lag if r["status"] == "ok"]
    assert [round(x, 3) for _t, x in session.lags] == spoken


def test_language_switch_flushes_the_started_segment(tmp_path: Path) -> None:
    wav, script, _ = make_input(
        tmp_path / "in", [(0.5, 0.9, "Guten"), (1.0, 1.4, "Morgen"), (6.0, 6.4, "Team.")]
    )
    cfg = base_config(wav, script, tmp_path / "records")
    session = prepare(cfg, tmp_path)
    outcome = run_with(session, [(1.6, to_en)])
    rows = lag_rows(outcome.records_dir)
    assert [r["cut_reason"] for r in rows] == ["language_switch"]
    assert rows[0]["status"] == "ok"
