"""One Session at a time, started and stopped from the Operator view (PROJ-5).

The controller lives as long as the web app. It keeps the Operator's selection (config,
input, Source Language) for all views, starts a Session as a task in the app's event loop
(it keeps running without any browser, AK-3), watches its health and keeps a summary after
the end (AK-28). It also tells the Listener pages whether a Session is waiting, running or
ended (AK-44 to AK-47).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from audio_translator.config import DeviceInput, LoadedConfig, SimulatedDeviceInput
from audio_translator.control.configs import ConfigEntry, list_configs, read_entry
from audio_translator.control.health import (
    STAGES,
    DeliveryMonitor,
    InputHealth,
    StageHealth,
    lag_stats,
)
from audio_translator.control.preview import LevelPreview, PreviewTarget
from audio_translator.control.settings import AppSettings
from audio_translator.devices import device_connected, list_input_devices, simulated_devices_path
from audio_translator.engines.check import CheckResult, check_engines
from audio_translator.errors import ConfigError
from audio_translator.listeners.network import Candidate
from audio_translator.listeners.preflight import (
    DeliveryError,
    check_livekit,
    livekit_settings,
    public_url,
    resolve_address,
)
from audio_translator.listeners.publisher import LiveKitSink, Publisher
from audio_translator.listeners.web import ListenerInfo, ListenerState, QrTarget
from audio_translator.logs import SessionLog
from audio_translator.replay.stats import percentile
from audio_translator.session import (
    Session,
    SessionOutcome,
    SessionParts,
    build_session_parts,
    close_engines,
    prepare_session,
)

Phase = Literal["idle", "starting", "running", "stopping", "ended"]
CONFIG_INPUT = "config"
"""Input choice: the input named in the config itself."""
START_TIMEOUT_S = 10.0


class ControlError(Exception):
    """A request that cannot be done now; the message is for the Operator."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class StartError:
    message: str
    issues: list[tuple[str, str]] = field(default_factory=list)
    problems: list[dict[str, Any]] = field(default_factory=list)
    """Services that are not ready (PROJ-6): service, cause, remedy, kind."""
    offline: bool = False
    """Only unreachable services: "Try again" and "Start with original audio" (AK-17)."""

    def as_dict(self) -> dict[str, Any]:
        return {
            "message": self.message,
            "issues": [{"field": f, "reason": r} for f, r in self.issues],
            "problems": list(self.problems),
            "offline": self.offline,
        }


@dataclass
class Selection:
    config_id: str | None = None
    input: str = CONFIG_INPUT
    language: str | None = None


@dataclass
class Running:
    """Everything about the current Session."""

    session: Session
    entry: ConfigEntry
    input_label: str
    stop: asyncio.Event
    started_mono: float
    stages: dict[str, StageHealth]
    input: InputHealth
    publisher: Publisher | None
    monitor: DeliveryMonitor | None
    task: asyncio.Task[None] | None = None
    ended_mono: float | None = None


