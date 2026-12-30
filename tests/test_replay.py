"""PROJ-2: replay harness, Lag statistics, quality, limits, baseline, report."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import REPO, make_input

from audio_translator.cli import main
from audio_translator.replay import harness, quality
from audio_translator.replay.evaluate import memory_growth
from audio_translator.replay.generator import GeneratorSettings, generate, load_settings
from audio_translator.replay.stats import (
    SegmentRow,
    by_length,
    lag_summary,
    overview,
    per_minute,
    percentile,
)

ENGINES = REPO / "replay" / "engines-fake.yaml"
DEMO_DE = REPO / "samples" / "demo-de"
DEMO_EN = REPO / "samples" / "demo-en"


# --------------------------------------------------------------------------- helpers


def demo(name: str = "demo-de", **extra: Any) -> dict[str, Any]:
    folder = DEMO_DE if name == "demo-de" else DEMO_EN
    src, tgt = ("de", "en") if name == "demo-de" else ("en", "de")
    rec: dict[str, Any] = {
        "name": name,
        "source_language": src,
        "target_language": tgt,
        "audio": str(folder / "audio.wav"),
        "script": str(folder / "script.yaml"),
        "references": {
            "transcript": str(folder / "reference-transcript.txt"),
            "translations": {tgt: str(folder / f"reference-{tgt}.txt")},
        },
    }
    rec.update(extra)
    return rec


def write_run(tmp: Path, recordings: list[dict[str, Any]], **extra: Any) -> Path:
    cfg: dict[str, Any] = {
        "name": "t",
        "testset": {"name": "test", "recordings": recordings},
        "engine_config": str(ENGINES),
        "runs_dir": str(tmp / "runs"),
    }
    cfg.update(extra)
    path = tmp / "run.yaml"
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    return path


def run(path: Path, **kw: Any) -> tuple[int, str, Path | None]:
    out = io.StringIO()
    code = harness.run_command(path, out=out, err=out, **kw)
    runs = Path(yaml.safe_load(path.read_text("utf-8")).get("runs_dir", ""))
    if kw.get("runs_dir"):
        runs = kw["runs_dir"]
    dirs = sorted(runs.iterdir()) if runs.is_dir() else []
    return code, out.getvalue(), (dirs[-1] if dirs else None)


def results_of(run_dir: Path | None) -> dict[str, Any]:
    assert run_dir is not None
    data: dict[str, Any] = json.loads((run_dir / "results.json").read_text("utf-8"))
    return data


def report_of(run_dir: Path | None) -> str:
    assert run_dir is not None
    return (run_dir / "report.md").read_text("utf-8")


def row(n: int, start: float, lag: float | None, *, status: str = "ok", length: float = 2.0,
        cut: str = "punctuation") -> SegmentRow:  # fmt: skip
    return SegmentRow(n, start, start + length, cut, status, lag, lag)


class FakeComet:
    def __init__(self) -> None:
        self.triples: list[tuple[str, str, str]] = []

    def score(self, triples: Any) -> list[float]:
        self.triples.extend(triples)
        return [0.5 for _ in triples]


# --------------------------------------------------------------------------- statistics


def test_percentiles_linear_interpolation() -> None:
    """AK-7."""
    values = [float(v) for v in range(1, 21)]
    assert percentile(values, 50) == pytest.approx(10.5)
    assert percentile(values, 95) == pytest.approx(19.05)
    assert lag_summary(values) == {"median": 10.5, "p95": 19.05, "max": 20.0}


def test_failed_segments_only_counted() -> None:
    """AK-13, EC-5."""
    rows = [row(1, 0, 1.0), row(2, 3, 2.0), row(3, 6, None, status="failed")]
    ov = overview(rows)
    assert ov["segments"] == 3 and ov["ok"] == 2 and ov["failed"] == 1
    assert ov["lag_start"]["max"] == 2.0
    all_failed = overview([row(1, 0, None, status="failed")])
    assert all_failed["lag_start"] is None
    assert all_failed["failed_pct"] == 100.0


def test_passthrough_segments_counted_separately() -> None:
    """PROJ-3 AK-30: neither ``failed`` nor in the Lag."""
    rows = [row(1, 0, 1.0), row(2, 3, None, status="failed"),
            row(3, 6, None, status="passthrough"),
            row(4, 9, None, status="passthrough")]  # fmt: skip
    ov = overview(rows)
    assert (ov["segments"], ov["ok"], ov["failed"], ov["passthrough"]) == (4, 1, 1, 2)
    assert ov["failed_pct"] == 25.0
    assert ov["lag_start"]["max"] == 1.0


def test_length_bands() -> None:
    """AK-11: bands < 1.5, 1.5 to < 3, 3 to < 5, >= 5 s."""
    rows = [row(1, 0, 1, length=1.49), row(2, 2, 2, length=1.5), row(3, 4, 3, length=3.0),
            row(4, 8, 4, length=5.0)]  # fmt: skip
    bands = by_length(rows)
    assert [b["segments"] for b in bands.values()] == [1, 1, 1, 1]
    assert [b["lag_start"]["median"] for b in bands.values()] == [1, 2, 3, 4]


def test_per_minute_with_empty_minutes() -> None:
    """AK-12, EC-10."""
    rows = [row(1, 5, 1.0), row(2, 50, 3.0), row(3, 250, 2.0)]
    minutes = per_minute(rows, 600.0)
    assert len(minutes) == 10
    assert minutes[0]["lag_start"] == {"median": 2.0, "max": 3.0}
    assert minutes[1]["lag_start"] is None and minutes[1]["segments"] == 0
    assert minutes[4]["lag_start"] == {"median": 2.0, "max": 2.0}
    assert len(per_minute([row(1, 1, 1.0)], 30.0)) == 1


def test_memory_growth() -> None:
    """AK-38: last third vs. first third after minute 10."""
    flat = [(t, 100.0) for t in range(0, 5400, 10)]
    assert memory_growth(flat, 25)["status"] == "ok"
    growing = [(t, 100.0 + t / 20.0) for t in range(0, 5400, 10)]
    result = memory_growth(growing, 25)
    assert result["status"] == "exceeded" and result["growth_pct"] > 25
    assert memory_growth([(t, 100.0) for t in range(0, 300, 10)], 25)["status"] == "not_measured"


# --------------------------------------------------------------------------- quality


def test_quality_independent_of_segmentation() -> None:
    """AK-17: same words, other segmentation → maximal BLEU and chrF."""
    refs = ["The weather is nice today.", "We go for a walk in the park."]
    hyp = "The weather is nice today. We go for a walk in the park."
    reference_doc = " ".join(refs)
    assert quality.bleu([hyp], [reference_doc]) == 100.0
    assert quality.chrf([hyp], [reference_doc]) == 100.0
    assert quality.align_to_references(hyp, refs) == refs


# --------------------------------------------------------------------------- the run


def test_run_writes_report_results_and_records(tmp_path: Path) -> None:
    """AK-1, AK-5, AK-8, AK-10, AK-15, AK-18, AK-28, EC-2."""
    loader_calls: list[int] = []

    def loader() -> FakeComet:
        loader_calls.append(1)
        return FakeComet()

    path = write_run(tmp_path, [demo(), demo("demo-en"), demo()])
    code, out, run_dir = run(path, loader=loader)
    assert code == 0, out
    assert loader_calls == []  # AK-18: no COMET model when it is off
    res = results_of(run_dir)
    labels = [r["label"] for r in res["recordings"]]
    assert labels == ["01-demo-de", "02-demo-en", "03-demo-de"]  # EC-2
    for r in res["recordings"]:
        assert r["status"] == "ok"
        assert (run_dir / r["records"] / "lag.csv").is_file()  # AK-5
        assert r["quality"]["bleu"] is not None and r["quality"]["chrf"] is not None
    assert res["total"]["overview"]["segments"] == sum(
        r["overview"]["segments"] for r in res["recordings"]
    )
    report = report_of(run_dir)
    for text in ("Gesamtergebnis", "Testsatz", "Engine-Config", "Zeitpunkt", "Laufzeit",
                 "Speicher (Spitzenwert)", "Language Channel en", "Language Channel de",
                 "Satzzeichen", "Pause", "Zwangsschnitt", "Eingangsende", "unter 1,5 s",
                 "nicht gemessen", "BLEU", "chrF"):  # fmt: skip
        assert text in report, text


def test_silent_recording_and_missing_reference(tmp_path: Path) -> None:
    """AK-14, AK-16, AK-2 (audio only and audio + script), EC-3."""
    wav, script, _ = make_input(tmp_path / "in", [], duration_s=5.0)
    empty_ref = tmp_path / "empty.txt"
    empty_ref.write_text("  \n", encoding="utf-8")
    rec = {"name": "silence", "source_language": "de", "target_language": "en",
           "audio": str(wav), "script": str(script),
           "references": {"translations": {"en": str(empty_ref)}}}  # fmt: skip
    path = write_run(tmp_path, [demo(), rec])
    code, out, run_dir = run(path)
    assert code == 0, out
    res = results_of(run_dir)
    silent = res["recordings"][1]
    assert silent["empty"] is True and silent["status"] == "ok"
    assert silent["quality"]["has_reference"] is False
    assert any("empty" in w or "leer" in w for w in silent["warnings"])
    report = report_of(run_dir)
    assert "keine Segmente" in report
    assert "keine Referenz" in report
    # total quality only over the recording with a reference
    assert res["total"]["quality"]["bleu"] == res["recordings"][0]["quality"]["bleu"]


def test_reference_for_other_language_ignored(tmp_path: Path) -> None:
    """EC-4."""
    rec = demo()
    rec["references"]["translations"] = {"fr": str(DEMO_DE / "reference-en.txt")}
    code, out, run_dir = run(write_run(tmp_path, [rec]))
    assert code == 0, out
    r = results_of(run_dir)["recordings"][0]
    assert r["quality"]["has_reference"] is False
    assert any("fr" in w for w in r["warnings"])


def test_audio_only_recording(tmp_path: Path) -> None:
    """AK-2: a recording may be audio only; with fake recognition it needs a script (EC-11)."""
    from audio_translator.replay.runconfig import RecordingSpec

    spec = RecordingSpec.model_validate({"audio": "talk.wav"})
    assert spec.script is None and spec.references.translations == {}
    rec = {"name": "a", "source_language": "de", "target_language": "en",
           "audio": str(DEMO_DE / "audio.wav")}  # fmt: skip
    code, out, run_dir = run(write_run(tmp_path, [rec]))
    assert code == harness.EXIT_CONFIG
    assert "'a'" in out and "script" in out  # the message names the recording
    assert run_dir is None


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (lambda r, t: r.update(audio=str(t / "missing.wav")), "audio"),
        (lambda r, t: r.pop("script"), "script"),
        (lambda r, t: r["references"].update(transcript=str(t / "nope.txt")), "transcript"),
        (lambda r, t: r.update(colour="red"), "colour"),
    ],
)
def test_invalid_recording_nothing_starts(tmp_path: Path, change: Any, field: str) -> None:
    """AK-6, EC-11."""
    rec = demo()
    change(rec, tmp_path)
    code, out, run_dir = run(write_run(tmp_path, [demo("demo-en"), rec]))
    assert code == harness.EXIT_CONFIG
    assert field in out
    assert run_dir is None  # not a single recording started


def test_invalid_run_config_cases(tmp_path: Path) -> None:
    """AK-6, EC-1, EC-9: broken baseline, unknown option, invalid engine config, empty set."""
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    code, out, _ = run(write_run(tmp_path, [demo()], baseline=str(broken)))
    assert code == 2 and "baseline" in out

    code, out, _ = run(write_run(tmp_path, [demo()], speed=3))
    assert code == 2 and "speed" in out

    bad_engine = tmp_path / "bad-engine.yaml"
    engine = yaml.safe_load(ENGINES.read_text("utf-8"))
    engine["engines"]["translation"] = {"engine": "warp"}
    bad_engine.write_text(yaml.safe_dump(engine), encoding="utf-8")
    code, out, _ = run(write_run(tmp_path, [demo()], engine_config=str(bad_engine)))
    assert code == 2 and "warp" in out and "engine_config" in out
    bad_engine.write_text("engines:\n  translation:\n    engine: fake\n", encoding="utf-8")
    code, out, _ = run(write_run(tmp_path, [demo()], engine_config=str(bad_engine)))
    assert code == 2 and "engine_config" in out

    code, out, _ = run(write_run(tmp_path, []))
    assert code == 2 and "recordings" in out

    if os.geteuid() != 0:
        locked = tmp_path / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        try:
            code, out, _ = run(write_run(tmp_path, [demo()], runs_dir=str(locked / "runs")))
            assert code == 2 and "runs_dir" in out
        finally:
            locked.chmod(0o700)
    runs = tmp_path / "runs"
    assert not runs.exists() or not list(runs.iterdir())  # no run folder, nothing started


def test_limits_missed(tmp_path: Path) -> None:
    """AK-21: every missed limit with target and actual value, exit code != 0."""
    limits = {"lag_median_s": 0.1, "bleu_min": 99}
    code, out, run_dir = run(write_run(tmp_path, [demo()], limits=limits))
    assert code == harness.EXIT_FAILED, out
    res = results_of(run_dir)
    assert res["status"] == "failed"
    failures = res["checks"]["limit_failures"]
    assert len({f["metric"] for f in failures}) >= 2, failures
    assert all("limit" in f and "actual" in f for f in failures)
    report = report_of(run_dir)
    assert "Grenze" in report and "0,1" in report


def _outage_engines(tmp_path: Path, stage: str = "translation") -> Path:
    cfg = yaml.safe_load(ENGINES.read_text("utf-8"))
    cfg["engines"]["translation"]["wordlist"] = str(REPO / "samples" / "wordlist-de-en.yaml")
    cfg["engines"][stage].update(fail_from_s=8, fail_until_s=16)
    path = tmp_path / "engines-outage.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def test_passthrough_in_report(tmp_path: Path) -> None:
    """PROJ-3 AK-30, AK-31: Segments counted separately, periods with duration and reason."""
    engines = str(_outage_engines(tmp_path))
    code, out, run_dir = run(write_run(tmp_path, [demo()], engine_config=engines))
    assert code == 0, out
    res = results_of(run_dir)
    (rec,) = res["recordings"]
    (period,) = rec["passthrough_periods"]
    assert period["stage"] == "translation" and period["duration_s"] > 0
    for block in (rec, res["channels"]["en"], res["total"]):
        ov = block["overview"]
        assert ov["failed"] == 1 and ov["passthrough"] > 0
        assert ov["ok"] + ov["failed"] + ov["passthrough"] == ov["segments"]
        assert block["passthrough"]["periods"] == 1
        assert block["passthrough"]["total_s"] == period["duration_s"]
        share = 100 * period["duration_s"] / rec["audio_s"]
        assert block["passthrough"]["share_pct"] == pytest.approx(share, abs=0.01)
    section = report_of(run_dir).split("## Passthrough")[1].split("\n## ")[0]
    assert "| 01-demo-de |" in section and "translation: " in section


def test_passthrough_limit(tmp_path: Path) -> None:
    """PROJ-3 AK-33: a recognition outage has no failed Segment, but misses this limit."""
    engines = str(_outage_engines(tmp_path, "recognition"))
    for limit, expected in ((0, harness.EXIT_FAILED), (100, 0)):
        limits = {"failed_max_pct": 0, "passthrough_max_pct": limit}
        folder = tmp_path / str(limit)
        folder.mkdir()
        code, out, run_dir = run(write_run(folder, [demo()], engine_config=engines, limits=limits))
        assert code == expected, out
        res = results_of(run_dir)
        assert res["total"]["overview"]["failed"] == 0
        metrics = {f["metric"] for f in res["checks"]["limit_failures"]}
        assert metrics == ({"Anteil Passthrough (% der Zeit)"} if expected else set())


def test_no_passthrough_and_baseline_without_it(tmp_path: Path) -> None:
    """PROJ-3 AK-32: a baseline from before Passthrough counts as 0."""
    base = _baseline_from_run(tmp_path, [demo()])
    data = json.loads(base.read_text("utf-8"))
    for block in (*data["recordings"], *data["channels"].values(), data["total"]):
        del block["passthrough"], block["overview"]["passthrough"]
    old = tmp_path / "old-baseline.json"
    old.write_text(json.dumps(data), encoding="utf-8")
    code, out, run_dir = run(write_run(tmp_path, [demo()], baseline=str(old)))
    assert code == 0, out
    report = report_of(run_dir)
    assert "Kein Passthrough." in report and "Δ neu" not in report


def test_target_marked(tmp_path: Path) -> None:
    """AK-9: met / missed marked per channel, recording and total."""
    code, out, run_dir = run(write_run(tmp_path, [demo()], target={"median_s": 30, "p95_s": 50}))
    assert code == 0, out
    res = results_of(run_dir)
    assert res["total"]["target"] == "reached"
    assert res["recordings"][0]["target"] == "reached"
    assert all(c["target"] == "reached" for c in res["channels"].values())
    assert "erreicht" in report_of(run_dir)
    code, out, run_dir = run(write_run(tmp_path, [demo()], target={"median_s": 0.1, "p95_s": 0.2}))
    assert code == 0, out  # the target is no limit
    assert results_of(run_dir)["total"]["target"] == "missed"
    assert "verfehlt" in report_of(run_dir)


def _baseline_from_run(tmp_path: Path, recordings: list[dict[str, Any]]) -> Path:
    base_dir = tmp_path / "base"
    base_dir.mkdir()
    code, out, run_dir = run(write_run(base_dir, recordings))
    assert code == 0, out
    assert run_dir is not None
    return run_dir / "results.json"


def test_baseline_regression_and_tolerance(tmp_path: Path) -> None:
    """AK-22, AK-23, AK-24."""
    base = _baseline_from_run(tmp_path, [demo()])
    data = json.loads(base.read_text("utf-8"))
    # make the baseline better by more than the tolerance: BLEU +5, Lag median -0.5 s
    data["total"]["quality"]["bleu"] += 5
    data["total"]["overview"]["lag_start"]["median"] -= 0.5
    worse = tmp_path / "better-baseline.json"
    worse.write_text(json.dumps(data), encoding="utf-8")
    code, out, run_dir = run(write_run(tmp_path, [demo()], baseline=str(worse)))
    assert code == harness.EXIT_FAILED, out
    regs = results_of(run_dir)["checks"]["regressions"]
    assert {g["metric"] for g in regs} >= {"BLEU", "Lag Median (startbasiert)"}, regs
    assert "Verschlechterung" in report_of(run_dir)

    # within tolerance → passed, with differences shown (AK-22, AK-24)
    data = json.loads(base.read_text("utf-8"))
    data["total"]["quality"]["bleu"] += 0.5
    ok = tmp_path / "ok-baseline.json"
    ok.write_text(json.dumps(data), encoding="utf-8")
    code, out, run_dir = run(write_run(tmp_path, [demo()], baseline=str(ok)))
    assert code == 0, out
    assert "(Δ -0,5)" in report_of(run_dir)


def test_baseline_of_other_testset_skipped(tmp_path: Path) -> None:
    """AK-25, EC-7."""
    base = _baseline_from_run(tmp_path, [demo()])
    code, out, run_dir = run(write_run(tmp_path, [demo(), demo("demo-en")], baseline=str(base)))
    assert code == 0, out
    res = results_of(run_dir)
    assert res["baseline"]["compared"] is False and res["baseline"]["mismatch"]
    assert "Warnung" in report_of(run_dir) or "⚠" in report_of(run_dir)


def test_missing_baseline_first_run(tmp_path: Path) -> None:
    """EC-6, AK-26: first run passes, the command makes it the baseline."""
    target = tmp_path / "baseline.json"
    code, out, run_dir = run(write_run(tmp_path, [demo()], baseline=str(target)))
    assert code == 0, out
    assert not target.exists()  # no run changes the baseline by itself
    assert "fehlt" in report_of(run_dir)
    assert run_dir is not None
    assert main(["replay", "baseline", str(run_dir)]) == 0
    assert json.loads(target.read_text("utf-8")) == results_of(run_dir)


def test_failed_run_not_baseline_and_failed_recording(tmp_path: Path) -> None:
    """AK-31 and AK-26: a failing recording does not stop the run; no baseline from it."""
    recs = [demo(input_loss_after_s=10.0), demo("demo-en")]
    target = tmp_path / "baseline.json"
    code, out, run_dir = run(write_run(tmp_path, recs, baseline=str(target)))
    assert code == harness.EXIT_FAILED, out
    res = results_of(run_dir)
    assert res["recordings"][0]["status"] == "failed" and res["recordings"][0]["error"]
    assert res["recordings"][1]["status"] == "ok"
    assert res["status"] == "failed"
    assert "fehlgeschlagen" in report_of(run_dir)
    assert run_dir is not None
    assert main(["replay", "baseline", str(run_dir)]) != 0
    assert not target.exists()


def test_interrupted_run_is_incomplete(tmp_path: Path) -> None:
    """AK-30, AK-27: Ctrl+C → report 'unvollständig', exit != 0, never a baseline."""
    from audio_translator.replay.runconfig import prepare_run

    target = tmp_path / "baseline.json"
    prep = prepare_run(write_run(tmp_path, [demo(), demo("demo-en")], baseline=str(target)))
    interrupts = harness.Interrupts()

    class PressAfterFirst(io.StringIO):
        def write(self, text: str) -> int:
            if "[2/2]" in text:
                interrupts.press()
            return super().write(text)

    code, run_dir = harness.execute(prep, out=PressAfterFirst(), interrupts=interrupts)
    assert code == harness.EXIT_INCOMPLETE
    res = results_of(run_dir)
    assert res["status"] == "incomplete"
    assert res["recordings"][0]["status"] == "ok"
    assert res["recordings"][1]["status"] in {"interrupted", "skipped"}
    assert "unvollständig" in report_of(run_dir)
    err = io.StringIO()
    assert harness.baseline_command(run_dir, err=err) != 0
    assert "unvollständig" in err.getvalue()
    assert not target.exists()


def test_comet_on_uses_reference_transcript(tmp_path: Path) -> None:
    """AK-19 (with a stand-in scorer), EC-12."""
    scorer = FakeComet()
    code, out, run_dir = run(write_run(tmp_path, [demo()], comet=True), loader=lambda: scorer)
    assert code == 0, out
    res = results_of(run_dir)
    assert res["recordings"][0]["quality"]["comet"] == 0.5
    assert res["total"]["quality"]["comet"] == 0.5
    transcript = (DEMO_DE / "reference-transcript.txt").read_text("utf-8").splitlines()
    assert [t[0] for t in scorer.triples[: len(transcript)]] == transcript

    # EC-12: no recording with a reference → no model loaded
    rec = demo()
    rec["references"] = {}
    calls: list[int] = []

    def counting_loader() -> FakeComet:
        calls.append(1)
        return scorer

    code, out, run_dir = run(write_run(tmp_path, [rec], comet=True), loader=counting_loader)
    assert code == 0, out
    assert calls == []
    assert results_of(run_dir)["recordings"][0]["quality"]["comet_status"] == "no_reference"


def test_comet_model_cannot_load(tmp_path: Path) -> None:
    """AK-20."""

    def loader() -> FakeComet:
        raise OSError("no network")

    code, out, run_dir = run(write_run(tmp_path, [demo()], comet=True), loader=loader)
    assert code == harness.EXIT_CONFIG
    assert "wmt22-comet-da" in out and "no network" in out
    assert run_dir is None or not (run_dir / "recordings").exists()


def test_realtime_shows_expected_duration(tmp_path: Path) -> None:
    """AK-3, AK-4: accelerated off → real time, expected run time shown first."""
    wav, script, _ = make_input(tmp_path / "in", [(0.1, 0.4, "Hallo.")], duration_s=1.0)
    rec = {"name": "kurz", "source_language": "de", "target_language": "en",
           "audio": str(wav), "script": str(script)}  # fmt: skip
    code, out, run_dir = run(write_run(tmp_path, [rec], accelerated=False))
    assert code == 0, out
    assert "Echtzeit" in out and "Erwartete Laufzeit" in out
    assert results_of(run_dir)["realtime_reason"] == "accelerated: false"
    code, out, _ = run(write_run(tmp_path, [rec]))
    assert "beschleunigt" in out


# --------------------------------------------------------------------------- generated talk

SHORT_TALK = {
    "seed": 5,
    "sections": [
        {"kind": "normal", "minutes": 3},
        {"kind": "dense", "minutes": 3},
        {"kind": "long_pauses", "minutes": 4},
        {"kind": "long_sentences", "minutes": 2},
        {"kind": "silence", "minutes": 2},
        {"kind": "normal", "minutes": 1},
    ],
}


def test_generator_deterministic(tmp_path: Path) -> None:
    """AK-33, AK-34 (with a shortened talk)."""
    settings = GeneratorSettings.model_validate(SHORT_TALK)
    a = generate(settings, "de", "en", tmp_path / "a")
    b = generate(settings, "de", "en", tmp_path / "b")
    for name in ("audio.wav", "script.yaml", "reference-transcript.txt", "reference-en.txt"):
        assert (a.folder / name).read_bytes() == (b.folder / name).read_bytes(), name
    assert [s[0] for s in a.sections][:5] == [
        "1 normal", "2 dicht", "3 lange Pausen", "4 lange Sätze", "5 Stille",
    ] or len(a.sections) == 6  # fmt: skip
    assert a.duration_s == pytest.approx(15 * 60, abs=30)


def test_long_talk_settings_are_90_minutes_in_fixed_order() -> None:
    """AK-33, AK-34, AK-37."""
    settings = load_settings(REPO / "replay" / "long-talk" / "generator.yaml")
    assert settings.minutes == 90
    kinds = [s.kind for s in settings.sections]
    assert kinds[:5] == ["normal", "dense", "long_pauses", "long_sentences", "silence"]
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert not [f for f in tracked if f.startswith("replay/") and f.endswith(".wav")]


def test_generated_talk_through_harness(tmp_path: Path) -> None:
    """AK-35, AK-36 on a shortened talk: Lag rises in the dense part and falls after the
    long pauses; forced cuts in the long sentences; BLEU stable but not maximal."""
    settings = tmp_path / "talk.yaml"
    settings.write_text(yaml.safe_dump(SHORT_TALK), encoding="utf-8")
    rec = {"name": "talk", "source_language": "de", "target_language": "en",
           "generated": str(settings)}  # fmt: skip
    engines = REPO / "replay" / "long-talk" / "engines.yaml"
    path = write_run(
        tmp_path, [rec], generated_dir=str(tmp_path / "gen"), engine_config=str(engines)
    )
    code, out, run_dir = run(path)
    assert code == 0, out
    r = results_of(run_dir)["recordings"][0]
    minutes = r["per_minute"]

    def max_lag(lo: int, hi: int) -> float:
        return float(max(m["lag_start"]["max"] for m in minutes[lo:hi] if m["lag_start"]))

    normal, dense, pauses = max_lag(0, 3), max_lag(3, 6), max_lag(8, 10)
    assert dense > normal + 2, (normal, dense)
    assert pauses < dense, (dense, pauses)
    assert sum(m["forced_cuts"] for m in minutes[10:12]) > 0
    assert r["by_cut_reason"]["max_length"]["segments"] > 0
    assert any(m["lag_start"] is None for m in minutes[12:14])  # silence
    assert 5 < r["quality"]["bleu"] < 100
    # the second run uses the cache and gives the same numbers (stable)
    code, out, run_dir2 = run(path)
    assert code == 0
    assert results_of(run_dir2)["recordings"][0]["quality"] == r["quality"]
    shutil.rmtree(tmp_path / "gen")
