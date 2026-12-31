"""Command line: ``audio-translator session --config <file>`` runs one Session."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import signal
import subprocess
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from audio_translator.clock import loop_factory
from audio_translator.config import LoadedConfig, load_config
from audio_translator.errors import ConfigError
from audio_translator.logs import SessionLog, configure_logging
from audio_translator.session import (
    Session,
    SessionOutcome,
    SessionParts,
    build_session_parts,
    close_engines,
    prepare_session,
)

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_RUNTIME = 3
EXIT_DELIVERY = 4
"""Listener delivery cannot start (PROJ-4): nothing started, no Records."""
EXIT_CLOUD_SETUP = 5
"""A cloud service is not set up correctly (key, credit, model, voice; PROJ-6): no Records."""
EXIT_CLOUD_OFFLINE = 6
"""A cloud service cannot be reached (PROJ-6): no Records (see --original-if-offline)."""


DUPLICATE_SIGNAL_S = 1.0
"""``uv run`` forwards the terminal's Ctrl+C to its child about 0.2 s later (B-1)."""


def _parent_is_uv() -> bool:
    """True if this process was started by ``uv run``, which forwards every SIGINT once more."""
    ppid = os.getppid()
    try:
        name = Path(f"/proc/{ppid}/comm").read_text().strip()
    except OSError:
        try:
            name = subprocess.run(
                ["ps", "-o", "comm=", "-p", str(ppid)],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return False
    return Path(name).name == "uv"


async def _run_with_signals(
    session: Session,
    shutdown: Callable[[SessionOutcome | None], Awaitable[None]] | None = None,
) -> SessionOutcome:
    """First Ctrl+C stops the Session gracefully, a second one aborts at once (EC-9).

    The handlers stay in place until ``shutdown`` (e.g. ending the Listener delivery) is
    done, so a Ctrl+C during the shutdown never surfaces as a ``KeyboardInterrupt``. When
    started through ``uv run``, the copy of the first Ctrl+C that uv forwards shortly after
    is not counted as a second press.
    """
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    main_task = asyncio.current_task()
    forwarded_by_uv = _parent_is_uv()
    first_at: float | None = None

    def on_signal() -> None:
        nonlocal first_at
        now = loop.time()
        if first_at is None:
            first_at = now
            session.log.info("stop requested")
            stop.set()
        elif forwarded_by_uv and now - first_at < DUPLICATE_SIGNAL_S:
            return
        elif main_task is not None:
            main_task.cancel()

    signals = (signal.SIGINT, signal.SIGTERM)
    for sig in signals:
        loop.add_signal_handler(sig, on_signal)
    outcome: SessionOutcome | None = None
    try:
        outcome = await session.run(stop)
        return outcome
    finally:
        try:
            if shutdown is not None:
                await shutdown(outcome)
        finally:
            for sig in signals:
                loop.remove_signal_handler(sig)


def _print_outcome(outcome: SessionOutcome) -> int:
    summary = (
        f"Session {outcome.session_id} {outcome.status}: {outcome.segments} Segments "
        f"({outcome.ok} spoken, {outcome.failed} failed, {outcome.passthrough} passthrough). "
        f"Passthrough periods: {outcome.passthrough_periods} "
        f"({outcome.passthrough_total_s:.1f} s). Records: {outcome.records_dir}"
    )
    print(summary, flush=True)
    if outcome.error:
        print(f"Error: {outcome.error}", file=sys.stderr)
    return outcome.exit_code


def _print_config_error(exc: ConfigError) -> None:
    print("Invalid session config, the Session was not started:", file=sys.stderr)
    for field, reason in exc.issues:
        print(f"  - {field}: {reason}", file=sys.stderr)


def _print_started(session: Session, simulated: bool) -> None:
    print(
        f"Session {session.session_id} started "
        f"({'simulated clock' if simulated else 'real time'}). Records: {session.records.path}",
        flush=True,
    )


def _check_cloud(
    runner: asyncio.Runner, parts: SessionParts, original_if_offline: bool
) -> tuple[int | None, tuple[str, str] | None]:
    """PROJ-6, AK-20: the start check. Returns (exit code to end with, or None; cause of a
    start with the original audio)."""
    from audio_translator.engines.check import check_engines

    print("Checking the cloud services ...", flush=True)
    result = runner.run(check_engines(parts.stages))
    if result.ok:
        return None, None
    for stage, problem in result.problems:
        print(f"  - {problem.service} ({stage}): {problem.cause}", file=sys.stderr)
        print(f"    {problem.remedy}", file=sys.stderr)
    if result.setup:
        print("The Session was not started (no records).", file=sys.stderr)
        runner.run(close_engines(list(parts.stages.values())))
        return EXIT_CLOUD_SETUP, None
    if not original_if_offline:
        print(
            "The Session was not started (no records). Try again, or start with the "
            "original audio: --original-if-offline",
            file=sys.stderr,
        )
        runner.run(close_engines(list(parts.stages.values())))
        return EXIT_CLOUD_OFFLINE, None
    stage, first = result.first()
    print(
        f"Starting with the original audio ({first.cause}); the translation follows as soon "
        "as the service answers.",
        file=sys.stderr,
    )
    return None, (stage, first.cause)


def run_session(
    config_path: Path,
    *,
    fast: bool = False,
    records_dir: Path | None = None,
    log_level: str = "INFO",
    original_if_offline: bool = False,
) -> int:
    logger = configure_logging(log_level)
    try:
        loaded = load_config(config_path)
    except ConfigError as exc:
        _print_config_error(exc)
        return EXIT_CONFIG
    simulated = fast or loaded.config.session.clock == "simulated"
    listeners = loaded.config.listeners.enabled
    with asyncio.Runner(loop_factory=loop_factory(simulated and not listeners)) as runner:
        try:
            parts = build_session_parts(
                loaded, simulated_clock=simulated and not listeners, log=SessionLog(logger)
            )
        except ConfigError as exc:
            _print_config_error(exc)
            return EXIT_CONFIG
        offline: tuple[str, str] | None = None
        if parts.cloud and simulated:
            # Cloud services answer in real time: a simulated clock would time them out.
            print(
                "Cloud engines (Mistral) run in real time only: start without --fast and "
                "with session.clock: realtime.",
                file=sys.stderr,
            )
            runner.run(close_engines(list(parts.stages.values())))
            return EXIT_CONFIG
        if parts.cloud:
            code, offline = _check_cloud(runner, parts, original_if_offline)
            if code is not None:
                return code
        if listeners:
            return runner.run(
                _run_with_listeners(loaded, simulated, records_dir, logger, parts, offline)
            )
        try:
            session = prepare_session(
                loaded,
                records_dir=records_dir,
                simulated_clock=simulated,
                log=parts.log,
                parts=parts,
            )
        except ConfigError as exc:
            runner.run(close_engines(list(parts.stages.values())))
            _print_config_error(exc)
            return EXIT_CONFIG
        if offline is not None:
            session.start_in_passthrough(*offline)
        _print_started(session, simulated)
        outcome = runner.run(_run_with_signals(session))
    return _print_outcome(outcome)


async def _run_with_listeners(
    loaded: LoadedConfig,
    simulated: bool,
    records_dir: Path | None,
    logger: logging.Logger,
    parts: SessionParts | None = None,
    offline: tuple[str, str] | None = None,
) -> int:
    """PROJ-4: checks, LiveKit and the Listener page first; the Records only after that."""
    from audio_translator.listeners.delivery import Delivery
    from audio_translator.listeners.preflight import DeliveryError, preflight

    log = parts.log if parts is not None else SessionLog(logger)
    channel = loaded.config.session.target_language
    try:
        plan = await preflight(loaded, simulated=simulated)
        delivery = Delivery(plan, [channel], log)
        await delivery.connect()
    except DeliveryError as exc:
        if parts is not None:
            await close_engines(list(parts.stages.values()))
        print(
            f"Listener delivery cannot start, the Session was not started: {exc}",
            file=sys.stderr,
        )
        return EXIT_DELIVERY
    try:
        session = prepare_session(
            loaded,
            records_dir=records_dir,
            simulated_clock=False,
            log=log,
            extra_sinks=[delivery.sink(channel)],
            parts=parts,
        )
    except ConfigError as exc:
        await delivery.abort()
        _print_config_error(exc)
        return EXIT_CONFIG
    if offline is not None:
        session.start_in_passthrough(*offline)
    delivery.publisher.now = session.clock.now
    session.on_passthrough = lambda on: delivery.publisher.set_channel_state(channel, on)
    try:
        await delivery.serve(session.session_id)
    except DeliveryError as exc:
        await delivery.abort()
        print(f"Listener delivery cannot start: {exc}", file=sys.stderr)
        return EXIT_DELIVERY
    _print_started(session, simulated=False)
    print(delivery.describe(), flush=True)

    async def end_delivery(outcome: SessionOutcome | None) -> None:
        if outcome is None or outcome.status == "aborted":
            await delivery.abort()
            return
        try:
            await delivery.finish()
        except asyncio.CancelledError:  # a deliberate second Ctrl+C during the shutdown
            await delivery.abort()
            raise

    outcome = await _run_with_signals(session, end_delivery)
    return _print_outcome(outcome)


def serve() -> int:
    """The web app with the Operator view (PROJ-5)."""
    from audio_translator.control.server import serve as serve_app

    return serve_app()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="audio-translator")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser(
        "serve", help="run the web app: Listener page, QR page and Operator view (default)"
    )
    session = sub.add_parser("session", help="run one Session from a Session config")
    session.add_argument(
        "--config",
        type=Path,
        default=Path(os.environ["AT_CONFIG"]) if os.environ.get("AT_CONFIG") else None,
        help="Session config (YAML); default: $AT_CONFIG",
    )
    session.add_argument(
        "--fast",
        action="store_true",
        help="accelerated mode: simulated clock, runs faster than real time",
    )
    session.add_argument(
        "--records-dir",
        type=Path,
        help="folder for the Session records (default: records.dir, $AT_DATA_DIR/sessions "
        "or ./data/sessions)",
    )
    session.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING"])
    session.add_argument(
        "--original-if-offline",
        action="store_true",
        help="cloud engines: if the service cannot be reached, start with the original audio "
        "(the translation follows by itself)",
    )

    load = sub.add_parser(
        "loadtest",
        help="simulated Listeners on a running Session: connected, failed, audio loss",
    )
    load.add_argument(
        "--url",
        default="http://localhost:8000/",
        help="address of the Listener page (as printed by the session command)",
    )
    load.add_argument("--listeners", type=int, default=200, help="simulated Listeners (200)")
    load.add_argument("--duration", type=float, default=300.0, help="seconds (default 300)")
    load.add_argument("--channel", help="Language Channel (default: the first)")
    load.add_argument("--json", action="store_true", help="also print the result as JSON")

    replay = sub.add_parser("replay", help="replay harness: test set → Lag and quality report")
    rsub = replay.add_subparsers(dest="replay_command", required=True)
    run = rsub.add_parser("run", help="run a test set (run config) and write the report")
    run.add_argument("config", type=Path, help="run config (YAML)")
    run.add_argument("--runs-dir", type=Path, help="folder for the run (default: runs_dir)")
    run.add_argument("--baseline", type=Path, help="baseline file (default: baseline)")
    run.add_argument(
        "--comet",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="measure COMET (needs: uv sync --extra comet); default: comet in the run config",
    )
    run.add_argument(
        "--yes", action="store_true", help="cloud engines: start without asking (costs!)"
    )
    run.add_argument(
        "--monthly-cap",
        type=float,
        help="cloud engines: monthly cap of replay runs in € (default: monthly_cap_eur, 50)",
    )
    prep = rsub.add_parser("prepare", help="download a test set with real recordings (PROJ-6)")
    prep.add_argument("testset", choices=["fleurs", "euclid"])
    prep.add_argument(
        "--dir", type=Path, help="target folder (default: $AT_DATA_DIR/datasets or data/datasets)"
    )
    prep.add_argument(
        "--check", action="store_true", help="only check an existing download for completeness"
    )
    base = rsub.add_parser("baseline", help="make a complete, passed run the new baseline")
    base.add_argument("run_dir", type=Path, help="folder of the run")
    base.add_argument("--baseline", type=Path, help="baseline file (default: the run's)")
    gen = rsub.add_parser("generate", help="generate the long test talk")
    gen.add_argument("settings", type=Path, help="generator settings (YAML)")
    gen.add_argument("--direction", required=True, choices=["de-en", "en-de"])
    gen.add_argument("--out", type=Path, required=True, help="target folder")
    sim = sub.add_parser(
        "mistral-sim", help="simulated Mistral service for tests and development (no key)"
    )
    sim.add_argument("--port", type=int, default=8790)
    sim.add_argument("--control-port", type=int, default=8791)
    sim.add_argument(
        "--script",
        action="append",
        default=[],
        metavar="LANG=PATH",
        help="words for recordings of this language (fake recognition script), e.g. "
        "de=samples/demo-de/script.yaml",
    )
    sim.add_argument(
        "--track",
        action="append",
        default=[],
        metavar="LANG=AUDIO,SCRIPT",
        help="a recording the service recognizes (found by its audio), e.g. "
        "en=samples/mistral-en/speech-en.wav,samples/mistral-en/script.yaml; the samples of "
        "the repository are known anyway",
    )
    sim.add_argument("--wordlist", type=Path, help="word list for translations")
    return parser