class Controller:
    def __init__(self, settings: AppSettings, logger: logging.Logger | None = None) -> None:
        self.settings = settings
        self.logger = logger or logging.getLogger("audio_translator.session")
        self.log = SessionLog(self.logger)
        self.phase: Phase = "idle"
        self.selection = Selection()
        self.current: Running | None = None
        self.summary: dict[str, Any] | None = None
        self.start_error: StartError | None = None
        self.checking = False
        """The start check of the cloud services runs (PROJ-6, AK-15)."""
        self._offline: tuple[str, str] | None = None
        """(stage, cause) of the last start check that found no connection (AK-18)."""
        self.preview = LevelPreview()
        self._reloading = 0
        self._reload_level: dict[str, Any] | None = None
        self._lock = asyncio.Lock()
        self._stop_requested = False
        self._stop_check: asyncio.Event | None = None
        """Set by "Stop" while the start check runs: ends the check at once (EC-11)."""
        self._listener_state: ListenerState = "waiting"
        self._listener_info: ListenerInfo | None = None
        self.version = 0
        self.address: str | None = None
        self.address_problem: str | None = None
        self.detected: list[Candidate] = []
        try:
            self.address, self.detected = resolve_address(settings.address)
        except DeliveryError as exc:
            self.address_problem = str(exc)

    # --- addresses and Listener pages -----------------------------------------------------

    @property
    def host(self) -> str | None:
        if self.address is None:
            return None
        return f"[{self.address}]" if ":" in self.address else self.address

    @property
    def listener_url(self) -> str | None:
        return f"http://{self.host}:{self.settings.port}/" if self.host else None

    @property
    def qr_url(self) -> str | None:
        return f"http://{self.host}:{self.settings.port}/qr" if self.host else None

    def listener_state(self) -> tuple[ListenerState, ListenerInfo | None]:
        return self._listener_state, self._listener_info

    def qr_target(self) -> QrTarget | None:
        url = self.listener_url
        return QrTarget(url, self.settings.wifi) if url else None

    def _changed(self) -> None:
        self.version += 1

    # --- selection ---------------------------------------------------------------------

    def _idle(self) -> bool:
        return self.phase in ("idle", "ended")

    def configs(self) -> dict[str, Any]:
        listing = list_configs(self.settings)
        return {
            "folder": str(listing.folder),
            "problem": listing.problem,
            "configs": [e.as_dict() for e in listing.entries],
        }

    def _entry(self) -> ConfigEntry | None:
        if self.selection.config_id is None:
            return None
        folder = self.settings.config_dir.resolve()
        path = folder / self.selection.config_id
        if not path.is_file():
            return None
        return read_entry(path, self.settings, folder)

    def select(self, config_id: str) -> None:
        if not self._idle():
            raise ControlError("A Session is running: stop it before choosing another config.")
        listing = list_configs(self.settings)
        entry = listing.find(config_id)
        if entry is None:
            raise ControlError(f"Unknown config: {config_id}", 404)
        self.selection = Selection(config_id, CONFIG_INPUT, entry.source_language)
        self.start_error = None
        self._changed()

    def select_input(self, choice: str) -> None:
        if not self._idle():
            raise ControlError("A Session is running: the input applies to the next Session.")
        if self.selection.config_id is None:
            raise ControlError("Choose a config first.")
        if choice != CONFIG_INPUT and choice not in list_input_devices().names:
            raise ControlError(f"The device '{choice}' is not connected.")
        self.selection.input = choice
        self._changed()

    def inputs(self) -> dict[str, Any]:
        """Input choices for the selected config (AK-19, AK-20, AK-23, EC-6).

        Reads the current device list (plugged in or out since the app started, EC-5);
        blocking, so the API calls it in a thread.
        """
        devices = list_input_devices(refresh=True)
        entry = self._entry()
        config_input: dict[str, Any] | None = None
        if entry is not None and entry.loaded is not None:
            config_input = {
                "kind": entry.input_kind,
                "label": entry.input_label,
                "connected": entry.device is None or device_connected(entry.device),
            }
        return {
            "selected": self.selection.input,
            "config_input": config_input,
            "devices": devices.names,
            "problem": devices.problem,
            "simulated": devices.simulated,
        }

    async def reload_inputs(self) -> dict[str, Any]:
        """Reload devices (AK-20, EC-5): the current device list, also while the level runs.

        PortAudio is read anew only while no stream is open. Without a Session, the level
        preview is closed for this, and the next level request opens it again. A running
        Session is never interrupted: its stream stays open and the list stays as it is.
        """
        if not self._idle():
            return await asyncio.to_thread(self.inputs)
        self._reloading += 1
        try:
            if self.preview.target is not None:
                self._reload_level = {"source": "preview", **self.preview.snapshot()}
                await self.preview.stop()
            return await asyncio.to_thread(self.inputs)
        finally:
            self._reloading -= 1
            if not self._reloading:
                self._reload_level = None

    def _preview_target(self) -> PreviewTarget | None:
        entry = self._entry()
        if entry is None or entry.loaded is None:
            return None
        choice = self.selection.input
        if choice == CONFIG_INPUT:
            spec = entry.loaded.config.input
            if isinstance(spec, DeviceInput):
                choice = str(spec.device)
            elif isinstance(spec, SimulatedDeviceInput):
                return PreviewTarget(
                    "file_device", entry.input_label or "", entry.loaded.resolve(spec.path)
                )
            else:
                return None  # a file: its name instead of a level (AK-23)
        kind = "simulated" if simulated_devices_path() is not None else "device"
        return PreviewTarget(kind, choice)

    def level(self) -> dict[str, Any]:
        """The input level: the running Session's input, or the selected device (AK-21)."""
        current = self.current
        if current is not None and self.phase in ("running", "stopping"):
            return {"source": "session", **current.input.state()}
        if not self._idle():
            return {"source": "none"}
        if self._reloading:  # the preview opens again after the device list was read anew
            return self._reload_level or {"source": "none"}
        target = self._preview_target()
        if target is None:
            entry = self._entry()
            if entry is not None and entry.input_kind == "file":
                return {"source": "file", "file": entry.input_label}
            self.preview.want(None)
            return {"source": "none"}
        self.preview.want(target)
        return {"source": "preview", **self.preview.snapshot()}

    def set_language(self, language: str) -> None:
        """AK-30: before and during the Session, one click, no question.

        While a Session starts, ``current`` is still the previous, ended Session: the choice
        goes into the selection, which the starting Session takes over.
        """
        current = self.current
        if current is not None and self.phase == "running":
            try:
                current.session.set_source_language(language)
            except ValueError:
                raise ControlError(f"Unknown language: {language}", 400) from None
            self._changed()
            return
        entry = self._entry()
        if entry is None or entry.loaded is None:
            raise ControlError("Choose a config first.")
        cfg = entry.loaded.config.session
        if language not in (cfg.source_language, cfg.target_language):
            raise ControlError(f"Unknown language: {language}", 400)
        self.selection.language = language
        self._changed()

    def play_original(self) -> None:
        session = self._running_session()
        if not session.play_original():
            raise ControlError("Not available now: the original audio already plays.")
        self._changed()

    def resume_translation(self) -> None:
        session = self._running_session()
        if not session.resume_translation():
            raise ControlError("The original audio was not switched on by hand.")
        self._changed()

    def extend_budget(self, seen_cap_eur: float | None) -> None:
        """ "Continue for another €10" (PROJ-6, AK-30, EC-10)."""
        session = self._running_session()
        costs = session.costs
        if costs is None:
            raise ControlError("This Session has no cloud engines.")
        if costs.allow():
            raise ControlError("The budget cap is not reached.")
        if not costs.extend(seen_cap_eur):
            raise ControlError("The budget cap was already raised.")
        self._changed()

    def _running_session(self) -> Session:
        if self.current is None or self.phase != "running":
            raise ControlError("No Session is running.")
        return self.current.session

    # --- start and stop ------------------------------------------------------------------

    async def start(self, original: bool = False) -> None:
        """AK-24/25; EC-1: a second start while one runs just shows the running Session.

        ``original``: "Start with original audio" after the start check found no connection
        (PROJ-6, AK-18): no check, Passthrough from the start with its cause.
        """
        async with self._lock:
            if not self._idle():
                return
            offline = self._offline if original else None
            if original and offline is None:
                raise ControlError("Start with original audio is only offered without connection.")
            self.phase = "starting"
            self.start_error = None
            self._stop_requested = False
            self._changed()
        try:
            await asyncio.wait_for(self._start(offline), START_TIMEOUT_S + 30)
        except StartCancelled:
            # EC-11: Stop during the check ends it at once, back to the start state.
            self.start_error = None
            self.phase = "ended" if self.summary else "idle"
            self.log.info("session start cancelled from the operator view")
        except StartFailed as exc:
            self.start_error = exc.error
            self.phase = "ended" if self.summary else "idle"
            self.log.warning("session not started", reason=exc.error.message)
        except Exception as exc:
            self.start_error = StartError(f"The Session could not start: {exc}")
            self.phase = "ended" if self.summary else "idle"
            self.log.error("session not started", reason=f"{type(exc).__name__}: {exc}")
        finally:
            self.checking = False
            self._changed()
        phase: Phase = self.phase  # changed by _start (mypy narrows the attribute)
        if phase == "running" and self._stop_requested:
            self.stop()  # EC-10

    async def _check(self, parts: SessionParts) -> None:
        """PROJ-6: check the cloud services before anything is started or written."""
        if self._stop_requested:
            raise StartCancelled()
        self.checking = True
        stop = self._stop_check = asyncio.Event()
        self._changed()
        check = asyncio.create_task(check_engines(parts.stages), name="start check")
        stopped = asyncio.create_task(stop.wait(), name="start check stop")
        try:
            await asyncio.wait({check, stopped}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            self._stop_check = None
            for task in (check, stopped):
                task.cancel()
            await asyncio.gather(check, stopped, return_exceptions=True)
            self.checking = False
            self._changed()
        if self._stop_requested or check.cancelled():
            raise StartCancelled()
        result: CheckResult = check.result()
        if result.ok:
            self._offline = None
            return
        stage, first = result.first()
        self._offline = (stage, first.cause) if result.unreachable else None
        for st, problem in result.problems:
            self.log.warning("start check failed", stage=st, cause=problem.cause, kind=problem.kind)
        raise StartFailed(
            StartError(result.message(), problems=result.as_list(), offline=result.unreachable)
        )

    async def _start(self, offline: tuple[str, str] | None = None) -> None:
        await self.preview.stop()
        entry = self._entry()
        if entry is None:
            raise StartFailed(StartError("Choose a config first."))
        if not entry.valid or entry.loaded is None:
            raise StartFailed(StartError("The config is invalid.", entry.issues))
        loaded = entry.loaded
        choice = self.selection.input
        if choice != CONFIG_INPUT:
            loaded = LoadedConfig(
                loaded.config.model_copy(
                    update={"input": DeviceInput(type="device", device=choice)}
                ),
                loaded.path,
            )
        spec = loaded.config.input
        input_label = entry.input_label or ""
        if isinstance(spec, DeviceInput):
            input_label = str(spec.device)
            # the device list as it is now, not as at the app's start (AK-20, AK-29)
            connected = await asyncio.to_thread(device_connected, spec.device, refresh=True)
            if not connected:
                raise StartFailed(
                    StartError(
                        f"The audio input '{spec.device}' is not connected. Connect it or "
                        "choose another input."
                    )
                )
        if loaded.config.session.clock == "simulated":
            raise StartFailed(
                StartError(
                    "The web app runs Sessions in real time: set session.clock: realtime "
                    "in the config (the simulated clock is for the session command)."
                )
            )
        log = SessionLog(self.logger)
        publisher: Publisher | None = None
        info: ListenerInfo | None = None
        channel = loaded.config.session.target_language
        try:
            parts = await asyncio.to_thread(
                build_session_parts, loaded, simulated_clock=False, log=log
            )
        except ConfigError as exc:
            raise StartFailed(StartError("The config is invalid.", exc.issues)) from None
        engines = list(parts.stages.values())
        try:
            if parts.cloud and offline is None:
                await self._check(parts)  # "Stop" during the check cancels the start (EC-11)
            if loaded.config.listeners.enabled:
                publisher, info = await self._connect_delivery(channel, log)
        except BaseException:
            await close_engines(engines)
            raise
        try:
            session = await asyncio.to_thread(
                prepare_session,
                loaded,
                simulated_clock=False,
                log=log,
                extra_sinks=[LiveKitSink(publisher.feeds[channel])] if publisher else None,
                parts=parts,
            )
        except ConfigError as exc:
            await close_engines(engines)
            if publisher is not None:
                await publisher.close()
            raise StartFailed(StartError("The config is invalid.", exc.issues)) from None
        except BaseException:
            await close_engines(engines)
            if publisher is not None:
                await publisher.close()
            raise
        if offline is not None:
            session.start_in_passthrough(*offline)  # AK-18
            session.records.write_info(started_with_original=True, start_cause=offline[1])
            self._offline = None
        if choice != CONFIG_INPUT:
            session.records.write_info(input_override=input_label)
        stages = {s: StageHealth() for s in STAGES}
        input_health = InputHealth(input_label)
        session.on_stage = lambda stage, reason: (
            stages[stage].record(reason) if stage in stages else None
        )
        session.on_frame = lambda frame: input_health.meter.feed(frame.samples)
        monitor: DeliveryMonitor | None = None
        if publisher is not None:
            publisher.now = session.clock.now
            pub = publisher
            session.on_mode = lambda mode: pub.set_channel_mode(channel, mode)
            monitor = DeliveryMonitor(publisher, log)
            monitor.start()
        if info is not None:
            info.session_id = session.session_id
        language = self.selection.language
        if language and language != loaded.config.session.source_language:
            session.set_source_language(language)  # chosen before the start (AK-30)
        current = Running(
            session=session,
            entry=entry,
            input_label=input_label,
            stop=asyncio.Event(),
            started_mono=time.monotonic(),
            stages=stages,
            input=input_health,
            publisher=publisher,
            monitor=monitor,
        )
        self.current = current
        self.summary = None
        self.phase = "running"
        if info is not None:
            self._listener_state, self._listener_info = "running", info
        current.task = asyncio.create_task(self._run(current), name="session")
        self.log.info(
            "session started from the operator view",
            session=session.session_id,
            config=entry.id,
            input=input_label,
        )

    async def _connect_delivery(
        self, channel: str, log: SessionLog
    ) -> tuple[Publisher, ListenerInfo]:
        if self.address is None:
            raise StartFailed(
                StartError(
                    f"Listener delivery cannot start: {self.address_problem} "
                    "Set AT_ADDRESS and restart the app."
                )
            )
        try:
            url, key, secret = livekit_settings(
                self.address, dict(os.environ), "AT_ADDRESS=localhost"
            )
            await check_livekit(url, key, secret)
            publisher = Publisher(
                url=url,
                api_key=key,
                api_secret=secret,
                room=f"session-{uuid.uuid4().hex[:12]}",
                channels=[channel],
                log=log,
            )
            await asyncio.wait_for(publisher.start(), START_TIMEOUT_S)
        except DeliveryError as exc:
            raise StartFailed(StartError(f"Listener delivery cannot start: {exc}")) from None
        except TimeoutError:
            raise StartFailed(
                StartError(
                    "Listener delivery cannot start: LiveKit did not answer within "
                    f"{START_TIMEOUT_S:g} s. Check that the LiveKit server runs (docs/venue.md)."
                )
            ) from None
        assert self.listener_url is not None and self.qr_url is not None
        info = ListenerInfo(
            session_id="",
            room=publisher.room_name,
            channels=[channel],
            listener_url=self.listener_url,
            qr_url=self.qr_url,
            livekit_url=public_url(url, self.address),
            wifi=self.settings.wifi,
            make_token=publisher.listener_token,
        )
        return publisher, info

    async def _run(self, current: Running) -> None:
        outcome: SessionOutcome | None = None
        try:
            outcome = await current.session.run(current.stop)
        finally:
            self.phase = "stopping"
            self._changed()
            try:
                if current.monitor is not None:
                    await current.monitor.stop()
                if current.publisher is not None:
                    if outcome is None or outcome.status == "aborted":
                        await current.publisher.close()
                    else:
                        await current.publisher.finish()
            finally:
                current.ended_mono = time.monotonic()
                if current.publisher is not None:
                    self._listener_state, self._listener_info = "ended", None
                if self.selection.config_id == current.entry.id:
                    self.selection.language = current.entry.source_language
                self.summary = summarize(current, outcome)
                self.phase = "ended"
                self._changed()

    def stop(self) -> None:
        """AK-26 (the confirmation is in the page); EC-10 while starting."""
        if self.phase == "starting":
            self._stop_requested = True
            if self._stop_check is not None:
                self._stop_check.set()
            return
        if self.current is None or self.phase != "running":
            raise ControlError("No Session is running.")
        self.current.session.log.info("stop requested from the operator view")
        self.current.stop.set()
        self.phase = "stopping"
        self._changed()

    async def wait(self) -> None:
        current = self.current
        if current is not None and current.task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(current.task)

    async def shutdown(self) -> None:
        """Ctrl+C: end the Session in order (AK-4), then stop measuring."""
        if self.phase == "starting":
            self._stop_requested = True
            while self.phase == "starting":  # noqa: ASYNC110 (the start ends within seconds)
                await asyncio.sleep(0.05)
        if self.phase == "running":
            self.stop()
        await self.wait()
        await self.preview.stop()

    async def abort(self) -> None:
        """Second Ctrl+C: end at once."""
        current = self.current
        if current is not None and current.task is not None and not current.task.done():
            current.task.cancel()
            with contextlib.suppress(BaseException):
                await current.task
        await self.preview.stop()

    # --- state for the Operator view -------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "version": self.version,
            "phase": self.phase,
            "selection": {
                "config_id": self.selection.config_id,
                "input": self.selection.input,
                "language": self.selection.language,
            },
            "start_error": self.start_error.as_dict() if self.start_error else None,
            "checking": self.checking,
            "summary": self.summary,
            "listener_url": self.listener_url,
            "qr_url": self.qr_url,
            "address_problem": self.address_problem,
            "session": None,
        }
        entry = self._entry() if self._idle() else None
        if entry is not None and entry.loaded is not None:
            cfg = entry.loaded.config.session
            out["selected"] = {
                "name": entry.name,
                "languages": [cfg.source_language, cfg.target_language],
                "source_language": cfg.source_language,
                "target_language": cfg.target_language,
                "cloud": entry.cloud,
                "budget_eur": entry.budget_eur,
            }
        else:
            out["selected"] = None
        current = self.current
        if current is not None and self.phase in ("running", "stopping"):
            out["session"] = session_state(current)
        return out


