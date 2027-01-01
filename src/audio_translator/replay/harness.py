"""Replay harness: runs a test set through the Session pipeline, one recording at a time."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import resource
import shutil
import signal
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import Any, TextIO

from audio_translator.clock import loop_factory
from audio_translator.config import parse_config
from audio_translator.errors import ConfigError
from audio_translator.logs import LOGGER_NAME, JsonFormatter, SessionLog
from audio_translator.replay import cloud, quality
from audio_translator.replay.evaluate import RecordingRun, evaluate
from audio_translator.replay.report import fmt, fmt_duration, render_report
from audio_translator.replay.runconfig import (
    PreparedRun,
    Recording,
    _slug,
    load_baseline,
    prepare_run,
)
from audio_translator.session import Session, prepare_session

EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_CONFIG = 2
EXIT_RUNTIME = 3
EXIT_BUDGET = 5
"""PROJ-6: the run would exceed the monthly cap of replay runs, or was not confirmed."""
EXIT_INCOMPLETE = 130
BASELINE_TARGET = "baseline-target.txt"
"""Where ``replay baseline`` writes to (the baseline file named in the run config)."""
MEMORY_SAMPLE_S = 10.0
"""Resident memory is sampled every 10 s of speaking time during a Session."""


def resident_mb() -> float:
    """Current resident memory of this process in MB (Linux /proc, else the peak)."""
    try:
        with open("/proc/self/statm", encoding="ascii") as fh:
            pages = int(fh.read().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE") / 1e6
    except (OSError, ValueError, IndexError):
        return peak_mb()


def peak_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1e6 if sys.platform == "darwin" else peak * 1024 / 1e6


def display_path(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


class Interrupts:
    """First Ctrl+C stops the running recording and skips the rest; a second one aborts."""

    def __init__(self) -> None:
        self.presses = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self._task: asyncio.Task[Any] | None = None
        self._previous: dict[int, Any] = {}

    @property
    def interrupted(self) -> bool:
        return self.presses > 0

    @property
    def aborted(self) -> bool:
        return self.presses > 1

    def press(self) -> None:
        self.presses += 1
        loop, stop, task = self._loop, self._stop, self._task
        if loop is None or loop.is_closed():
            return
        if self.presses == 1 and stop is not None:
            loop.call_soon_threadsafe(stop.set)
        elif task is not None:
            loop.call_soon_threadsafe(task.cancel)

    def _handler(self, _signum: int, _frame: FrameType | None) -> None:
        self.press()

    def install(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(ValueError):  # not in the main thread (tests)
                self._previous[sig] = signal.signal(sig, self._handler)

    def uninstall(self) -> None:
        for sig, previous in self._previous.items():
            signal.signal(sig, previous)
        self._previous.clear()

    def attach(self, stop: asyncio.Event) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop = stop
        self._task = asyncio.current_task()
        if self.presses:
            stop.set()

    def detach(self) -> None:
        self._loop = self._stop = self._task = None


async def _drive(
    session: Session, interrupts: Interrupts, memory: list[tuple[float, float]]
) -> Any:
    stop = asyncio.Event()
    interrupts.attach(stop)

    async def sample() -> None:
        while True:
            memory.append((session.clock.now(), resident_mb()))
            await asyncio.sleep(MEMORY_SAMPLE_S)

    sampler = asyncio.create_task(sample())
    try:
        return await session.run(stop)
    finally:
        sampler.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sampler
        interrupts.detach()


def _session_log() -> SessionLog:
    """Session events go to each Session's session.log; the console only gets warnings."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    console = logging.StreamHandler(sys.stderr)
    console.setLevel(logging.WARNING)
    console.setFormatter(JsonFormatter())
    logger.addHandler(console)
    return SessionLog(logger)


def run_recording(
    prep: PreparedRun, rec: Recording, run_dir: Path, interrupts: Interrupts
) -> RecordingRun:
    memory: list[tuple[float, float]] = []
    try:
        loaded = parse_config(rec.session_config, prep.engine_config_path)
        session = prepare_session(
            loaded,
            records_dir=run_dir / "recordings" / rec.label,
            simulated_clock=prep.simulated,
            log=_session_log(),
        )
    except ConfigError as exc:
        reason = "; ".join(f"{f}: {r}" for f, r in exc.issues)
        return RecordingRun(rec, "failed", error=f"Session konnte nicht starten: {reason}")
    with asyncio.Runner(loop_factory=loop_factory(prep.simulated)) as runner:
        outcome = runner.run(_drive(session, interrupts, memory))
    if outcome.status == "completed":
        status: Any = "ok"
    elif outcome.status == "error":
        status = "failed"
    else:
        status = "interrupted"
    return RecordingRun(
        rec, status, error=outcome.error, records_dir=outcome.records_dir, memory=memory
    )


