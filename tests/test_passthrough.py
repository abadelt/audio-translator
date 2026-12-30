"""PROJ-3: Passthrough on stage failure (fake engines, simulated clock)."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest
from helpers import (
    REPO,
    base_config,
    lag_rows,
    log_entries,
    make_input,
    marker_lines,
    prepare,
    read_output,
    run_config,
    run_session,
    segment_texts,
    text_lines,
)
from test_session import NINE, TALK, setup, tts_seconds

from audio_translator.audio import SAMPLE_RATE, AudioClip, read_wav, write_wav
from audio_translator.cli import main
from audio_translator.config import load_config
from audio_translator.errors import ConfigError
from audio_translator.passthrough import gain_from_db, notice_tone
from audio_translator.session import prepare_session

TONE_S = notice_tone("interrupted").duration_s
LONG_TALK = " ".join([TALK.replace(" | ", " ")] * 2)


def info(rec: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((rec / "session.json").read_text("utf-8"))
    return data


def periods(rec: Path) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = info(rec)["passthrough_periods"]["en"]
    return result


def statuses(rec: Path) -> list[str]:
    return [r["status"] for r in lag_rows(rec)]


def msgs(rec: Path, msg: str) -> list[dict[str, Any]]:
    return [e for e in log_entries(rec) if e["msg"] == msg]


def input_wav(cfg: dict[str, Any]) -> AudioClip:
    return read_wav(Path(cfg["input"]["path"]))


# --- Entry -------------------------------------------------------------------------------


def test_ak1_ak16_ak17_ak18_ak19_failure_starts_passthrough(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["fail_calls"] = [2]
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    rows = lag_rows(rec)
    assert outcome.exit_code == 0 and outcome.status == "completed"
    # AK-1 / AK-16: the failed Segment, then Passthrough, then back to translation
    assert rows[1]["status"] == "failed" and rows[1]["failed_stage"] == "translation"
    assert rows[2]["status"] == "passthrough"
    assert rows[2]["failed_stage"] == "translation"
    assert rows[2]["failed_reason"] == rows[1]["failed_reason"]
    assert rows[2]["output_start_s"] == rows[2]["lag_start_s"] == rows[2]["lag_end_s"] == ""
    assert rows[3]["status"] == "ok"
    assert len(rows) == len(text_lines(rec / "transcript.txt"))
    # AK-1: Passthrough begins when the failed Segment is due: right after Segment 1
    seg1_end = float(rows[0]["output_start_s"]) + tts_seconds(
        segment_texts(rec / "translation.txt")[0]
    )
    (period,) = periods(rec)
    assert period["start_s"] == pytest.approx(
        max(seg1_end, float(rows[1]["speaker_end_s"])), abs=0.03
    )
    # AK-17
    assert period["stage"] == "translation" and "simulated failure" in period["reason"]
    assert period["end_s"] > period["start_s"] and period["segment"] == 2
    summary = info(rec)["passthrough_summary"]["en"]
    assert summary["periods"] == 1
    assert summary["total_s"] == pytest.approx(period["end_s"] - period["start_s"], abs=0.002)
    # AK-18
    (started,) = msgs(rec, "passthrough started")
    assert started["session"] == outcome.session_id and started["channel"] == "en"
    assert started["stage"] == "translation" and started["reason"] == period["reason"]
    (back,) = msgs(rec, "translation back")
    assert back["duration_s"] == pytest.approx(summary["total_s"], abs=0.002)
    # AK-19: marker line before the Segments of the period
    lines = (rec / "translation.txt").read_text("utf-8").splitlines()
    (marker,) = marker_lines(rec / "translation.txt")
    assert marker == (
        f"[Passthrough {period['start_s']:.1f}\N{EN DASH}{period['end_s']:.1f} s: "
        f"translation: {period['reason']}]"
    )
    i = lines.index(marker)
    assert lines[i - 1].startswith("0002") and "(failed" in lines[i - 1]
    assert lines[i + 1].startswith("0003") and lines[i + 1].endswith("(passthrough)")
    assert lines[i + 2].startswith("0004") and "passthrough" not in lines[i + 2]


def test_ak2_segments_before_the_failure_are_played_completely(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["synthesis"]["chars_per_second"] = 4  # long translations: a backlog
    cfg["engines"]["translation"]["fail_calls"] = [3]
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    rows = lag_rows(rec)
    texts = segment_texts(rec / "translation.txt")
    assert [r["status"] for r in rows[:3]] == ["ok", "ok", "failed"]
    seg2_end = float(rows[1]["output_start_s"]) + tts_seconds(texts[1], 4)
    assert periods(rec)[0]["start_s"] == pytest.approx(seg2_end, abs=0.06)
    clip = read_output(rec / "output-en.wav")
    # Segment 2 is complete in the output: its last 50 ms are the synthesized tones
    a = round((seg2_end - 0.05) * SAMPLE_RATE)
    assert any(clip.samples[a : a + 400])


def test_ak3_channel_time_limit_and_late_answer(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["call_delays_ms"] = {2: 3500}  # each stage below 4 s ...
    cfg["engines"]["synthesis"]["call_delays_ms"] = {2: 3000}  # ... together above 6 s
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert rows[1]["status"] == "failed"
    assert rows[1]["failed_stage"] == "channel"
    assert rows[1]["failed_reason"] == "timeout after 6 s"
    assert (
        "(failed: channel: timeout after 6 s)"
        in text_lines(outcome.records_dir / "translation.txt")[1]
    )
    started = msgs(outcome.records_dir, "passthrough started")[0]
    # the failure is known 6 s after the cut (cut = speaker end, no recognition delay)
    assert started["start_s"] == pytest.approx(float(rows[1]["speaker_end_s"]) + 6, abs=0.03)


def test_ak4_hanging_channel_engine_without_stages(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["channel"] = {"engine": "fake", "hang": True}
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    rows = lag_rows(rec)
    assert outcome.status == "completed" and outcome.exit_code == 0
    assert rows[0]["status"] == "failed" and rows[0]["failed_reason"] == "timeout after 6 s"
    assert all(r["status"] == "passthrough" for r in rows[1:])
    (period,) = periods(rec)
    assert period["start_s"] <= float(rows[0]["speaker_end_s"]) + 6 + 0.01
    data = info(rec)
    assert period["end_s"] == data["ended_at_s"] >= data["input_end_s"]


def test_ak4_fake_channel_engine_speaks(tmp_path: Path) -> None:
    cfg = setup(tmp_path, "Guten Morgen, liebe Kollegen.")
    cfg["engines"]["channel"] = {"engine": "fake"}
    outcome = run_config(cfg, tmp_path)
    assert statuses(outcome.records_dir) == ["ok", "ok"]
    assert segment_texts(outcome.records_dir / "translation.txt") == [
        "Guten Morgen,",
        "liebe Kollegen.",
    ]


def test_ak5_ec9_stage_limit_and_shorter_channel_limit(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["synthesis"]["hang_calls"] = [2]
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert rows[1]["failed_stage"] == "synthesis"
    assert rows[1]["failed_reason"] == "timeout after 4 s"  # the stage limit first
    cfg["timeouts"]["channel_timeout_s"] = 2.0
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert rows[1]["failed_stage"] == "channel"
    assert rows[1]["failed_reason"] == "timeout after 2 s"
    hint = [e for e in log_entries(outcome.records_dir) if "applies first" in e["msg"]]
    assert hint and hint[0]["channel_timeout_s"] == 2.0


# --- What Listeners hear -----------------------------------------------------------------


def test_ak6_ak7_ak9_output_is_the_attenuated_original(tmp_path: Path) -> None:
    cfg = setup(tmp_path, LONG_TALK)
    cfg["engines"]["translation"].update({"fail_from_s": 10, "fail_until_s": 20})
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    (period,) = periods(rec)
    source = input_wav(cfg).samples
    out = read_output(rec / "output-en.wav").samples
    gain = gain_from_db(-12)
    a = round(period["start_s"] * SAMPLE_RATE)
    t = a + len(notice_tone("interrupted").samples)
    b = round(period["end_s"] * SAMPLE_RATE)
    assert b - t > 5 * SAMPLE_RATE
    # AK-7: after the notice tone, exactly the input at the same position, attenuated
    expected = [round(s * gain) for s in source[t:b]]
    assert list(out[t:b]) == expected
    assert any(expected) and max(abs(s) for s in expected) < max(abs(s) for s in source[t:b])
    # AK-6 / EC-7: the notice tone first, mixed with the original (no delay, no gap)
    tone = notice_tone("interrupted").samples
    mixed = [
        max(-32768, min(32767, round(s * gain) + x)) for s, x in zip(source[a:t], tone, strict=True)
    ]
    assert list(out[a:t]) == mixed
    # AK-9: only silence where the original is silent
    silent_out = sum(1 for s in out[a:b] if s == 0)
    silent_in = sum(1 for s in source[a:b] if round(s * gain) == 0) + sum(1 for x in tone if x == 0)
    assert silent_out <= silent_in


def test_ak8_notice_tones() -> None:
    def crossings(samples: list[int]) -> int:
        return sum(1 for x, y in itertools.pairwise(samples) if x < 0 <= y)

    for kind, falling in (("interrupted", True), ("back", False)):
        clip = notice_tone(kind)  # type: ignore[arg-type]
        assert 0.2 <= clip.duration_s <= 1.0
        half = len(clip.samples) // 2
        first = crossings(list(clip.samples[:half]))
        second = crossings(list(clip.samples[half:]))
        assert (first > second * 1.2) if falling else (second > first * 1.2)
        # steady notes: much longer than the per-character tones of the fake voice (~70 ms)
    assert notice_tone("interrupted").samples != notice_tone("back").samples


def test_ec6_loud_original_is_never_amplified_or_clipped(tmp_path: Path) -> None:
    wav, script, _ = make_input(tmp_path / "in", TALK)
    loud = read_wav(wav)
    peak = max(abs(s) for s in loud.samples)
    loud.samples = loud.samples.__class__(
        "h", (max(-32767, min(32767, round(s * 32000 / peak))) for s in loud.samples)
    )
    write_wav(wav, loud)
    cfg = base_config(wav, script, tmp_path / "records")
    cfg["engines"]["translation"]["fail_from_s"] = 0
    cfg["passthrough"] = {"attenuation_db": 0}
    outcome = run_config(cfg, tmp_path)
    out = read_output(outcome.records_dir / "output-en.wav").samples
    (period,) = periods(outcome.records_dir)
    t = round(period["start_s"] * SAMPLE_RATE) + len(notice_tone("interrupted").samples)
    assert list(out[t:]) == list(loud.samples[t : len(out)])  # 0 dB: equal, not louder


# --- During Passthrough --------------------------------------------------------------------


def test_ak10_ak11_backlog_is_dropped(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["synthesis"]["chars_per_second"] = 4  # long translations: a backlog
    cfg["engines"]["translation"]["fail_calls"] = [3]
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    rows = lag_rows(rec)
    (period,) = periods(rec)
    cut_before = [
        r for r in rows[3:] if float(r["speaker_end_s"]) < period["start_s"] - 0.5
    ]  # already translated and waiting when Passthrough began
    assert len(cut_before) >= 1
    assert all(r["status"] == "passthrough" for r in cut_before)
    # the backlog does not count: the return comes from Segments cut later
    back = next(r for r in rows[3:] if r["status"] == "ok")
    assert float(back["speaker_end_s"]) > period["start_s"]
    calls = [e for e in log_entries(rec) if e["msg"] == "segment cut"]
    assert len(calls) == len(rows)  # every Segment still went to the engines


def test_ak12_ak14_alternating_failures_stay_in_passthrough(tmp_path: Path) -> None:
    cfg = setup(tmp_path, NINE)
    cfg["segmentation"] = {"min_segment_s": 0.3}
    cfg["engines"]["translation"]["fail_every"] = 2
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    assert statuses(rec) == ["ok", "failed"] + ["passthrough"] * 7
    assert len(periods(rec)) == 1
    assert len(msgs(rec, "passthrough started")) == 1
    warnings = [e for e in log_entries(rec) if e["level"] == "warning"]
    assert [e["msg"] for e in warnings] == ["passthrough started"]


# --- Return ----------------------------------------------------------------------------------


def test_ak13_return_after_two_successes(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["fail_calls"] = [2]
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    rows = lag_rows(rec)
    assert [r["status"] for r in rows[1:4]] == ["failed", "passthrough", "ok"]
    (period,) = periods(rec)
    start = float(rows[3]["output_start_s"])
    back = notice_tone("back")
    assert start == pytest.approx(period["end_s"] + back.duration_s, abs=0.002)
    assert float(rows[3]["lag_start_s"]) == pytest.approx(
        start - float(rows[3]["speaker_start_s"]), abs=0.002
    )
    out = read_output(rec / "output-en.wav").samples
    e = round(period["end_s"] * SAMPLE_RATE)
    assert list(out[e : e + len(back.samples)]) == list(back.samples)  # original has ended


def test_ak13_ak24_configurable_return_count(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["fail_calls"] = [2]
    cfg["passthrough"] = {"recover_after": 3}
    outcome = run_config(cfg, tmp_path)
    assert statuses(outcome.records_dir)[1:5] == ["failed", "passthrough", "passthrough", "ok"]
    cfg["passthrough"] = {"recover_after": 1}
    outcome = run_config(cfg, tmp_path)
    assert statuses(outcome.records_dir)[1:3] == ["failed", "ok"]


def test_ak15_lag_after_return_as_before(tmp_path: Path) -> None:
    cfg = setup(tmp_path, LONG_TALK)
    baseline = lag_rows(run_config(cfg, tmp_path).records_dir)
    cfg["engines"]["translation"].update({"fail_from_s": 10, "fail_until_s": 20})
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert [r["segment"] for r in rows] == [r["segment"] for r in baseline]
    first_bad = next(i for i, r in enumerate(rows) if r["status"] != "ok")
    assert float(rows[first_bad]["speaker_end_s"]) >= 10  # from the first affected Segment
    back = next(i for i, r in enumerate(rows) if i > first_bad and r["status"] == "ok")
    assert all(r["status"] == "ok" for r in rows[back:])
    # no backlog is caught up: the returning Segment only waits for the notice tone, at most
    # the next one is still shifted by it, then the Lag is as without an outage
    tone = notice_tone("back").duration_s
    ret, base = float(rows[back]["lag_end_s"]), float(baseline[back]["lag_end_s"])
    assert ret == pytest.approx(base + tone, abs=0.05)
    later = list(zip(rows[back + 1 :], baseline[back + 1 :], strict=True))
    assert len(later) >= 5
    for r, b in later:
        assert float(r["lag_end_s"]) <= float(b["lag_end_s"]) + tone + 0.05, r
    for r, b in later[2:]:
        assert float(r["lag_end_s"]) == pytest.approx(float(b["lag_end_s"]), abs=0.05), r


def test_ec4_new_failure_right_after_return(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["fail_calls"] = [2, 5]
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    assert statuses(rec)[1:7] == ["failed", "passthrough", "ok", "failed", "passthrough", "ok"]
    first, second = periods(rec)
    assert first["end_s"] < second["start_s"]
    assert len(marker_lines(rec / "translation.txt")) == 2


# --- Trigger from outside, recognition, VAD ----------------------------------------------------


def test_ak20_trigger_from_outside(tmp_path: Path) -> None:
    cfg = setup(tmp_path, LONG_TALK)
    cfg["passthrough"] = {"simulated_triggers": [{"at_s": 10, "reason": "budget cap"}]}
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    rows = lag_rows(rec)
    assert outcome.exit_code == 0
    assert "failed" not in statuses(rec)
    (period,) = periods(rec)
    assert period["stage"] == "external" and period["reason"] == "budget cap"
    assert period["automatic_return"] is False and period["segment"] is None
    assert period["end_s"] == info(rec)["ended_at_s"]
    assert 10 <= period["start_s"] < 14
    after = [r for r in rows if float(r["speaker_start_s"]) >= period["start_s"]]
    assert len(after) > 5 and all(r["status"] == "passthrough" for r in after)
    assert after[0]["failed_reason"] == "budget cap"
    started = msgs(rec, "passthrough started")[0]
    assert started["reason"] == "budget cap" and not msgs(rec, "translation back")


def test_ec5_trigger_during_passthrough(tmp_path: Path) -> None:
    cfg = setup(tmp_path, LONG_TALK)
    cfg["engines"]["translation"].update({"fail_from_s": 10, "fail_until_s": 20})
    cfg["passthrough"] = {"simulated_triggers": [{"at_s": 15, "reason": "budget cap"}]}
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    (period,) = periods(rec)
    assert period["stage"] == "translation" and period["automatic_return"] is False
    assert period["more_reasons"] == [{"stage": "external", "reason": "budget cap"}]
    assert len(msgs(rec, "passthrough started")) == 1 and not msgs(rec, "translation back")
    assert "external: budget cap]" in marker_lines(rec / "translation.txt")[0]
    out = read_output(rec / "output-en.wav").samples
    back = notice_tone("back").samples
    assert back.tobytes() not in out.tobytes()  # no "translation back" notice


def test_ak21_ak22_recognition_outage(tmp_path: Path) -> None:
    cfg = setup(tmp_path, LONG_TALK)
    cfg["engines"]["recognition"].update({"fail_from_s": 10, "fail_until_s": 15})
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    rows = lag_rows(rec)
    (period,) = periods(rec)
    assert period["stage"] == "recognition" and period["segment"] is None
    # once the Segments translated before are played
    before = [r for r in rows if float(r["speaker_end_s"]) <= 10]
    assert all(r["status"] == "ok" for r in before)
    last_before = before[-1]
    text = segment_texts(rec / "translation.txt")[int(last_before["segment"]) - 1]
    assert period["start_s"] >= float(last_before["output_start_s"]) + tts_seconds(text) - 0.01
    during = [r for r in rows if float(r["speaker_end_s"]) >= 10 and r["status"] != "ok"]
    assert during and all(r["status"] == "passthrough" for r in during)
    assert all(r["failed_stage"] == "recognition" for r in during)
    assert msgs(rec, "translation back") and rows[-1]["status"] == "ok"


def test_ak23_vad_failure_does_not_cause_passthrough(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["vad"] = {"engine": "fake", "fail_from_s": 3, "fail_until_s": 8}
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    assert periods(rec) == [] and "passthrough" not in statuses(rec)
    assert msgs(rec, "vad failing")


# --- Config, end of the Session, reproducibility ---------------------------------------------


def test_ak24_defaults(tmp_path: Path) -> None:
    cfg = setup(tmp_path, "Guten Morgen.")
    session = prepare(cfg, tmp_path)
    assert session.channel_timeout_s == 6.0
    assert session.gain == pytest.approx(10 ** (-12 / 20))
    assert session.recover_after == 2
    session.records.close()


@pytest.mark.parametrize(
    ("section", "key", "value", "field"),
    [
        ("timeouts", "channel_timeout_s", 0, "timeouts.channel_timeout_s"),
        ("passthrough", "attenuation_db", 3, "passthrough.attenuation_db"),
        ("passthrough", "recover_after", 0, "passthrough.recover_after"),
    ],
)
def test_ak24_invalid_values(
    tmp_path: Path, section: str, key: str, value: float, field: str
) -> None:
    cfg = setup(tmp_path, "Guten Morgen.")
    cfg.setdefault(section, {})[key] = value
    with pytest.raises(ConfigError) as err:
        prepare(cfg, tmp_path)
    assert field in [f for f, _ in err.value.issues]
    assert not (tmp_path / "records").exists()


def test_ak24_invalid_value_exit_code_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from helpers import write_config

    cfg = setup(tmp_path, "Guten Morgen.")
    cfg["passthrough"] = {"attenuation_db": 6}
    path = write_config(tmp_path, cfg)
    assert main(["session", "--config", str(path), "--fast"]) == 2
    assert "passthrough.attenuation_db" in capsys.readouterr().err


def test_ak25_ec2_failure_in_the_last_segment(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    full = lag_rows(run_config(cfg, tmp_path).records_dir)
    cfg["engines"]["translation"]["fail_calls"] = [len(full)]
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    assert outcome.status == "completed" and outcome.exit_code == 0
    assert statuses(rec)[-1] == "failed"
    (period,) = periods(rec)
    data = info(rec)
    assert period["end_s"] == data["ended_at_s"]
    assert msgs(rec, "passthrough ended with the session")
    clip = read_output(rec / "output-en.wav")
    assert clip.duration_s == pytest.approx(data["ended_at_s"], abs=0.002)


def test_ak26_stop_during_passthrough(tmp_path: Path) -> None:
    cfg = setup(tmp_path, LONG_TALK)
    cfg["engines"]["translation"].update({"fail_from_s": 10, "fail_until_s": 20})
    outcome = run_config(cfg, tmp_path, stop_at=17.0)
    rec = outcome.records_dir
    assert outcome.status == "stopped" and outcome.exit_code == 0
    (period,) = periods(rec)
    assert period["end_s"] == pytest.approx(17.0, abs=0.001)
    assert info(rec)["passthrough_summary"]["en"]["total_s"] > 0
    assert marker_lines(rec / "translation.txt")


def test_ak27_reproducible(tmp_path: Path) -> None:
    cfg = setup(tmp_path, LONG_TALK)
    cfg["engines"]["translation"].update({"fail_from_s": 10, "fail_until_s": 20, "jitter_ms": 300})
    cfg["passthrough"] = {"simulated_triggers": [{"at_s": 40, "reason": "budget cap"}]}
    a = run_config(cfg, tmp_path).records_dir
    b = run_config(cfg, tmp_path).records_dir
    assert periods(a) == periods(b) and len(periods(a)) == 2
    assert lag_rows(a) == lag_rows(b)
    assert (a / "output-en.wav").read_bytes() == (b / "output-en.wav").read_bytes()


def test_ak28_example_config_with_outage(tmp_path: Path) -> None:
    loaded = load_config(REPO / "config" / "demo-de-en-outage.yaml")
    assert loaded.config.engines.translation.options["fail_from_s"] == 8
    session = prepare_session(loaded, records_dir=tmp_path / "records", simulated_clock=True)
    outcome = run_session(session)
    rec = outcome.records_dir
    assert outcome.exit_code == 0
    (period,) = periods(rec)
    assert period["start_s"] >= 8 and period["end_s"] < info(rec)["ended_at_s"]
    assert "passthrough" in statuses(rec) and statuses(rec)[-1] == "ok"
    assert msgs(rec, "translation back")


def test_ec10_silence_only_no_passthrough(tmp_path: Path) -> None:
    wav, script, _ = make_input(tmp_path / "in", [], duration_s=3.0)
    cfg = base_config(wav, script, tmp_path / "records")
    cfg["engines"]["translation"]["fail_from_s"] = 0
    outcome = run_config(cfg, tmp_path)
    assert periods(outcome.records_dir) == []
    assert not any(read_output(outcome.records_dir / "output-en.wav").samples)


def test_ak29_real_time_passthrough_matches_simulated_clock(tmp_path: Path) -> None:
    """Live Passthrough with the real clock (the speaker itself is checked by hand, AK-29)."""
    cfg = setup(tmp_path, "Guten Morgen, liebe Kollegen. Heute sprechen wir.")
    cfg["engines"]["translation"]["fail_calls"] = [1]
    cfg["output"] = {"speaker": "simulated"}
    sim = run_config(cfg, tmp_path)
    real = run_config(cfg, tmp_path, simulated=False)
    assert statuses(sim.records_dir) == statuses(real.records_dir)
    assert real.exit_code == 0
    (p_sim,), (p_real,) = periods(sim.records_dir), periods(real.records_dir)
    assert p_real["start_s"] == pytest.approx(p_sim["start_s"], abs=0.05)
    speaker = read_output(real.records_dir / "speaker-simulated.wav")
    assert any(speaker.samples)