class StartCancelled(Exception):
    """The operator stopped the start during the start check (EC-11): no message."""


class StartFailed(Exception):
    def __init__(self, error: StartError) -> None:
        super().__init__(error.message)
        self.error = error


def session_state(current: Running) -> dict[str, Any]:
    session = current.session
    cfg = session.config.session
    now = session.clock.now()
    channel = session.channel_status()
    channel.update(lag_stats(session.lags, now))
    channel["language"] = cfg.target_language
    if current.monitor is not None:
        delivery = current.monitor.state()
    else:
        delivery = {"state": "Off", "listeners": None, "reason": None}
    return {
        "id": session.session_id,
        "config": current.entry.name,
        "config_id": current.entry.id,
        "source_language": cfg.source_language,
        "target_language": cfg.target_language,
        "languages": [cfg.source_language, cfg.target_language],
        "current_language": session.source_language,
        "duration_s": round(time.monotonic() - current.started_mono, 1),
        "records": str(session.records.path),
        "input": current.input.state(),
        "stages": {name: health.state() for name, health in current.stages.items()},
        "delivery": delivery,
        "channel": channel,
        "costs": session.costs.state() if session.costs is not None else None,
    }


def summarize(current: Running, outcome: SessionOutcome | None) -> dict[str, Any]:
    """AK-28: kind of end, cause, duration, Segments, Passthrough, Lag, Records."""
    session = current.session
    end = current.ended_mono or time.monotonic()
    lags = [round(lag, 3) for _t, lag in session.lags]
    status = outcome.status if outcome is not None else "aborted"
    kinds = {
        "stopped": "Stopped by the Operator",
        "completed": "The input ended",
        "error": "Ended by an error",
        "aborted": "Aborted",
    }
    error = outcome.error if outcome is not None else None
    return {
        "session_id": session.session_id,
        "config": current.entry.name,
        "input": current.input_label,
        "status": status,
        "kind": kinds.get(status, status),
        "error": error,
        "input_lost": bool(error and error.startswith("audio input lost")),
        "ended_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "duration_s": round(end - current.started_mono, 1),
        "segments": outcome.segments if outcome else session.records.ok,
        "spoken": session.records.ok,
        "failed": session.records.failed,
        "passthrough": session.records.passthrough,
        "passthrough_s": round(
            sum(p.duration_s for p in session.records.periods if p.end_s is not None), 1
        ),
        "lag_median_s": round(percentile(lags, 50), 3) if lags else None,
        "lag_p95_s": round(percentile(lags, 95), 3) if lags else None,
        "records": str(session.records.path),
        "costs": session.costs.record() if session.costs is not None else None,
    }
