"""PROJ-1 Session behaviour with fake engines (mostly simulated clock)."""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from array import array
from pathlib import Path
from typing import Any

import pytest
from helpers import (
    REPO,
    base_config,
    lag_rows,
    log_entries,
    make_input,
    prepare,
    read_output,
    run_config,
    run_session,
    segment_texts,
    text_lines,
)

from audio_translator.audio import SAMPLE_RATE, AudioClip
from audio_translator.clock import VirtualTimeEventLoop
from audio_translator.config import load_config
from audio_translator.engines.base import EngineContext, RecognizedWord, Segment
from audio_translator.engines.registry import REGISTRY, register_engine
from audio_translator.records import SessionRecords
from audio_translator.session import prepare_session

TALK = (
    "Guten Morgen, liebe Kolleginnen und Kollegen. Heute sprechen wir über das neue Projekt. "
    "Zuerst zeige ich den Plan | dann die Ergebnisse. Ein Punkt ist klar: wir brauchen Zeit; "
    "das Team auch. Gibt es Fragen? Vielen Dank für Ihre Aufmerksamkeit."
)
NINE = " ".join(
    f"{w} Team."
    for w in ["Guten", "liebe", "neue", "Ein", "Das", "Ihre", "Vielen", "Sehr", "Zuerst"]
)


def setup(tmp: Path, text: str = TALK, **kw: Any) -> dict[str, Any]:
    wav, script, _ = make_input(tmp / "in", text, **kw)
    return base_config(wav, script, tmp / "records")


def tts_seconds(text: str, cps: float = 14.0) -> float:
    return round(len(text) / cps * SAMPLE_RATE) / SAMPLE_RATE


def assert_ordered_without_overlap(records_dir: Path, cps: float = 14.0) -> None:
    rows = [r for r in lag_rows(records_dir) if r["status"] == "ok"]
    translations = dict(
        (int(line[:4]), text)
        for line, text in zip(
            text_lines(records_dir / "translation.txt"),
            segment_texts(records_dir / "translation.txt"),
            strict=True,
        )
    )
    end = 0.0
    for row in rows:
        start = float(row["output_start_s"])
        assert start >= end - 0.001, f"segment {row['segment']} overlaps"
        end = start + tts_seconds(translations[int(row["segment"])], cps)


# --- AK-1, AK-2, AK-27, AK-28, AK-38 ---------------------------------------------------


@pytest.mark.parametrize("config", ["demo-de-en.yaml", "demo-en-de.yaml"])
def test_ak1_ak2_ak27_ak38_sample_session(tmp_path: Path, config: str) -> None:
    loaded = load_config(REPO / "config" / config)
    session = prepare_session(loaded, records_dir=tmp_path / "records", simulated_clock=True)
    outcome = run_session(session)
    rec = outcome.records_dir
    assert rec.parent == tmp_path / "records"
    assert outcome.status == "completed" and outcome.exit_code == 0
    rows = lag_rows(rec)
    assert len(rows) >= 10 and all(r["status"] == "ok" for r in rows)
    # AK-27 (decision 1A): ≤ 300 ms, Segments cut at a pause ≤ pause + 300 ms
    for row in rows:
        limit = 0.4 + 0.3 if row["cut_reason"] == "pause" else 0.3
        assert float(row["lag_end_s"]) <= limit, row
    reasons = {r["cut_reason"] for r in rows}
    assert {"punctuation", "pause", "max_length"} <= reasons
    # AK-28: all records
    for name in ["transcript.txt", "translation.txt", "lag.csv", "session.json"]:
        assert (rec / name).is_file()
    target = "en" if config == "demo-de-en.yaml" else "de"
    assert (rec / f"output-{target}.wav").is_file()
    first = segment_texts(rec / "translation.txt")[0]
    assert first == ("good morning," if target == "en" else "Guten Morgen,")
    info = json.loads((rec / "session.json").read_text())
    assert info["status"] == "completed"