def create_run_dir(prep: PreparedRun, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%d-%H%M%S")
    name = _slug(prep.config.name)
    for n in range(1, 1000):
        path = prep.runs_dir / (f"{stamp}-{name}" if n == 1 else f"{stamp}-{name}-{n}")
        try:
            path.mkdir(parents=True)
        except FileExistsError:
            continue
        except OSError as exc:
            raise ConfigError("runs_dir", f"cannot create {path}: {exc.strerror or exc}") from None
        return path
    raise ConfigError("runs_dir", "too many runs started at the same second")


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def execute(
    prep: PreparedRun,
    *,
    comet_scorer: quality.CometScorer | None = None,
    out: TextIO = sys.stdout,
    interrupts: Interrupts | None = None,
) -> tuple[int, Path]:
    """Run all recordings, write report and results. Returns (exit code, run folder)."""

    def say(text: str) -> None:
        print(text, file=out, flush=True)

    interrupts = interrupts or Interrupts()
    started = datetime.now(UTC)
    run_dir = create_run_dir(prep, datetime.now())
    say(f"Replay '{prep.config.name}': {len(prep.recordings)} Aufnahmen. Lauf-Ordner: {run_dir}")
    if prep.simulated:
        say("Modus: beschleunigt (simulierte Uhr, nur Fake-Engines)")
    else:
        say(
            f"Modus: Echtzeit ({prep.realtime_reason}). Erwartete Laufzeit: "
            f"{fmt_duration(prep.audio_total_s)} (Gesamtdauer des Audios im Testsatz)"
        )
    for warning in prep.warnings:
        say(f"Warnung: {warning}")
    t0 = time.monotonic()
    runs: list[RecordingRun] = []
    interrupts.install()
    try:
        for n, rec in enumerate(prep.recordings, start=1):
            if interrupts.interrupted:
                runs.append(RecordingRun(rec, "skipped"))
                continue
            say(
                f"[{n}/{len(prep.recordings)}] {rec.label} ({rec.source_language}->"
                f"{rec.target_language}, {fmt_duration(rec.duration_s)} Audio) ..."
            )
            result = run_recording(prep, rec, run_dir, interrupts)
            runs.append(result)
            if prep.cost_estimate is not None and result.records_dir is not None:
                spent = cloud.read_costs(result.records_dir)  # counted at once (AK-34)
                amount = float((spent or {}).get("estimated_total_eur") or 0.0)
                try:
                    cloud.ledger().add(f"{run_dir.name}/{rec.label}", amount)
                except OSError as exc:
                    say(f"Warnung: Ausgaben konnten nicht gespeichert werden: {exc}")
            detail = f": {result.error}" if result.error else ""
            say(f"    {result.status}{detail}")
        duration = time.monotonic() - t0
        results = evaluate(
            prep,
            runs,
            run_dir=run_dir,
            started_at=started.isoformat(timespec="seconds"),
            duration_s=duration,
            peak_memory_mb=peak_mb(),
            interrupted=interrupts.interrupted,
            comet_scorer=None if interrupts.aborted else comet_scorer,
            display=display_path,
        )
        report = render_report(results, prep.baseline)
        try:
            if prep.baseline_path is not None:
                (run_dir / BASELINE_TARGET).write_text(f"{prep.baseline_path}\n", "utf-8")
            _write_atomic(
                run_dir / "results.json", json.dumps(results, indent=2, ensure_ascii=False) + "\n"
            )
            _write_atomic(run_dir / "report.md", report)
        except OSError as exc:
            say(f"Fehler: Report konnte nicht geschrieben werden: {exc}")
            return EXIT_RUNTIME, run_dir
    finally:
        interrupts.uninstall()
    status = results["status"]
    text = {"passed": "bestanden", "failed": "nicht bestanden", "incomplete": "unvollständig"}
    say(f"Ergebnis: {text[status]}. Report: {run_dir / 'report.md'}")
    checks = results["checks"]
    for f in checks["limit_failures"]:
        say(
            f"  Grenze verfehlt: {f['scope']}: {f['metric']} {f['actual']} (Soll {f['op']} "
            f"{f['limit']})"
        )
    for g in checks["regressions"]:
        say(
            f"  Verschlechterung: {g['scope']}: {g['metric']} {g['actual']} "
            f"(Baseline {g['baseline']}, Toleranz {g['tolerance']})"
        )
    for f in checks["failed_recordings"]:
        say(f"  Aufnahme fehlgeschlagen: {f['label']}: {f['error']}")
    for m in checks["memory_failures"]:
        say(f"  Wachsender Speicher: {m['label']}: +{m['growth_pct']} %")
    if prep.baseline is not None and results["baseline"].get("mismatch"):
        say(f"  Warnung: {results['baseline']['note']}")
    if status == "incomplete":
        return EXIT_INCOMPLETE, run_dir
    return (EXIT_PASSED if status == "passed" else EXIT_FAILED), run_dir


def print_issues(title: str, exc: ConfigError, err: TextIO = sys.stderr) -> None:
    print(title, file=err)
    for field, reason in exc.issues:
        print(f"  - {field}: {reason}", file=err)


def run_command(
    config: Path,
    *,
    runs_dir: Path | None = None,
    baseline: Path | None = None,
    comet: bool | None = None,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
    loader: Callable[[], quality.CometScorer] | None = None,
    yes: bool = False,
    monthly_cap_eur: float | None = None,
    ask: Callable[[str], str] | None = None,
) -> int:
    """``audio-translator replay run``: check everything, then run (exit code)."""
    title = "Invalid replay run config, no recording was started:"
    try:
        prep = prepare_run(
            config,
            runs_dir=runs_dir,
            baseline=baseline,
            comet=comet,
            progress=lambda text: print(text, file=out, flush=True),
        )
    except ConfigError as exc:
        print_issues(title, exc, err)
        return EXIT_CONFIG
    if prep.cost_estimate is not None:
        code = confirm_costs(prep, yes=yes, cap=monthly_cap_eur, out=out, err=err, ask=ask)
        if code is not None:
            return code
    scorer: quality.CometScorer | None = None
    if prep.comet_needed:
        print(f"COMET: lade Modell {quality.COMET_MODEL} ...", file=out, flush=True)
        try:
            scorer = (loader or quality.COMET_LOADER)()
        except Exception as exc:
            print_issues(
                title,
                ConfigError("comet", f"cannot load {quality.COMET_MODEL}: {exc}"),
                err,
            )
            return EXIT_CONFIG
    try:
        code, _ = execute(prep, comet_scorer=scorer, out=out)
    except ConfigError as exc:
        print_issues(title, exc, err)
        return EXIT_CONFIG
    return code


def confirm_costs(
    prep: PreparedRun,
    *,
    yes: bool,
    cap: float | None,
    out: TextIO,
    err: TextIO,
    ask: Callable[[str], str] | None = None,
) -> int | None:
    """AK-32, AK-33: estimate, run time and this month's spending first; then confirmation.

    Returns an exit code to stop with, or None to start.
    """
    estimate = prep.cost_estimate
    assert estimate is not None
    cap = cap if cap is not None else prep.config.monthly_cap_eur
    path = cloud.spending_path()
    spent = cloud.ledger().spent()
    total = float(estimate["total_eur"])
    per = ", ".join(f"{k} {fmt(v, '€', 4)}" for k, v in estimate["stages_eur"].items())
    print(
        f"Cloud-Engines: geschätzte Kosten {fmt(total, '€', 4)} ({per}); erwartete Laufzeit "
        f"{fmt_duration(prep.audio_total_s)}.\n"
        f"Ausgaben für Replay-Läufe in diesem Monat bisher: {fmt(spent, '€', 4)} von "
        f"{fmt(cap, '€', 2)} ({path}).",
        file=out,
        flush=True,
    )
    if spent + total > cap:
        print(
            f"Nicht gestartet: Die Monatsgrenze für Replay-Läufe würde überschritten "
            f"(bisher {fmt(spent, '€', 4)} + Schätzung {fmt(total, '€', 4)} > Grenze "
            f"{fmt(cap, '€', 2 if cap >= 1 else 4)}). Grenze ändern: monthly_cap_eur in der "
            "Run-Config oder "
            "--monthly-cap.",
            file=err,
        )
        return EXIT_BUDGET
    if yes:
        return None
    if ask is None:
        if not sys.stdin.isatty():
            print(
                "Nicht gestartet: Bestätigung nötig (im Terminal starten oder --yes angeben).",
                file=err,
            )
            return EXIT_BUDGET
        ask = input
    try:
        answer = ask("Lauf starten? [j/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("j", "ja", "y", "yes"):
        print("Nicht gestartet.", file=err)
        return EXIT_BUDGET
    return None


def baseline_command(
    run_dir: Path,
    *,
    baseline: Path | None = None,
    out: TextIO = sys.stdout,
    err: TextIO = sys.stderr,
) -> int:
    """``audio-translator replay baseline``: make a complete, passed run the new baseline."""
    results_path = run_dir / "results.json"
    try:
        results = load_baseline(results_path, "run")
    except ConfigError as exc:
        print_issues("Cannot make this run the baseline:", exc, err)
        return EXIT_CONFIG
    if results is None:
        print(f"Cannot make this run the baseline: {results_path} not found", file=err)
        return EXIT_CONFIG
    status = results.get("status")
    if status == "incomplete":
        print(
            "Abgelehnt: Dieser Lauf ist unvollständig (abgebrochen) und kann nicht zur "
            "Baseline werden.",
            file=err,
        )
        return EXIT_FAILED
    if status != "passed":
        print(
            "Abgelehnt: Dieser Lauf ist nicht bestanden und kann nicht zur Baseline werden.",
            file=err,
        )
        return EXIT_FAILED
    target = baseline
    if target is None and (run_dir / BASELINE_TARGET).is_file():
        target = Path((run_dir / BASELINE_TARGET).read_text("utf-8").strip())
    if target is None:
        print(
            "Kein Ziel: Die Run-Config hat keine Baseline-Datei; bitte --baseline <datei> angeben.",
            file=err,
        )
        return EXIT_CONFIG
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        shutil.copyfile(results_path, tmp)
        os.replace(tmp, target)
    except OSError as exc:
        print(f"Baseline konnte nicht geschrieben werden: {exc}", file=err)
        return EXIT_RUNTIME
    print(f"Neue Baseline: {target} (aus {run_dir})", file=out)
    return EXIT_PASSED
