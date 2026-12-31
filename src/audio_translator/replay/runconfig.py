"""Run config of the replay harness (YAML) and its complete check before the first recording.

Paths in a run config are relative to the run config file. Every problem is collected and
reported with field and reason; nothing starts while there is one (AK-6).
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from audio_translator.config import (
    Language,
    LoadedConfig,
    load_yaml,
    parse_config,
    validation_issues,
)
from audio_translator.engines.registry import supports_simulated_clock
from audio_translator.errors import ConfigError
from audio_translator.replay.cloud import estimate_eur
from audio_translator.replay.generator import ensure_generated, load_settings
from audio_translator.session import build_session_parts


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReferencesSpec(_Model):
    transcript: Path | None = None
    translations: dict[str, Path] = Field(default_factory=dict)


class RecordingSpec(_Model):
    name: str | None = None
    source_language: Language | None = None
    target_language: Language | None = None
    audio: Path | None = None
    generated: Path | None = None
    """Generator settings of a generated talk (instead of ``audio``)."""
    script: Path | None = None
    references: ReferencesSpec = Field(default_factory=ReferencesSpec)
    input_loss_after_s: float | None = Field(default=None, gt=0)
    """Test aid: the input 'disappears' after this many seconds (Session ends with an error)."""

    @model_validator(mode="after")
    def _one_source(self) -> RecordingSpec:
        if (self.audio is None) == (self.generated is None):
            raise ValueError("give exactly one of 'audio' or 'generated'")
        return self


class TestsetSpec(_Model):
    name: str
    recordings: list[RecordingSpec] = Field(min_length=1)


class TargetSpec(_Model):
    median_s: float = Field(default=3.0, gt=0)
    p95_s: float = Field(default=5.0, gt=0)


class LimitsSpec(_Model):
    lag_median_s: float | None = Field(default=None, gt=0)
    lag_p95_s: float | None = Field(default=None, gt=0)
    failed_max_pct: float | None = Field(default=None, ge=0, le=100)
    passthrough_max_pct: float | None = Field(default=None, ge=0, le=100)
    """Share of the audio time in Passthrough (an outage may cut hardly any Segments)."""
    bleu_min: float | None = Field(default=None, ge=0)
    chrf_min: float | None = Field(default=None, ge=0)
    comet_min: float | None = None
    memory_growth_max_pct: float = Field(default=25.0, gt=0)


class TolerancesSpec(_Model):
    lag_s: float = Field(default=0.2, ge=0)
    """Lag median and p95 may be this much worse than the baseline."""
    bleu: float = Field(default=1.0, ge=0)
    chrf: float = Field(default=1.0, ge=0)
    comet: float = Field(default=0.01, ge=0)
    failed_pct: float = Field(default=1.0, ge=0)
    """Share of failed Segments may be this many percentage points higher."""


class RunConfig(_Model):
    name: str
    testset: TestsetSpec | Path
    engine_config: Path
    accelerated: bool = True
    target: TargetSpec = Field(default_factory=TargetSpec)
    limits: LimitsSpec = Field(default_factory=LimitsSpec)
    tolerances: TolerancesSpec = Field(default_factory=TolerancesSpec)
    baseline: Path | None = None
    comet: bool = False
    runs_dir: Path | None = None
    generated_dir: Path | None = None
    monthly_cap_eur: float = Field(default=50.0, gt=0)
    """Replay runs with cloud engines: spending limit per month on this machine (AK-33)."""


@dataclass
class Recording:
    """One recording of the test set, checked and ready to run."""

    index: int
    name: str
    source_language: str
    target_language: str
    audio: Path
    script: Path | None
    transcript_ref: list[str] | None
    translation_ref: list[str] | None
    session_config: dict[str, Any]
    duration_s: float
    sections: list[tuple[str, float, float]] = field(default_factory=list)
    fingerprint: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.index:02d}-{_slug(self.name)}"


@dataclass
class PreparedRun:
    config: RunConfig
    path: Path
    testset_name: str
    recordings: list[Recording]
    engine_config_path: Path
    engine_fingerprint: str
    testset_fingerprint: str
    simulated: bool
    realtime_reason: str | None
    runs_dir: Path
    baseline_path: Path | None
    baseline: dict[str, Any] | None
    comet_needed: bool
    warnings: list[str] = field(default_factory=list)
    cost_estimate: dict[str, Any] | None = None
    """Estimated costs of the cloud engines (PROJ-6, AK-32); None without cloud engines."""

    @property
    def audio_total_s(self) -> float:
        return sum(r.duration_s for r in self.recordings)


def _slug(text: str) -> str:
    out = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in text)
    return out.strip("-") or "recording"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def _canonical_hash(data: Any) -> str:
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def default_data_dir() -> Path:
    env = os.environ.get("AT_DATA_DIR")
    return Path(env) if env else Path("data")


def read_reference(path: Path, field_name: str) -> tuple[list[str] | None, str | None]:
    """Lines of a reference text (empty lines dropped); None + warning when empty (EC-3)."""
    if not path.is_file():
        raise ConfigError(field_name, f"file not found: {path}")
    try:
        text = path.read_text("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(field_name, f"cannot read {path}: {exc}") from None
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    if not lines:
        return None, f"{field_name}: reference {path.name} is empty, treated as no reference"
    return lines, None


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as reader:
            return reader.getnframes() / float(reader.getframerate())
    except (OSError, EOFError, wave.Error):
        return 0.0  # the Session check reports the real problem


def load_baseline(path: Path, field_name: str = "baseline") -> dict[str, Any] | None:
    """Read a baseline file; None if it does not exist yet (EC-6). Broken → ConfigError."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ConfigError(field_name, f"{path}: not a readable results file: {exc}") from None
    if not (
        isinstance(data, dict)
        and isinstance(data.get("total"), dict)
        and isinstance(data.get("recordings"), list)
        and isinstance(data.get("testset"), dict)
        and isinstance(data.get("engine_config"), dict)
    ):
        raise ConfigError(field_name, f"{path}: not a results file of the replay harness")
    return data