def test_ak38_sample_files_in_repo() -> None:
    from audio_translator.audio import read_wav

    clip = read_wav(REPO / "samples" / "demo-de" / "audio.wav")
    assert 20 <= clip.duration_s <= 60
    script = (REPO / "samples" / "demo-de" / "script.yaml").read_text("utf-8")
    assert "language: de" in script and "Guten" in script
    assert (REPO / "samples" / "wordlist-de-en.yaml").is_file()
    assert (REPO / "config" / "demo-de-en.yaml").is_file()


def test_ak5_file_is_fed_in_real_time(tmp_path: Path) -> None:
    cfg = setup(tmp_path, "Guten Morgen, liebe Kollegen.")  # ~2.6 s audio
    duration = 2.0 + 0.0
    started = time.monotonic()
    outcome = run_config(cfg, tmp_path, simulated=False)
    elapsed = time.monotonic() - started
    rows = lag_rows(outcome.records_dir)
    assert outcome.exit_code == 0
    assert elapsed >= duration
    info = json.loads((outcome.records_dir / "session.json").read_text())
    assert elapsed >= info["input_end_s"]
    assert [r["status"] for r in rows] == ["ok", "ok"]


# --- Order, backlog, output file -------------------------------------------------------


def test_ak20_order_kept_when_translations_finish_out_of_order(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["call_delays_ms"] = {2: 1500}
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert [int(r["segment"]) for r in rows] == list(range(1, len(rows) + 1))
    assert all(r["status"] == "ok" for r in rows)
    assert float(rows[1]["lag_end_s"]) >= 1.5
    assert_ordered_without_overlap(outcome.records_dir)


def test_ak21_ec11_backlog_is_only_measured(tmp_path: Path) -> None:
    text = " ".join([TALK.replace(" | ", " ")] * 3)  # ~60 s of speech
    cfg = setup(tmp_path, text)
    cfg["engines"]["synthesis"]["chars_per_second"] = 5  # speech much longer than the talk
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    transcript = text_lines(outcome.records_dir / "transcript.txt")
    assert len(rows) == len(transcript) and all(r["status"] == "ok" for r in rows)
    lags = [float(r["lag_end_s"]) for r in rows]
    assert lags[-1] > 30 and lags[-1] == max(lags)
    assert_ordered_without_overlap(outcome.records_dir, cps=5)
    info = json.loads((outcome.records_dir / "session.json").read_text())
    last_end = float(rows[-1]["output_start_s"]) + tts_seconds(
        segment_texts(outcome.records_dir / "translation.txt")[-1], 5
    )
    assert info["ended_at_s"] == pytest.approx(last_end, abs=0.06)


def test_ak22_output_file_on_input_time_axis(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    clip = read_output(rec / "output-en.wav")
    rows = lag_rows(rec)
    texts = segment_texts(rec / "translation.txt")
    info = json.loads((rec / "session.json").read_text())
    assert clip.duration_s >= info["input_end_s"] - 0.001

    def level(a: float, b: float) -> float:
        part = clip.samples[round(a * SAMPLE_RATE) : round(b * SAMPLE_RATE)]
        return math.sqrt(sum(s * s for s in part) / max(len(part), 1))

    prev_end = 0.0
    for row, text in zip(rows, texts, strict=True):
        start = float(row["output_start_s"])
        end = start + tts_seconds(text)
        assert level(prev_end, start) == 0.0, "silence before the Segment"
        assert level(start, start + 0.05) > 1000, "translation starts at output_start"
        assert level(end - 0.05, end) > 1000
        prev_end = end
    assert level(prev_end, clip.duration_s) == 0.0


def test_ak23_simulated_speaker_gets_the_same_audio(tmp_path: Path) -> None:
    cfg = setup(tmp_path, "Guten Morgen, liebe Kollegen.")
    cfg["output"] = {"speaker": "simulated"}
    outcome = run_config(cfg, tmp_path)
    file_audio = read_output(outcome.records_dir / "output-en.wav")
    speaker = read_output(outcome.records_dir / "speaker-simulated.wav")
    assert speaker.samples == file_audio.samples


# --- Lag and records -------------------------------------------------------------------


def test_ak25_ak26_lag_entry(tmp_path: Path) -> None:
    records = SessionRecords("s", tmp_path, "de", "en", {})
    seg = Segment(1, 3.0, 5.0, [RecognizedWord("Hallo.", 3.0, 5.0)], "punctuation", 5.0)
    records.write_spoken(seg, "hello.", 5.2)
    seg2 = Segment(2, 6.0, 7.0, [RecognizedWord("Na.", 6.0, 7.0)], "punctuation", 7.0)
    records.write_failed(seg2, "translation", "timeout after 4 s")
    records.close()
    rows = lag_rows(tmp_path)
    assert rows[0] == {
        "segment": "1",
        "speaker_start_s": "3.000",
        "speaker_end_s": "5.000",
        "cut_reason": "punctuation",
        "output_start_s": "5.200",
        "lag_start_s": "2.200",
        "lag_end_s": "0.200",
        "status": "ok",
        "failed_stage": "",
        "failed_reason": "",
    }
    assert rows[1]["status"] == "failed"
    assert rows[1]["failed_stage"] == "translation"
    assert rows[1]["failed_reason"] == "timeout after 4 s"


def test_ak29_records_are_written_while_the_session_runs(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    session = prepare(cfg, tmp_path)
    rec = session.records.path
    seen: list[tuple[float, int]] = []

    class Probe:
        def write(self, at_s: float, samples: array[int]) -> None:
            rows = lag_rows(rec)
            if rows and abs(float(rows[-1]["output_start_s"]) - at_s) < 1e-6:
                seen.append((at_s, len(rows)))
                assert len(text_lines(rec / "translation.txt")) == len(rows)
                assert len(text_lines(rec / "transcript.txt")) >= len(rows)

        def close(self, end_s: float) -> None:
            pass

    session.sinks.append(Probe())
    outcome = run_session(session)
    assert len(seen) == outcome.ok and outcome.ok > 5


def test_ak30_two_sessions_have_their_own_folders(tmp_path: Path) -> None:
    cfg = setup(tmp_path, "Guten Morgen.")
    first = run_config(cfg, tmp_path)
    second = run_config(cfg, tmp_path)
    assert first.records_dir != second.records_dir
    assert len(lag_rows(first.records_dir)) == len(lag_rows(second.records_dir)) == 1


# --- Failures ----------------------------------------------------------------------------


def test_ak31_ak33_failed_segment_starts_passthrough(tmp_path: Path) -> None:
    """PROJ-1 AK-31/AK-33, replaced by PROJ-3 AK-1/AK-13: a failure starts Passthrough."""
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["fail_calls"] = [2]
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    rows = lag_rows(rec)
    assert rows[1]["status"] == "failed"
    assert rows[1]["failed_stage"] == "translation"
    assert "simulated failure" in rows[1]["failed_reason"]
    assert rows[2]["status"] == "passthrough"
    assert all(r["status"] == "ok" for i, r in enumerate(rows) if i not in (1, 2))
    assert "failed" in segment_texts(rec / "translation.txt")[1]
    entries = [e for e in log_entries(rec) if e["msg"] == "passthrough started"]
    assert len(entries) == 1 and entries[0]["segment"] == 2
    assert entries[0]["session"] == outcome.session_id and entries[0]["channel"] == "en"
    assert outcome.exit_code == 0


def test_ak16_every_third_of_nine_segments_fails(tmp_path: Path) -> None:
    cfg = setup(tmp_path, NINE)
    cfg["segmentation"] = {"min_segment_s": 0.3}
    cfg["engines"]["translation"]["fail_every"] = 3
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert len(rows) == 9
    assert [int(r["segment"]) for r in rows if r["status"] == "failed"] == [3, 6, 9]
    # PROJ-3: after each failure one Segment in Passthrough, then the second success returns
    pt = ["failed", "passthrough", "ok"]
    assert [r["status"] for r in rows] == ["ok", "ok", *pt, *pt, "failed"]


@pytest.mark.parametrize(
    "behaviour",
    [{"hang_calls": [2]}, {"call_delays_ms": {2: 6000}}],
    ids=["hang", "late-answer"],
)
def test_ak32_timeout_fails_segment_and_late_answer_is_never_spoken(
    tmp_path: Path, behaviour: dict[str, Any]
) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["synthesis"].update(behaviour)
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert rows[1]["status"] == "failed"
    assert rows[1]["failed_stage"] == "synthesis"
    assert rows[1]["failed_reason"] == "timeout after 4 s"
    assert rows[2]["status"] == "passthrough"  # PROJ-3
    assert all(r["status"] == "ok" for i, r in enumerate(rows) if i not in (1, 2))
    assert_ordered_without_overlap(outcome.records_dir)


def test_ak34_recognition_outage_from_10_to_15(tmp_path: Path) -> None:
    """PROJ-1 AK-34, replaced by PROJ-3 AK-21/AK-22: Passthrough instead of missing speech."""
    text = " ".join([TALK.replace(" | ", " ")] * 2)
    cfg = setup(tmp_path, text)
    cfg["engines"]["recognition"].update({"fail_from_s": 10, "fail_until_s": 15})
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert outcome.status == "completed"
    spans = [(float(r["speaker_start_s"]), float(r["speaker_end_s"])) for r in rows]
    # words that ended between 10 and 15 s are missing (the recognition lost them)
    assert not any(10.0 < end <= 15.0 for _, end in spans)
    assert any(start >= 15.0 for start, _ in spans)
    msgs = [e["msg"] for e in log_entries(outcome.records_dir)]
    assert "recognition failing" in msgs and "recognition recovered" in msgs
    started = [e for e in log_entries(outcome.records_dir) if e["msg"] == "passthrough started"]
    assert len(started) == 1 and started[0]["stage"] == "recognition"
    assert "translation back" in msgs
    assert rows[-1]["status"] == "ok"


def test_ak35_device_disappears(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["input"] = {
        "type": "simulated_device",
        "path": cfg["input"]["path"],
        "disconnect_after_s": 8,
    }
    outcome = run_config(cfg, tmp_path)
    assert outcome.status == "error" and outcome.exit_code != 0
    assert outcome.error is not None and "disappeared" in outcome.error
    rows = lag_rows(outcome.records_dir)
    assert rows and all(float(r["speaker_end_s"]) <= 8 for r in rows)
    info = json.loads((outcome.records_dir / "session.json").read_text())
    assert info["status"] == "error"


def test_ec7_all_segments_fail(tmp_path: Path) -> None:
    """PROJ-1 EC-7, replaced by PROJ-3 EC-1: the original instead of silence."""
    cfg = setup(tmp_path)
    cfg["engines"]["translation"]["fail_from_s"] = 0
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert rows[0]["status"] == "failed"
    assert rows[1:] and all(r["status"] == "passthrough" for r in rows[1:])
    assert outcome.exit_code == 0
    clip = read_output(outcome.records_dir / "output-en.wav")
    assert clip.duration_s > 10 and any(clip.samples)


# --- Edge cases of the input -------------------------------------------------------------


def test_ec1_silence_only(tmp_path: Path) -> None:
    wav, script, _ = make_input(tmp_path / "in", [], duration_s=3.0)
    cfg = base_config(wav, script, tmp_path / "records")
    outcome = run_config(cfg, tmp_path)
    rec = outcome.records_dir
    assert outcome.exit_code == 0 and outcome.segments == 0
    assert lag_rows(rec) == []
    assert (rec / "lag.csv").read_text().startswith("segment,")
    assert (rec / "transcript.txt").read_text().startswith("# Session")
    assert (rec / "translation.txt").read_text().startswith("# Session")
    assert read_output(rec / "output-en.wav").duration_s == pytest.approx(3.0, abs=0.02)


def test_ec2_audio_ends_in_the_middle_of_a_sentence(tmp_path: Path) -> None:
    words = [(0.5, 1.0, "Guten"), (1.1, 1.6, "Morgen"), (1.7, 2.6, "liebe")]
    wav, script, _ = make_input(tmp_path / "in", words, duration_s=2.2)  # ends inside "liebe"
    outcome = run_config(base_config(wav, script, tmp_path / "records"), tmp_path)
    rows = lag_rows(outcome.records_dir)
    assert segment_texts(outcome.records_dir / "transcript.txt") == ["Guten Morgen liebe"]
    assert rows[0]["cut_reason"] == "end_of_input" and rows[0]["status"] == "ok"
    assert float(rows[0]["speaker_end_s"]) == pytest.approx(2.2)


def test_ec3_script_longer_than_audio(tmp_path: Path) -> None:
    words = [(0.5, 1.0, "Guten"), (1.1, 1.6, "Morgen."), (3.0, 3.5, "liebe"), (3.6, 4.0, "Team.")]
    wav, script, _ = make_input(tmp_path / "in", words, duration_s=2.0)
    outcome = run_config(base_config(wav, script, tmp_path / "records"), tmp_path)
    assert segment_texts(outcome.records_dir / "transcript.txt") == ["Guten Morgen."]
    warnings = [e for e in log_entries(outcome.records_dir) if e["level"] == "warning"]
    assert any(e.get("ignored_words") == 2 for e in warnings)


# --- Stop (Ctrl+C) in simulated time ----------------------------------------------------


def test_ec8_stop_while_speaking_cuts_the_audio(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    full = run_config(cfg, tmp_path)
    full_rows = lag_rows(full.records_dir)
    texts = segment_texts(full.records_dir / "translation.txt")
    # stop in the middle of the 3rd spoken Segment
    start = float(full_rows[2]["output_start_s"])
    stop_at = start + tts_seconds(texts[2]) / 2
    outcome = run_config(cfg, tmp_path, stop_at=stop_at)
    rows = lag_rows(outcome.records_dir)
    assert outcome.status == "stopped" and outcome.exit_code == 0
    # AK-24: spoken Segments are unchanged compared with the full run
    assert rows[:3] == full_rows[:3]
    assert all(r["status"] == "failed" and r["failed_stage"] == "session" for r in rows[3:])
    clip = read_output(outcome.records_dir / "output-en.wav")
    assert clip.duration_s == pytest.approx(stop_at, abs=0.06)
    assert any(clip.samples[round(start * SAMPLE_RATE) :])
    info = json.loads((outcome.records_dir / "session.json").read_text())
    assert info["status"] == "stopped"


# --- Swappable engines -----------------------------------------------------------------


class UpperTranslation:
    async def translate(self, text: str, source_language: str, target_language: str) -> str:
        return text.upper()


def make_upper(options: dict[str, Any], ctx: EngineContext) -> UpperTranslation:
    return UpperTranslation()


def test_ak19_engine_chosen_by_config(tmp_path: Path) -> None:
    register_engine("translation", "upper", make_upper)
    try:
        cfg = setup(tmp_path, "Guten Morgen, liebe Kollegen.")
        cfg["engines"]["translation"] = {"engine": "upper"}
        outcome = run_config(cfg, tmp_path)
        assert segment_texts(outcome.records_dir / "translation.txt") == [
            "GUTEN MORGEN,",
            "LIEBE KOLLEGEN.",
        ]
    finally:
        del REGISTRY["translation"]["upper"]


def test_ak19_engine_by_import_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "my_engines.py").write_text(
        "class Rev:\n"
        "    async def translate(self, text, s, t):\n"
        "        return text[::-1]\n"
        "def make(options, ctx):\n"
        "    return Rev()\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    cfg = setup(tmp_path, "Guten Morgen.")
    cfg["engines"]["translation"] = {"engine": "my_engines:make"}
    cfg["engines"]["vad"] = {"engine": "energy"}
    outcome = run_config(cfg, tmp_path)
    assert segment_texts(outcome.records_dir / "translation.txt") == [".negroM netuG"]
    sys.modules.pop("my_engines", None)


# --- Determinism ------------------------------------------------------------------------


def results(records_dir: Path) -> tuple[list[str], list[str], list[dict[str, str]]]:
    return (
        segment_texts(records_dir / "transcript.txt"),
        segment_texts(records_dir / "translation.txt"),
        lag_rows(records_dir),
    )


def jittery(cfg: dict[str, Any]) -> dict[str, Any]:
    cfg["engines"]["translation"].update({"delay_ms": 100, "jitter_ms": 400})
    cfg["engines"]["synthesis"].update({"jitter_ms": 300})
    return cfg


def test_ak36_same_seed_same_results(tmp_path: Path) -> None:
    cfg = jittery(setup(tmp_path))
    a = run_config(cfg, tmp_path)
    b = run_config(cfg, tmp_path)
    assert results(a.records_dir) == results(b.records_dir)
    cfg["session"]["seed"] = 8
    c = run_config(cfg, tmp_path)
    assert results(c.records_dir)[2] != results(a.records_dir)[2]


def test_ak36_ak37_real_time_matches_simulated_clock(tmp_path: Path) -> None:
    text = "Guten Morgen, liebe Kollegen. Heute sprechen wir | über das neue Projekt."
    cfg = jittery(setup(tmp_path, text))
    sim = run_config(cfg, tmp_path)
    real = run_config(cfg, tmp_path, simulated=False)
    s_tr, s_tl, s_rows = results(sim.records_dir)
    r_tr, r_tl, r_rows = results(real.records_dir)
    assert s_tr == r_tr and s_tl == r_tl
    assert [r["segment"] for r in s_rows] == [r["segment"] for r in r_rows]
    for s, r in zip(s_rows, r_rows, strict=True):
        for key in ("speaker_start_s", "speaker_end_s"):
            assert s[key] == r[key]
        for key in ("output_start_s", "lag_start_s", "lag_end_s"):
            assert abs(float(s[key]) - float(r[key])) <= 0.05, (key, s, r)


def test_ak37_simulated_clock_is_much_faster(tmp_path: Path) -> None:
    text = " ".join([TALK.replace(" | ", " ")] * 3)
    wav, script, _ = make_input(tmp_path / "in", text, duration_s=60.0)
    cfg = base_config(wav, script, tmp_path / "records")
    started = time.monotonic()
    outcome = run_config(cfg, tmp_path)
    assert time.monotonic() - started < 15
    assert outcome.exit_code == 0 and outcome.ok > 10


def test_virtual_loop_timeouts_and_sleeps() -> None:
    async def main() -> tuple[float, bool]:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await asyncio.sleep(100)
        try:
            await asyncio.wait_for(asyncio.Event().wait(), 4)
        except TimeoutError:
            timed_out = True
        else:
            timed_out = False
        return loop.time() - t0, timed_out

    started = time.monotonic()
    with asyncio.Runner(loop_factory=VirtualTimeEventLoop) as runner:
        elapsed, timed_out = runner.run(main())
    assert elapsed == pytest.approx(104.0)
    assert timed_out
    assert time.monotonic() - started < 1


def test_segment_carries_its_source_audio(tmp_path: Path) -> None:
    cfg = setup(tmp_path, "Guten Morgen.")
    session = prepare(cfg, tmp_path)
    seen: list[AudioClip] = []
    channel = session.channel

    class Spy:
        async def render(self, segment: Segment) -> Any:
            seen.append(segment.audio)
            return await channel.render(segment)

    session.channel = Spy()
    run_session(session)
    assert len(seen) == 1
    assert seen[0].duration_s == pytest.approx(1.07, abs=0.001)
    assert any(seen[0].samples)


def test_ak18_ak32_hanging_recognition_does_not_stall_the_session(tmp_path: Path) -> None:
    cfg = setup(tmp_path)
    cfg["engines"]["recognition"]["hang_calls"] = [100]  # hangs at 2.0 s
    outcome = run_config(cfg, tmp_path)
    rows = lag_rows(outcome.records_dir)
    info = json.loads((outcome.records_dir / "session.json").read_text())
    assert outcome.status == "completed"
    assert info["ended_at_s"] < info["input_end_s"] + 5
    assert rows and rows[0]["status"] == "ok"
    msgs = [e["msg"] for e in log_entries(outcome.records_dir)]
    assert "recognition failing" in msgs and "caught up with real time" in msgs
    assert "passthrough started" in msgs  # PROJ-3 AK-21
    cfg["engines"]["recognition"]["hang"] = True  # never answers at all
    outcome = run_config(cfg, tmp_path)
    info = json.loads((outcome.records_dir / "session.json").read_text())
    assert outcome.status == "completed" and outcome.segments == 0
    assert info["ended_at_s"] < info["input_end_s"] + 9
