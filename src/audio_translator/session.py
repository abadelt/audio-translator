"""A Session: input → Segmentation → Language Channel → ordered playback, plus Records."""

from __future__ import annotations

import asyncio
import logging
import shutil
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from audio_translator.audio import SAMPLE_RATE, AudioClip, AudioFrame
from audio_translator.clock import SessionClock
from audio_translator.config import STAGES, LoadedConfig
from audio_translator.engines.base import (
    ChannelOutput,
    EngineContext,
    LanguageChannelEngine,
    RecognitionEngine,
    RecognizedWord,
    Segment,
    SpeechSpan,
    VadEngine,
)
from audio_translator.engines.cascade import call_stage
from audio_translator.engines.registry import build_engine
from audio_translator.errors import ConfigError, InputLostError, StageError
from audio_translator.inputs import AudioSource, build_source
from audio_translator.logs import SessionLog, add_file_handler
from audio_translator.outputs import OutputSink, WavFileSink, check_speaker, open_speaker
from audio_translator.records import SessionRecords, create_session_dir
from audio_translator.segmentation import Cut, Segmenter

Status = Literal["completed", "stopped", "aborted", "error"]
PLAYBACK_CHUNK_S = 0.05
CATCH_UP_S = 0.5
"""Frames more than this behind real time skip VAD and recognition (e.g. after a hang)."""


@dataclass
class SessionOutcome:
    session_id: str
    status: Status
    exit_code: int
    records_dir: Path
    segments: int
    ok: int
    failed: int
    error: str | None = None


class InputBuffer:
    """Recent Source audio, so each Segment can carry its audio (for future engines)."""

    def __init__(self, keep_s: float = 120.0) -> None:
        self._samples: array[int] = array("h")
        self._offset = 0
        self._keep = round(keep_s * SAMPLE_RATE)

    def append(self, frame: AudioFrame) -> None:
        start = round(frame.start_s * SAMPLE_RATE)
        gap = start - (self._offset + len(self._samples))
        if gap > 0:
            self._samples.extend(array("h", bytes(2 * gap)))
        self._samples.extend(frame.samples)
        if len(self._samples) > 2 * self._keep:
            drop = len(self._samples) - self._keep
            del self._samples[:drop]
            self._offset += drop

    def slice(self, start_s: float, end_s: float) -> AudioClip:
        a = max(round(start_s * SAMPLE_RATE) - self._offset, 0)
        b = max(round(end_s * SAMPLE_RATE) - self._offset, 0)
        return AudioClip(self._samples[a:b])


