"""PROJ-2 AK-32: the short fake test set runs in every check against the checked-in baseline."""

from __future__ import annotations

import io
import json
from pathlib import Path

from audio_translator.replay import harness

REPO = Path(__file__).resolve().parents[1]
CONFIG = REPO / "replay" / "fake-short.yaml"
BASELINE = REPO / "replay" / "fake-short.baseline.json"


def _only_run(runs: Path) -> Path:
    (run_dir,) = list(runs.iterdir())
    return run_dir


def test_fake_short_against_checked_in_baseline(tmp_path: Path) -> None:
    out = io.StringIO()
    code = harness.run_command(CONFIG, runs_dir=tmp_path, out=out, err=out)
    text = out.getvalue()
    assert code == harness.EXIT_PASSED, text
    run_dir = _only_run(tmp_path)
    results = json.loads((run_dir / "results.json").read_text("utf-8"))
    assert results["status"] == "passed"
    assert results["baseline"]["compared"] is True, results["baseline"]
    assert results["checks"]["regressions"] == []
    # both directions of the PROJ-1 samples
    assert {r["channel"] for r in results["recordings"]} == {"en", "de"}
    # the Lag target is shown (AK-9) but is no limit for the fake test set
    report = (run_dir / "report.md").read_text("utf-8")
    assert "Lag-Ziel" in report
    assert results["total"]["target"] in {"reached", "missed"}
    assert results["checks"]["limit_failures"] == []
    # the baseline file was not touched by the run (AK-26)
    assert json.loads(BASELINE.read_text("utf-8"))["started_at"] != results["started_at"]


def test_same_results_as_baseline_show_zero_difference(tmp_path: Path) -> None:
    """AK-29: a run with its own results file as baseline shows difference 0 everywhere."""
    out = io.StringIO()
    first = tmp_path / "first"
    assert harness.run_command(CONFIG, runs_dir=first, out=out, err=out) == 0
    own = _only_run(first) / "results.json"
    second = tmp_path / "second"
    assert harness.run_command(CONFIG, runs_dir=second, baseline=own, out=out, err=out) == 0
    report = (_only_run(second) / "report.md").read_text("utf-8")
    assert "(Δ ±0)" in report
    deltas = [part.split(")")[0] for part in report.split("(Δ ")[1:]]
    assert deltas and all(d == "±0" for d in deltas), {d for d in deltas if d != "±0"}
