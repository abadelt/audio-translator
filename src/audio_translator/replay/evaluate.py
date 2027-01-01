"""Evaluation of a replay run: statistics, quality, target, limits, baseline, memory."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from audio_translator.replay import cloud, quality
from audio_translator.replay.runconfig import PreparedRun, Recording
from audio_translator.replay.stats import (
    SegmentRow,
    by_cut_reason,
    by_length,
    overview,
    per_minute,
    read_lag_record,
)

RESULTS_FORMAT = 1
MEMORY_SKIP_S = 600.0
"""Memory growth is judged after the first 10 minutes of speaking time (AK-38)."""
MEMORY_MIN_WINDOW_S = 180.0

RecordingStatus = Literal["ok", "failed", "interrupted", "skipped"]


@dataclass
class RecordingRun:
    recording: Recording
    status: RecordingStatus
    error: str | None = None
    records_dir: Path | None = None
    memory: list[tuple[float, float]] = field(default_factory=list)
    """(speaking time in s, resident memory in MB) samples during the Session."""


def read_hypothesis(records_dir: Path, rows: Sequence[SegmentRow]) -> str:
    """The spoken translation of a Session: text of all ``ok`` Segments in order."""
    ok = {r.segment for r in rows if r.ok}
    texts: list[str] = []
    for line in (records_dir / "translation.txt").read_text("utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        number, _, rest = line.partition(" ")
        if not number.isdigit() or int(number) not in ok:
            continue
        _span, _, text = rest.partition("] ")
        texts.append(text)
    return quality.normalize(" ".join(texts))


def read_passthrough_periods(records_dir: Path, channel: str) -> list[dict[str, Any]]:
    """The Passthrough periods of a Language Channel from the session info (PROJ-3)."""
    info = json.loads((records_dir / "session.json").read_text("utf-8"))
    periods: list[dict[str, Any]] = info.get("passthrough_periods", {}).get(channel, [])
    return periods


def memory_growth(samples: Sequence[tuple[float, float]], limit_pct: float) -> dict[str, Any]:
    """Average memory in the first and last third after minute 10 of speaking time."""
    after = [(t, m) for t, m in samples if t >= MEMORY_SKIP_S]
    if not after or after[-1][0] - MEMORY_SKIP_S < MEMORY_MIN_WINDOW_S:
        return {"status": "not_measured", "limit_pct": limit_pct}
    end = after[-1][0]
    third = (end - MEMORY_SKIP_S) / 3.0
    first = [m for t, m in after if t < MEMORY_SKIP_S + third]
    last = [m for t, m in after if t >= end - third]
    if not first or not last:
        return {"status": "not_measured", "limit_pct": limit_pct}
    a = sum(first) / len(first)
    b = sum(last) / len(last)
    growth = 100.0 * (b - a) / a if a > 0 else 0.0
    return {
        "status": "exceeded" if growth > limit_pct else "ok",
        "first_third_mb": round(a, 1),
        "last_third_mb": round(b, 1),
        "growth_pct": round(growth, 1),
        "limit_pct": limit_pct,
    }


def _scope_block(
    rows: Sequence[SegmentRow],
    hyps: Sequence[str],
    refs: Sequence[str],
    comet: dict[str, Any],
    periods: Sequence[dict[str, Any]],
    audio_s: float,
) -> dict[str, Any]:
    passthrough_s = sum(p["duration_s"] or 0.0 for p in periods)
    q: dict[str, Any] = {"has_reference": bool(refs), "bleu": None, "chrf": None}
    if refs:
        q["bleu"] = quality.bleu(hyps, refs)
        q["chrf"] = quality.chrf(hyps, refs)
    q.update(comet)
    return {
        "overview": overview(rows),
        "passthrough": {
            "periods": len(periods),
            "total_s": round(passthrough_s, 3),
            "share_pct": round(100.0 * passthrough_s / audio_s, 4) if audio_s > 0 else 0.0,
        },
        "by_cut_reason": by_cut_reason(rows),
        "by_length": by_length(rows),
        "quality": q,
    }


def _target(block: dict[str, Any], target: dict[str, float]) -> str:
    lag = block["overview"]["lag_start"]
    if lag is None:
        return "no_segments"
    ok = lag["median"] <= target["median_s"] + 1e-9 and lag["p95"] <= target["p95_s"] + 1e-9
    return "reached" if ok else "missed"


ScopeKey = tuple[str, str]  # ("total", "") | ("channel", "en") | ("recording", label)


def scope_name(kind: str, key: str) -> str:
    if kind == "total":
        return "gesamt"
    if kind == "channel":
        return f"Language Channel {key}"
    return f"Aufnahme {key}"


def iter_scopes(results: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    out: list[tuple[str, str, dict[str, Any]]] = []
    for rec in results["recordings"]:
        if rec.get("overview") is not None:
            out.append(("recording", rec["label"], rec))
    for lang, block in results["channels"].items():
        out.append(("channel", lang, block))
    out.append(("total", "", results["total"]))
    return out


def find_scope(results: dict[str, Any], kind: str, key: str) -> dict[str, Any] | None:
    if kind == "total":
        total = results.get("total")
        return total if isinstance(total, dict) else None
    if kind == "channel":
        block = results.get("channels", {}).get(key)
        return block if isinstance(block, dict) else None
    for rec in results.get("recordings", []):
        if isinstance(rec, dict) and rec.get("label") == key:
            return rec if rec.get("overview") is not None else None
    return None


def get_path(block: dict[str, Any] | None, path: Sequence[str]) -> Any:
    cur: Any = block
    for part in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


# (path, label, direction: +1 higher is worse, tolerance key)
CHECKED_METRICS: tuple[tuple[tuple[str, ...], str, int, str], ...] = (
    (("overview", "lag_start", "median"), "Lag Median (startbasiert)", 1, "lag_s"),
    (("overview", "lag_start", "p95"), "Lag p95 (startbasiert)", 1, "lag_s"),
    (("overview", "lag_end", "median"), "Lag Median (endbasiert)", 1, "lag_s"),
    (("overview", "lag_end", "p95"), "Lag p95 (endbasiert)", 1, "lag_s"),
    (("overview", "failed_pct"), "Anteil failed (%)", 1, "failed_pct"),
    (("quality", "bleu"), "BLEU", -1, "bleu"),
    (("quality", "chrf"), "chrF", -1, "chrf"),
    (("quality", "comet"), "COMET", -1, "comet"),
)

LIMITS: tuple[tuple[str, tuple[str, ...], str, int], ...] = (
    ("lag_median_s", ("overview", "lag_start", "median"), "Lag Median (startbasiert)", 1),
    ("lag_p95_s", ("overview", "lag_start", "p95"), "Lag p95 (startbasiert)", 1),
    ("failed_max_pct", ("overview", "failed_pct"), "Anteil failed (%)", 1),
    ("passthrough_max_pct", ("passthrough", "share_pct"), "Anteil Passthrough (% der Zeit)", 1),
    ("bleu_min", ("quality", "bleu"), "BLEU", -1),
    ("chrf_min", ("quality", "chrf"), "chrF", -1),
    ("comet_min", ("quality", "comet"), "COMET", -1),
)


def check_limits(results: dict[str, Any], limits: dict[str, Any]) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    for kind, key, block in iter_scopes(results):
        for limit_key, path, label, direction in LIMITS:
            limit = limits.get(limit_key)
            if limit is None:
                continue
            actual = get_path(block, path)
            if actual is None:
                continue
            bad = actual > limit + 1e-9 if direction > 0 else actual < limit - 1e-9
            if bad:
                failures.append(
                    {
                        "scope": scope_name(kind, key),
                        "metric": label,
                        "op": "<=" if direction > 0 else ">=",
                        "limit": limit,
                        "actual": actual,
                    }
                )
    return failures


def compare_baseline(
    results: dict[str, Any], baseline: dict[str, Any], tolerances: dict[str, float]
) -> list[dict[str, Any]]:
    regressions: list[dict[str, Any]] = []
    for kind, key, block in iter_scopes(results):
        base_block = find_scope(baseline, kind, key)
        if base_block is None:
            continue
        for path, label, direction, tol_key in CHECKED_METRICS:
            actual = get_path(block, path)
            base = get_path(base_block, path)
            if not isinstance(actual, int | float) or not isinstance(base, int | float):
                continue
            tol = tolerances[tol_key]
            worse = actual - base if direction > 0 else base - actual
            if worse > tol + 1e-9:
                regressions.append(
                    {
                        "scope": scope_name(kind, key),
                        "metric": label,
                        "baseline": base,
                        "actual": actual,
                        "tolerance": tol,
                    }
                )
    return regressions


def evaluate(
    prep: PreparedRun,
    runs: Sequence[RecordingRun],
    *,
    run_dir: Path,
    started_at: str,
    duration_s: float,
    peak_memory_mb: float,
    interrupted: bool,
    comet_scorer: quality.CometScorer | None,
    display: Callable[[Path], str] = str,
) -> dict[str, Any]:
    cfg = prep.config
    target = cfg.target.model_dump()
    rec_results: list[dict[str, Any]] = []
    rows_by: dict[str, list[SegmentRow]] = {}
    hyp_by: dict[str, str] = {}
    times_by: dict[str, dict[str, list[float]]] = {}
    comet_on = cfg.comet and comet_scorer is not None
    for run in runs:
        rec = run.recording
        entry: dict[str, Any] = {
            "label": rec.label,
            "index": rec.index,
            "name": rec.name,
            "source_language": rec.source_language,
            "channel": rec.target_language,
            "status": run.status,
            "error": run.error,
            "records": (
                str(run.records_dir.relative_to(run_dir)) if run.records_dir is not None else None
            ),
            "audio_s": round(rec.duration_s, 3),
            "warnings": rec.warnings,
            "overview": None,
        }
        if run.records_dir is not None:  # PROJ-6: costs and response times (AK-37)
            costs = cloud.read_costs(run.records_dir)
            times = cloud.read_stage_times(run.records_dir)
            if costs is not None:
                entry["costs"] = {
                    "total_eur": costs.get("estimated_total_eur"),
                    "stages_eur": costs.get("stages_eur", {}),
                }
            if times:
                entry["stage_times"] = cloud.summarize_times(times)
                times_by[rec.label] = times
        if run.status == "ok" and run.records_dir is not None:
            rows = read_lag_record(run.records_dir / "lag.csv")
            rows_by[rec.label] = rows
            hyp_by[rec.label] = read_hypothesis(run.records_dir, rows)
            entry["empty"] = not rows
            entry["passthrough_periods"] = read_passthrough_periods(
                run.records_dir, rec.target_language
            )
            entry["per_minute"] = per_minute(rows, rec.duration_s, rec.sections)
            entry["memory"] = memory_growth(run.memory, cfg.limits.memory_growth_max_pct)
        rec_results.append(entry)

    evaluated = [
        (run, e) for run, e in zip(runs, rec_results, strict=True) if e["label"] in rows_by
    ]

    # COMET (only recordings with a reference)
    comet_by: dict[str, float] = {}
    comet_total: float | None = None
    comet_channel: dict[str, float] = {}
    if comet_on and comet_scorer is not None:
        items = [
            (run.recording.transcript_ref or [], hyp_by[e["label"]], run.recording.translation_ref)
            for run, e in evaluated
            if run.recording.translation_ref
        ]
        labels = [e["label"] for run, e in evaluated if run.recording.translation_ref]
        ref_channels = [e["channel"] for run, e in evaluated if run.recording.translation_ref]
        if items:
            typed = [(s, h, list(r or [])) for s, h, r in items]
            per, comet_total = quality.comet_scores(comet_scorer, typed)
            comet_by = dict(zip(labels, per, strict=True))
            for lang in set(ref_channels):
                sub = [
                    (s, h, r) for (s, h, r), c in zip(typed, ref_channels, strict=True) if c == lang
                ]
                _, comet_channel[lang] = quality.comet_scores(comet_scorer, sub)

    def comet_info(value: float | None, has_ref: bool) -> dict[str, Any]:
        if not cfg.comet:
            return {"comet": None, "comet_status": "off"}
        if not has_ref:
            return {"comet": None, "comet_status": "no_reference"}
        if value is None:
            return {"comet": None, "comet_status": "off"}
        return {"comet": value, "comet_status": "measured"}

    for run, entry in evaluated:
        ref = run.recording.translation_ref
        hyps = [hyp_by[entry["label"]]] if ref else []
        refs = [" ".join(ref)] if ref else []
        block = _scope_block(
            rows_by[entry["label"]],
            hyps,
            refs,
            comet_info(comet_by.get(entry["label"]), bool(ref)),
            entry["passthrough_periods"],
            entry["audio_s"],
        )
        entry.update(block)
        entry["target"] = _target(block, target)

    channels: dict[str, dict[str, Any]] = {}
    for lang in sorted({e["channel"] for _, e in evaluated}):
        group = [(run, e) for run, e in evaluated if e["channel"] == lang]
        rows = [r for _, e in group for r in rows_by[e["label"]]]
        with_ref = [(run, e) for run, e in group if run.recording.translation_ref]
        block = _scope_block(
            rows,
            [hyp_by[e["label"]] for _, e in with_ref],
            [" ".join(run.recording.translation_ref or []) for run, _ in with_ref],
            comet_info(comet_channel.get(lang), bool(with_ref)),
            [p for _, e in group for p in e["passthrough_periods"]],
            sum(e["audio_s"] for _, e in group),
        )
        block["target"] = _target(block, target)
        channels[lang] = block

    all_rows = [r for _, e in evaluated for r in rows_by[e["label"]]]
    with_ref = [(run, e) for run, e in evaluated if run.recording.translation_ref]
    total = _scope_block(
        all_rows,
        [hyp_by[e["label"]] for _, e in with_ref],
        [" ".join(run.recording.translation_ref or []) for run, _ in with_ref],
        comet_info(comet_total, bool(with_ref)),
        [p for _, e in evaluated for p in e["passthrough_periods"]],
        sum(e["audio_s"] for _, e in evaluated),
    )
    total["target"] = _target(total, target)

    results: dict[str, Any] = {
        "format": RESULTS_FORMAT,
        "name": cfg.name,
        "run_config": display(prep.path),
        "started_at": started_at,
        "duration_s": round(duration_s, 1),
        "peak_memory_mb": round(peak_memory_mb, 1),
        "clock": "accelerated" if prep.simulated else "realtime",
        "realtime_reason": prep.realtime_reason,
        "audio_total_s": round(prep.audio_total_s, 3),
        "testset": {
            "name": prep.testset_name,
            "fingerprint": prep.testset_fingerprint,
            "recordings": len(prep.recordings),
        },
        "engine_config": {
            "path": display(prep.engine_config_path),
            "fingerprint": prep.engine_fingerprint,
        },
        "target": target,
        "limits": cfg.limits.model_dump(),
        "tolerances": cfg.tolerances.model_dump(),
        "comet": {"enabled": cfg.comet, "model": quality.COMET_MODEL if cfg.comet else None},
        "warnings": list(prep.warnings),
        "recordings": rec_results,
        "channels": channels,
        "total": total,
    }
    with_costs = [e for e in rec_results if e.get("costs")]
    if with_costs or times_by:
        stages: dict[str, float] = {}
        for e in with_costs:
            for stage, value in (e["costs"].get("stages_eur") or {}).items():
                stages[stage] = stages.get(stage, 0.0) + float(value or 0.0)
        results["cloud"] = {
            "total_eur": round(sum(float(e["costs"].get("total_eur") or 0) for e in with_costs), 4),
            "stages_eur": {k: round(v, 4) for k, v in sorted(stages.items())},
            "estimate_eur": prep.cost_estimate,
            "stage_times": cloud.summarize_times(cloud.combine(list(times_by.values()))),
        }

    # checks
    limit_failures = check_limits(results, cfg.limits.model_dump())
    baseline_info: dict[str, Any] = {
        "path": display(prep.baseline_path) if prep.baseline_path else None,
        "compared": False,
        "note": None,
    }
    regressions: list[dict[str, Any]] = []
    base = prep.baseline
    if prep.baseline_path is None:
        baseline_info["note"] = "keine Baseline angegeben"
    elif base is None:
        baseline_info["note"] = "Baseline-Datei fehlt noch (erster Lauf): kein Vergleich"
    else:
        same_set = base["testset"].get("fingerprint") == prep.testset_fingerprint
        same_engine = base["engine_config"].get("fingerprint") == prep.engine_fingerprint
        if same_set and same_engine:
            baseline_info["compared"] = True
            baseline_info["started_at"] = base.get("started_at")
            regressions = compare_baseline(results, base, cfg.tolerances.model_dump())
        else:
            what = []
            if not same_set:
                what.append("anderer Testsatz")
            if not same_engine:
                what.append("andere Engine-Config")
            baseline_info["note"] = (
                f"{' und '.join(what)} als die Baseline: Baseline-Vergleich übersprungen, "
                "nur absolute Grenzen geprüft"
            )
            baseline_info["mismatch"] = True
    failed_recordings = [
        {"label": e["label"], "error": e["error"]} for e in rec_results if e["status"] == "failed"
    ]
    memory_failures = [
        {"label": e["label"], **e["memory"]}
        for e in rec_results
        if e.get("memory", {}).get("status") == "exceeded"
    ]
    if interrupted:
        status = "incomplete"
    elif limit_failures or regressions or failed_recordings or memory_failures:
        status = "failed"
    else:
        status = "passed"
    results["status"] = status
    results["baseline"] = baseline_info
    results["checks"] = {
        "limit_failures": limit_failures,
        "regressions": regressions,
        "failed_recordings": failed_recordings,
        "memory_failures": memory_failures,
    }
    return results