class Session:
    def __init__(
        self,
        *,
        loaded: LoadedConfig,
        records: SessionRecords,
        source: AudioSource,
        vad: VadEngine,
        recognition: RecognitionEngine,
        channel: LanguageChannelEngine,
        sinks: list[OutputSink],
        clock: SessionClock,
        log: SessionLog,
        log_handler: object | None = None,
    ) -> None:
        cfg = loaded.config
        self.config = cfg
        self.records = records
        self.source = source
        self.vad = vad
        self.recognition = recognition
        self.channel = channel
        self.sinks = sinks
        self.clock = clock
        self.log = log
        self._log_handler = log_handler
        self.timeout_s = cfg.timeouts.stage_timeout_s
        self.segmenter = Segmenter(
            pause_s=cfg.segmentation.pause_ms / 1000.0,
            max_s=cfg.segmentation.max_segment_s,
            min_s=cfg.segmentation.min_segment_s,
        )
        self.buffer = InputBuffer()
        self.input_end_s = 0.0
        # a slot's task is dropped once its Segment is played or skipped (frees its audio)
        self._slots: list[tuple[Segment, asyncio.Task[ChannelOutput | StageError] | None]] = []
        self._next_play = 0
        self._input_done = False
        self._slot_added = asyncio.Event()
        self._stage_failing: dict[str, bool] = {"vad": False, "recognition": False}

    @property
    def session_id(self) -> str:
        return self.records.session_id

    # --- input and Segmentation -------------------------------------------------------

    def _stage_state(self, stage: str, failing: bool, reason: str = "") -> None:
        if failing and not self._stage_failing[stage]:
            self.log.warning(f"{stage} failing", stage=stage, reason=reason)
        elif not failing and self._stage_failing[stage]:
            self.log.info(f"{stage} recovered", stage=stage)
        self._stage_failing[stage] = failing

    async def _detect_speech(self, frame: AudioFrame) -> SpeechSpan | None:
        try:
            span = await call_stage("vad", self.vad.detect(frame), self.timeout_s)
        except StageError as exc:
            self._stage_state("vad", True, exc.reason)
            return SpeechSpan(frame.start_s, frame.end_s)  # assume speech: never cut wrongly
        self._stage_state("vad", False)
        return span

    async def _recognize(self, frame: AudioFrame) -> list[RecognizedWord]:
        try:
            words = await call_stage("recognition", self.recognition.feed(frame), self.timeout_s)
        except StageError as exc:
            self._stage_state("recognition", True, exc.reason)
            return []
        self._stage_state("recognition", False)
        return words

    async def _segmentation(self) -> None:
        behind = False
        async for frame in self.source.frames(self.clock):
            self.buffer.append(frame)
            self.input_end_s = frame.end_s
            if self.clock.now() - frame.end_s > CATCH_UP_S:
                if not behind:
                    self.log.warning(
                        "behind real time, skipping VAD and recognition until caught up",
                        frame_end_s=round(frame.end_s, 3),
                    )
                behind = True
                self.segmenter.on_frame(frame.end_s, SpeechSpan(frame.start_s, frame.end_s), [])
                continue
            if behind:
                self.log.info("caught up with real time", frame_end_s=round(frame.end_s, 3))
                behind = False
            speech = await self._detect_speech(frame)
            words = await self._recognize(frame)
            for cut in self.segmenter.on_frame(frame.end_s, speech, words):
                self._dispatch(cut)
        self.log.info("input ended", input_end_s=round(self.input_end_s, 3))
        try:
            words = await call_stage(
                "recognition", self.recognition.finish(self.input_end_s), self.timeout_s
            )
        except StageError as exc:
            self.log.warning("recognition failed at end of input", reason=exc.reason)
            words = []
        for cut in self.segmenter.finish(words):
            self._dispatch(cut)
        self._input_done = True
        self._slot_added.set()

    def _dispatch(self, cut: Cut) -> None:
        segment = Segment(
            index=len(self._slots) + 1,
            start_s=cut.start_s,
            end_s=cut.end_s,
            words=cut.words,
            cut_reason=cut.reason,
            cut_at_s=self.clock.now(),
            audio=self.buffer.slice(cut.start_s, cut.end_s),
        )
        self.records.write_transcript(segment)
        self.log.info(
            "segment cut",
            segment=segment.index,
            start_s=round(segment.start_s, 3),
            end_s=round(segment.end_s, 3),
            cut_reason=segment.cut_reason,
        )
        task = asyncio.create_task(self._render(segment))
        self._slots.append((segment, task))
        self._slot_added.set()

    async def _render(self, segment: Segment) -> ChannelOutput | StageError:
        try:
            return await self.channel.render(segment)
        except StageError as exc:
            failure = exc
        except Exception as exc:
            failure = StageError("channel", f"{type(exc).__name__}: {exc}")
        finally:
            segment.audio = AudioClip()  # Source audio no longer needed (long Sessions)
        self.log.warning(
            "segment failed, skipped",
            segment=segment.index,
            stage=failure.stage,
            reason=failure.reason,
        )
        return failure

    # --- ordered playback ---------------------------------------------------------------

    async def _player(self) -> None:
        while True:
            while self._next_play >= len(self._slots):
                if self._input_done:
                    return
                self._slot_added.clear()
                await self._slot_added.wait()
            segment, task = self._slots[self._next_play]
            assert task is not None
            await asyncio.wait({task})
            result = task.result()
            self._slots[self._next_play] = (segment, None)  # free the rendered audio later
            if isinstance(result, StageError):
                self.records.write_failed(segment, result.stage, result.reason)
                self._next_play += 1
                continue
            start = self.clock.now()
            self.records.write_spoken(segment, result.text, start)
            self._next_play += 1
            self.log.info(
                "segment spoken",
                segment=segment.index,
                output_start_s=round(start, 3),
                lag_start_s=round(start - segment.start_s, 3),
                lag_end_s=round(start - segment.end_s, 3),
                duration_s=round(result.audio.duration_s, 3),
            )
            await self._play(result.audio, start)

    async def _play(self, clip: AudioClip, start: float) -> None:
        chunk = round(PLAYBACK_CHUNK_S * SAMPLE_RATE)
        samples = clip.samples
        for offset in range(0, len(samples), chunk):
            piece = samples[offset : offset + chunk]
            at = start + offset / SAMPLE_RATE
            for sink in self.sinks:
                sink.write(at, piece)
            await self.clock.sleep_until(at + len(piece) / SAMPLE_RATE)

    # --- lifecycle --------------------------------------------------------------------

    async def run(self, stop: asyncio.Event) -> SessionOutcome:
        self.clock.start()
        self.log.info(
            "session started",
            source_language=self.config.session.source_language,
            target_language=self.config.session.target_language,
            records=str(self.records.path),
        )
        seg_task = asyncio.create_task(self._segmentation(), name="segmentation")
        play_task = asyncio.create_task(self._player(), name="player")
        stop_task = asyncio.create_task(stop.wait(), name="stop")
        status: Status = "completed"
        error: str | None = None
        aborted = False
        try:
            pending: set[asyncio.Task[object]] = {seg_task, play_task, stop_task}
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                if stop_task in done:
                    status = "stopped"
                    self.log.info("session stopped by operator")
                    break
                failed = [t for t in done if t.exception() is not None]
                if failed:
                    exc = failed[0].exception()
                    status, error = "error", _describe(exc)
                    self.log.error("session failed", error=error)
                    break
                if play_task in done:
                    break
        except asyncio.CancelledError:
            status, aborted = "aborted", True
            self.log.warning("session aborted (second stop request)")
        finally:
            tasks = [seg_task, play_task, stop_task] + [t for _, t in self._slots if t]
            for t in tasks:
                t.cancel()
            if not aborted:
                await asyncio.gather(*tasks, return_exceptions=True)
            error = self._finish(status, error)
        if error is not None and status != "error":
            status = "error"
        return SessionOutcome(
            session_id=self.session_id,
            status=status,
            exit_code=3 if status == "error" else 0,
            records_dir=self.records.path,
            segments=len(self._slots),
            ok=self.records.ok,
            failed=self.records.failed,
            error=error,
        )

    def _finish(self, status: Status, error: str | None) -> str | None:
        now = self.clock.now()
        end_s = max(now, self.input_end_s) if status == "completed" else now
        try:
            if status != "completed":
                reason = "session ended before playback"
                for segment, task in self._slots[self._next_play :]:
                    done = task is not None and task.done() and not task.cancelled()
                    result = task.result() if task is not None and done else None
                    if isinstance(result, StageError):
                        self.records.write_failed(segment, result.stage, result.reason)
                    else:
                        self.records.write_failed(segment, "session", reason)
            self.records.write_info(
                status=status,
                error=error,
                ended_at_s=round(end_s, 3),
                input_end_s=round(self.input_end_s, 3),
                segments=len(self._slots),
                ok=self.records.ok,
                failed=self.records.failed,
            )
        except OSError as exc:
            error = error or _describe(exc)
        for sink in self.sinks:
            try:
                sink.close(end_s)
            except OSError as exc:
                error = error or _describe(exc)
        self.records.close()
        self.log.info(
            "session ended",
            status=status,
            segments=len(self._slots),
            ok=self.records.ok,
            failed=self.records.failed,
        )
        if self._log_handler is not None:
            assert isinstance(self._log_handler, logging.Handler)
            self.log.logger.removeHandler(self._log_handler)
            self._log_handler.close()
        return error