def sim_main(args: argparse.Namespace) -> int:
    from audio_translator.mistral_sim import serve_forever

    scripts: dict[str, Path] = {}
    for item in args.script:
        lang, sep, path = item.partition("=")
        if not sep:
            print(f"--script: expected LANG=PATH, got {item!r}", file=sys.stderr)
            return EXIT_CONFIG
        scripts[lang] = Path(path)
    tracks: list[tuple[str | None, Path, Path]] = []
    for item in args.track:
        lang, sep, rest = item.partition("=")
        audio, comma, script = rest.partition(",")
        if not sep or not comma:
            print(f"--track: expected LANG=AUDIO,SCRIPT, got {item!r}", file=sys.stderr)
            return EXIT_CONFIG
        tracks.append((lang, Path(audio), Path(script)))
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve_forever(args.port, args.control_port, scripts, args.wordlist, tracks))
    return EXIT_OK


def replay_main(args: argparse.Namespace) -> int:
    from audio_translator.replay import harness

    if args.replay_command == "run":
        return harness.run_command(
            args.config,
            runs_dir=args.runs_dir,
            baseline=args.baseline,
            comet=args.comet,
            yes=args.yes,
            monthly_cap_eur=args.monthly_cap,
        )
    if args.replay_command == "prepare":
        from audio_translator.replay import datasets

        return datasets.main(args.testset, args.dir, check_only=args.check)
    if args.replay_command == "baseline":
        return harness.baseline_command(args.run_dir, baseline=args.baseline)
    from audio_translator.replay.generator import generate, load_settings

    try:
        settings = load_settings(args.settings, "settings")
    except ConfigError as exc:
        harness.print_issues("Invalid generator settings:", exc)
        return EXIT_CONFIG
    source, target = args.direction.split("-")
    talk = generate(settings, source, target, args.out)
    print(f"{talk.folder}: {talk.duration_s:.0f} s, {len(talk.sections)} sections")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "session":
        if args.config is None:
            print(
                "Invalid session config: config: no --config given and $AT_CONFIG not set",
                file=sys.stderr,
            )
            return EXIT_CONFIG
        return run_session(
            args.config,
            fast=args.fast,
            records_dir=args.records_dir,
            log_level=args.log_level,
            original_if_offline=args.original_if_offline,
        )
    if args.command == "mistral-sim":
        return sim_main(args)
    if args.command == "replay":
        return replay_main(args)
    if args.command == "loadtest":
        from audio_translator.listeners import loadtest

        return loadtest.main(args.url, args.listeners, args.duration, args.channel, args.json)
    return serve()