def _check_runs_dir(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ConfigError("runs_dir", f"cannot create {path}: {exc.strerror or exc}") from None
    if not os.access(path, os.W_OK | os.X_OK):
        raise ConfigError("runs_dir", f"{path} is not writable")


_ENGINE_STAGES = ("vad", "recognition", "translation", "synthesis", "channel")
_ENGINE_DEFAULTS = {"vad": "fake", "channel": "cascade"}


def _engine_name(data: dict[str, Any], stage: str) -> str | None:
    engines = data.get("engines")
    if not isinstance(engines, dict):
        return None
    choice = engines.get(stage)
    if choice is None:
        return _ENGINE_DEFAULTS.get(stage)
    if isinstance(choice, dict) and isinstance(choice.get("engine"), str):
        return str(choice["engine"])
    return None


def _session_dict(
    engine: dict[str, Any],
    rec: RecordingSpec,
    source: str,
    target: str,
    audio: Path,
    script: Path | None,
) -> dict[str, Any]:
    data = copy.deepcopy(engine)
    session = data.get("session")
    session = dict(session) if isinstance(session, dict) else {}
    session["source_language"] = source
    session["target_language"] = target
    session.pop("clock", None)
    data["session"] = session
    if rec.input_loss_after_s is not None:
        data["input"] = {
            "type": "simulated_device",
            "path": str(audio),
            "disconnect_after_s": rec.input_loss_after_s,
        }
    else:
        data["input"] = {"type": "file", "path": str(audio)}
    data["output"] = {"speaker": None}
    data.pop("records", None)
    engines = data.get("engines")
    if script is not None and isinstance(engines, dict):
        recognition = engines.get("recognition")
        if isinstance(recognition, dict) and recognition.get("engine") == "fake":
            engines["recognition"] = {**recognition, "script": str(script)}
    return data


def _engine_fingerprint_data(engine: dict[str, Any]) -> dict[str, Any]:
    data = copy.deepcopy(engine)
    data.pop("input", None)
    data.pop("records", None)
    data.pop("output", None)
    session = data.get("session")
    if isinstance(session, dict):
        for key in ("source_language", "target_language", "clock"):
            session.pop(key, None)
    engines = data.get("engines")
    if isinstance(engines, dict):
        recognition = engines.get("recognition")
        if isinstance(recognition, dict):
            recognition.pop("script", None)
    return data


def load_run_config(path: Path) -> RunConfig:
    data = load_yaml(path, "run config")
    if not isinstance(data, dict):
        raise ConfigError("(root)", "the run config must be a YAML mapping")
    try:
        return RunConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError.many(validation_issues(exc)) from None


def prepare_run(
    path: Path,
    *,
    runs_dir: Path | None = None,
    baseline: Path | None = None,
    comet: bool | None = None,
    progress: Any = None,
) -> PreparedRun:
    """Load and check everything; raise one ConfigError listing every problem."""
    path = path.resolve()
    cfg = load_run_config(path)
    if comet is not None:
        cfg.comet = comet
    base = path.parent

    def resolve(p: Path) -> Path:
        p = p.expanduser()
        return (p if p.is_absolute() else base / p).resolve()

    issues: list[tuple[str, str]] = []
    warnings: list[str] = []

    # test set (inline or a separate file)
    testset_field = "testset"
    testset_base = base
    testset: TestsetSpec | None = None
    if isinstance(cfg.testset, Path):
        ts_path = resolve(cfg.testset)
        testset_base = ts_path.parent
        try:
            raw = load_yaml(ts_path, "testset")
            testset = TestsetSpec.model_validate(raw)
        except ConfigError as exc:
            issues.extend(exc.issues)
        except ValidationError as exc:
            issues.extend((f"testset ({ts_path.name}).{f}", r) for f, r in validation_issues(exc))
    else:
        testset = cfg.testset

    def ts_resolve(p: Path) -> Path:
        p = p.expanduser()
        return (p if p.is_absolute() else testset_base / p).resolve()

    # engine config
    engine_path = resolve(cfg.engine_config)
    engine: dict[str, Any] | None = None
    try:
        raw_engine = load_yaml(engine_path, "engine_config")
        if not isinstance(raw_engine, dict):
            raise ConfigError("engine_config", f"{engine_path}: must be a YAML mapping")
        engine = raw_engine
    except ConfigError as exc:
        issues.extend(exc.issues)

    simulated = cfg.accelerated
    realtime_reason: str | None = None if cfg.accelerated else "accelerated: false"
    if engine is not None and cfg.accelerated:
        for stage in _ENGINE_STAGES:
            name = _engine_name(engine, stage)
            if name is not None and not supports_simulated_clock(stage, name):
                simulated = False
                realtime_reason = f"engine '{name}' ({stage}) needs real time"
                break

    generated_dir = resolve(cfg.generated_dir) if cfg.generated_dir else None
    if generated_dir is None:
        generated_dir = (default_data_dir() / "generated").resolve()

    recordings: list[Recording] = []
    seen_issue: set[tuple[str, str]] = set()
    if testset is not None and engine is not None:
        recognition_name = _engine_name(engine, "recognition")
        for i, rec in enumerate(testset.recordings, start=1):
            where = f"{testset_field}.recordings[{i}]"
            rec_issues: list[tuple[str, str]] = []
            source = rec.source_language or _lang(engine, "source_language")
            target = rec.target_language or _lang(engine, "target_language")
            if source is None:
                rec_issues.append((f"{where}.source_language", "missing (recording or engine)"))
            if target is None:
                rec_issues.append((f"{where}.target_language", "missing (recording or engine)"))
            name = rec.name or (
                rec.audio.parent.name if rec.audio is not None else f"recording-{i}"
            )
            where = f"{where} '{name}'"
            sections: list[tuple[str, float, float]] = []
            audio: Path | None = None
            script: Path | None = None
            transcript: list[str] | None = None
            translation: list[str] | None = None
            rec_warnings: list[str] = []
            fingerprint: dict[str, Any] = {"name": name, "source": source, "target": target}
            if rec.generated is not None and source and target:
                if source == target:
                    rec_issues.append((f"{where}.target_language", "must differ from source"))
                else:
                    try:
                        settings_path = ts_resolve(rec.generated)
                        settings = load_settings(settings_path, f"{where}.generated")
                        if progress:
                            progress(f"Langer Testvortrag {source}->{target}: wird bereitgestellt")
                        talk = ensure_generated(settings, source, target, generated_dir)
                    except ConfigError as exc:
                        rec_issues.extend(exc.issues)
                    except OSError as exc:
                        rec_issues.append(
                            (f"{where}.generated", f"cannot write {generated_dir}: {exc}")
                        )
                    else:
                        audio, script, sections = talk.audio, talk.script, talk.sections
                        transcript, _ = read_reference(talk.transcript, f"{where}.generated")
                        translation, _ = read_reference(
                            talk.translation(target), f"{where}.generated"
                        )
                        fingerprint["generated"] = settings.key()
                        if rec.script is not None or rec.references != ReferencesSpec():
                            rec_warnings.append(
                                f"{where}: generated talk brings its own script and references; "
                                "'script'/'references' are ignored"
                            )
            elif rec.audio is not None:
                audio = ts_resolve(rec.audio)
                if not audio.is_file():
                    rec_issues.append((f"{where}.audio", f"file not found: {audio}"))
                else:
                    fingerprint["audio"] = _sha256(audio)
                if rec.script is not None:
                    script = ts_resolve(rec.script)
                    if not script.is_file():
                        rec_issues.append((f"{where}.script", f"file not found: {script}"))
                    else:
                        fingerprint["script"] = _sha256(script)
                refs = rec.references
                if refs.transcript is not None:
                    p = ts_resolve(refs.transcript)
                    try:
                        transcript, warn = read_reference(p, f"{where}.references.transcript")
                        fingerprint["transcript"] = _sha256(p)
                        if warn:
                            rec_warnings.append(warn)
                    except ConfigError as exc:
                        rec_issues.extend(exc.issues)
                for lang, ref_path in refs.translations.items():
                    p = ts_resolve(ref_path)
                    fld = f"{where}.references.translations.{lang}"
                    try:
                        lines, warn = read_reference(p, fld)
                    except ConfigError as exc:
                        rec_issues.extend(exc.issues)
                        continue
                    if lang != target:
                        rec_warnings.append(
                            f"{fld}: reference for '{lang}', but the Language Channel is "
                            f"'{target}': ignored (EC-4)"
                        )
                        continue
                    fingerprint["translation"] = _sha256(p)
                    if warn:
                        rec_warnings.append(warn)
                    translation = lines
            if script is None and recognition_name == "fake" and rec.generated is None:
                rec_issues.append(
                    (
                        f"{where}.script",
                        "missing: the engine config uses the fake recognition, which needs "
                        "a script for this recording",
                    )
                )
            if cfg.comet and translation is not None:
                if transcript is None:
                    rec_issues.append(
                        (
                            f"{where}.references.transcript",
                            "COMET needs the reference transcript as source text",
                        )
                    )
                elif len(transcript) != len(translation):
                    rec_issues.append(
                        (
                            f"{where}.references",
                            f"COMET needs one translation line per transcript line "
                            f"({len(transcript)} vs {len(translation)})",
                        )
                    )
            session_data: dict[str, Any] = {}
            duration = 0.0
            if not rec_issues and audio is not None and source and target:
                session_data = _session_dict(engine, rec, source, target, audio, script)
                try:
                    loaded = parse_config(session_data, engine_path)
                    _check_session(loaded, simulated)
                except ConfigError as exc:
                    for fld, reason in exc.issues:
                        fld = "audio" if fld == "input.path" else fld
                        prefix = where if fld == "audio" else f"{where}: engine_config"
                        rec_issues.append((f"{prefix}.{fld}", reason))
                duration = _wav_duration(audio)
            for issue in rec_issues:
                if issue not in seen_issue:
                    seen_issue.add(issue)
                    issues.append(issue)
            warnings.extend(rec_warnings)
            if audio is not None and source and target:
                recordings.append(
                    Recording(
                        index=i,
                        name=name,
                        source_language=source,
                        target_language=target,
                        audio=audio,
                        script=script,
                        transcript_ref=transcript,
                        translation_ref=translation,
                        session_config=session_data,
                        duration_s=duration,
                        sections=sections,
                        fingerprint=fingerprint,
                        warnings=rec_warnings,
                    )
                )

    # baseline
    baseline_path = (
        baseline.resolve() if baseline else (resolve(cfg.baseline) if cfg.baseline else None)
    )
    baseline_data: dict[str, Any] | None = None
    if baseline_path is not None:
        try:
            baseline_data = load_baseline(baseline_path)
        except ConfigError as exc:
            issues.extend(exc.issues)

    runs = (
        runs_dir.resolve()
        if runs_dir
        else (resolve(cfg.runs_dir) if cfg.runs_dir else (default_data_dir() / "replay").resolve())
    )
    try:
        _check_runs_dir(runs)
    except ConfigError as exc:
        issues.extend(exc.issues)

    if issues:
        raise ConfigError.many(issues)
    assert testset is not None and engine is not None
    engine_fp = _canonical_hash(
        {"engine": _engine_fingerprint_data(engine), "clock": "sim" if simulated else "real"}
    )
    testset_fp = _canonical_hash([r.fingerprint for r in recordings])
    return PreparedRun(
        config=cfg,
        path=path,
        testset_name=testset.name,
        recordings=recordings,
        engine_config_path=engine_path,
        engine_fingerprint=engine_fp,
        testset_fingerprint=testset_fp,
        simulated=simulated,
        realtime_reason=realtime_reason,
        runs_dir=runs,
        baseline_path=baseline_path,
        baseline=baseline_data,
        comet_needed=cfg.comet and any(r.translation_ref for r in recordings),
        warnings=warnings,
        cost_estimate=estimate_eur(engine, sum(r.duration_s for r in recordings)),
    )


def _lang(engine: dict[str, Any], key: str) -> str | None:
    session = engine.get("session")
    if isinstance(session, dict) and isinstance(session.get(key), str):
        return str(session[key])
    return None


def _check_session(loaded: LoadedConfig, simulated: bool) -> None:
    """Build input and engines like a real Session would (then drop them)."""
    build_session_parts(loaded, simulated_clock=simulated)