def _describe(exc: BaseException | None) -> str:
    if isinstance(exc, InputLostError):
        return f"audio input lost: {exc}"
    if isinstance(exc, OSError):
        return f"cannot write records: {exc}"
    return f"{type(exc).__name__}: {exc}"


@dataclass
class SessionParts:
    """Everything a Session needs except its Records: built and checked, nothing written."""

    clock: SessionClock
    log: SessionLog
    source: AudioSource
    stages: dict[str, object]
    speaker: int | str | None
    simulated: bool


def build_session_parts(
    loaded: LoadedConfig,
    *,
    simulated_clock: bool | None = None,
    log: SessionLog | None = None,
) -> SessionParts:
    """Check the whole config and build input and engines. Raises ConfigError, writes nothing.

    The replay harness uses this to check every recording before the first one starts.
    """
    cfg = loaded.config
    simulated = cfg.session.clock == "simulated" if simulated_clock is None else simulated_clock
    clock = SessionClock()
    log = log or SessionLog()
    if log.logger.level == logging.NOTSET:
        log.logger.setLevel(logging.INFO)  # session.log always has the Segment events
    log.bind(channel=cfg.session.target_language, now=clock.now)
    issues: list[tuple[str, str]] = []

    source: AudioSource | None = None
    try:
        source = build_source(loaded, simulated)
    except ConfigError as exc:
        issues.extend(exc.issues)

    script = cfg.engines.recognition.options.get("script")
    stages: dict[str, object] = {}
    for stage in ("recognition", "vad", "translation", "synthesis", "channel"):
        assert stage in STAGES
        if stage == "channel" and issues:
            break
        ctx = EngineContext(
            stage=stage,
            base_dir=loaded.base_dir,
            seed=cfg.session.seed,
            source_language=cfg.session.source_language,
            target_language=cfg.session.target_language,
            stage_timeout_s=cfg.timeouts.stage_timeout_s,
            now=clock.now,
            log=log,
            script_path=loaded.resolve(Path(script)) if isinstance(script, str) else None,
            stages=stages,
        )
        try:
            stages[stage] = build_engine(stage, getattr(cfg.engines, stage), ctx)
        except ConfigError as exc:
            issues.extend(exc.issues)

    speaker: int | str | None = None
    try:
        speaker = check_speaker(cfg.output.speaker, simulated)
    except ConfigError as exc:
        issues.extend(exc.issues)
    if issues:
        raise ConfigError.many(issues)
    assert source is not None
    return SessionParts(clock, log, source, stages, speaker, simulated)


