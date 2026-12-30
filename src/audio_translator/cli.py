"""Command line: ``audio-translator session --config <file>`` runs one Session."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from audio_translator.clock import loop_factory
from audio_translator.config import LoadedConfig, load_config
from audio_translator.errors import ConfigError
from audio_translator.logs import SessionLog, configure_logging
from audio_translator.session import Session, SessionOutcome, prepare_session

EXIT_OK = 0
EXIT_CONFIG = 2
EXIT_RUNTIME = 3
EXIT_DELIVERY = 4
"""Listener delivery cannot start (PROJ-4): nothing started, no Records."""


async def _run_with_signals(session: Session) -> SessionOutcome:
    """First Ctrl+C stops the Session gracefully, a second one aborts at once (EC-9)."""
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    main_task = asyncio.current_task()
    presses = 0

    def on_signal() -> None:
        nonlocal presses
        presses += 1
        if presses == 1:
            session.log.info("stop requested")
            stop.set()
        elif main_task is not None:
            main_task.cancel()

    signals = (signal.SIGINT, signal.SIGTERM)
    for sig in signals:
        loop.add_signal_handler(sig, on_signal)
    try:
        return await session.run(stop)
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


def run_session(
    config_path: Path,
    *,
    fast: bool = False,
    records_dir: Path | None = None,
    log_level: str = "INFO",
) -> int:
    logger = configure_logging(log_level)
    try:
        loaded = load_config(config_path)
    except ConfigError as exc:
        _print_config_error(exc)
        return EXIT_CONFIG
    simulated = fast or loaded.config.session.clock == "simulated"
    if loaded.config.listeners.enabled:
        with asyncio.Runner() as runner:
            return runner.run(_run_with_listeners(loaded, simulated, records_dir, logger))
    try:
        session = prepare_session(
            loaded, records_dir=records_dir, simulated_clock=simulated, log=SessionLog(logger)
        )
    except ConfigError as exc:
        _print_config_error(exc)
        return EXIT_CONFIG
    _print_started(session, simulated)
    with asyncio.Runner(loop_factory=loop_factory(simulated)) as runner:
        outcome = runner.run(_run_with_signals(session))
    return _print_outcome(outcome)


async def _run_with_listeners(
    loaded: LoadedConfig, simulated: bool, records_dir: Path | None, logger: logging.Logger
) -> int:
    """PROJ-4: checks, LiveKit and the Listener page first; the Records only after that."""
    from audio_translator.listeners.delivery import Delivery
    from audio_translator.listeners.preflight import DeliveryError, preflight

    log = SessionLog(logger)
    channel = loaded.config.session.target_language
    try:
        plan = await preflight(loaded, simulated=simulated)
        delivery = Delivery(plan, [channel], log)
        await delivery.connect()
    except DeliveryError as exc:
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
        )
    except ConfigError as exc:
        await delivery.abort()
        _print_config_error(exc)
        return EXIT_CONFIG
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
    outcome: SessionOutcome | None = None
    try:
        outcome = await _run_with_signals(session)
    finally:
        if outcome is None or outcome.status == "aborted":
            await delivery.abort()
        else:
            await delivery.finish()
    return _print_outcome(outcome)


def serve() -> None:
    import uvicorn

    uvicorn.run(
        "audio_translator.app:app",
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8000")),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="audio-translator")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="run the web application (default)")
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
    base = rsub.add_parser("baseline", help="make a complete, passed run the new baseline")
    base.add_argument("run_dir", type=Path, help="folder of the run")
    base.add_argument("--baseline", type=Path, help="baseline file (default: the run's)")
    gen = rsub.add_parser("generate", help="generate the long test talk")
    gen.add_argument("settings", type=Path, help="generator settings (YAML)")
    gen.add_argument("--direction", required=True, choices=["de-en", "en-de"])
    gen.add_argument("--out", type=Path, required=True, help="target folder")
    return parser


def replay_main(args: argparse.Namespace) -> int:
    from audio_translator.replay import harness

    if args.replay_command == "run":
        return harness.run_command(
            args.config, runs_dir=args.runs_dir, baseline=args.baseline, comet=args.comet
        )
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
            args.config, fast=args.fast, records_dir=args.records_dir, log_level=args.log_level
        )
    if args.command == "replay":
        return replay_main(args)
    if args.command == "loadtest":
        from audio_translator.listeners import loadtest

        return loadtest.main(args.url, args.listeners, args.duration, args.channel, args.json)
    serve()
    return EXIT_OK