def prepare_session(
    loaded: LoadedConfig,
    *,
    records_dir: Path | None = None,
    simulated_clock: bool | None = None,
    log: SessionLog | None = None,
) -> Session:
    """Validate everything, then create the Records. Raises ConfigError before creating files."""
    cfg = loaded.config
    parts = build_session_parts(loaded, simulated_clock=simulated_clock, log=log)
    log, source, stages, speaker = parts.log, parts.source, parts.stages, parts.speaker
    simulated = parts.simulated

    session_id, path = create_session_dir(loaded.records_dir(records_dir))
    try:
        records = SessionRecords(
            session_id,
            path,
            cfg.session.source_language,
            cfg.session.target_language,
            {
                "config": str(loaded.path) if loaded.path else None,
                "input": source.name,
                "clock": "simulated" if simulated else "realtime",
                "seed": cfg.session.seed,
            },
        )
        handler = add_file_handler(log.logger, path / "session.log")
        sinks: list[OutputSink] = [WavFileSink(records.audio_path)]
    except OSError as exc:
        shutil.rmtree(path, ignore_errors=True)
        raise ConfigError("records.dir", f"cannot write records in {path}: {exc}") from None
    if speaker is not None:
        try:
            sinks.append(open_speaker(speaker, path))
        except Exception as exc:
            records.close()
            shutil.rmtree(path, ignore_errors=True)
            raise ConfigError("output.speaker", f"cannot open speaker: {exc}") from None
    log.bind(session=session_id)
    vad, recognition, channel = stages["vad"], stages["recognition"], stages["channel"]
    assert isinstance(vad, VadEngine)
    assert isinstance(recognition, RecognitionEngine)
    assert isinstance(channel, LanguageChannelEngine)
    return Session(
        loaded=loaded,
        records=records,
        source=source,
        vad=vad,
        recognition=recognition,
        channel=channel,
        sinks=sinks,
        clock=parts.clock,
        log=log,
        log_handler=handler,
    )
