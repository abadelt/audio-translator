"""A Session: input → Segmentation → Language Channel → ordered playback, plus Records."""

from __future__ import annotations

import asyncio
import logging
import shutil
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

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
from audio_translator.passthrough import (
    PassthroughPeriod,
    attenuate,
    gain_from_db,
    mix_into,
    notice_tone,
)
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
    passthrough: int = 0
    passthrough_periods: int = 0
    passthrough_total_s: float = 0.0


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
        return AudioClip(self.samples(round(start_s * SAMPLE_RATE), round(end_s * SAMPLE_RATE)))

    def samples(self, start: int, end: int) -> array[int]:
        """Samples ``start``..``end`` (sample index on the input time axis), zero-padded."""
        a = max(start - self._offset, 0)
        b = max(end - self._offset, 0)
        out = self._samples[a:b]
        if len(out) < end - start:
            out.extend(array("h", bytes(2 * (end - start - len(out)))))
        return out


@dataclass
class _SegmentEntry:
    segment: Segment
    task: asyncio.Task[ChannelOutput | StageError] | None
    """Dropped once its Segment is up for playback (frees the rendered audio)."""
    recognition_failing: bool
    """Cut while the recognition was failing (never counts as a success, AK-21)."""


@dataclass
class _Event:
    """Passthrough requested by something outside the channel engine (AK-20, AK-21)."""

    stage: str
    reason: str
    automatic_return: bool


_Entry = _SegmentEntry | _Event


class _OriginalStream:
    """Writes the Source audio, attenuated, to the sinks at its own position (AK-6, AK-7).

    Starts at ``start`` (sample index) with the notice tone mixed in (EC-7) and follows the
    input as it arrives, until :meth:`stop` or the end of the input.
    """

    def __init__(self, session: Session, start: int, gain: float, overlay: AudioClip) -> None:
        self._session = session
        self.pos = start
        self._overlay = overlay.samples
        self._overlay_start = start
        self._gain = gain
        self._stop_at: int | None = None
        self.task = asyncio.create_task(self._run(), name="passthrough")

    def _write(self, start: int, end: int, original: bool = True) -> None:
        if end <= start:
            return
        if original:
            piece = attenuate(self._session.buffer.samples(start, end), self._gain)
        else:
            piece = array("h", bytes(2 * (end - start)))
        mix_into(piece, self._overlay, self._overlay_start - start)
        at = start / SAMPLE_RATE
        for sink in self._session.sinks:
            sink.write(at, piece)
        self.pos = end

    async def _run(self) -> None:
        s = self._session
        while True:
            target = round(s.input_end_s * SAMPLE_RATE)
            if self._stop_at is not None:
                target = min(target, self._stop_at)
            self._write(self.pos, target)
            if self._stop_at is not None and self.pos >= self._stop_at:
                return
            if s.input_done:
                break
            s.input_progress.clear()
            await s.input_progress.wait()
        # input ended: the rest of the notice tone alone
        end = self._overlay_start + len(self._overlay)
        if self._stop_at is not None:
            end = min(end, self._stop_at)
        self._write(self.pos, end, original=False)
        await s.clock.sleep_until(self.pos / SAMPLE_RATE)

    async def stop(self, at_s: float | None) -> float:
        """Stop at session time ``at_s`` (None: at the end of the input); returns the end."""
        if at_s is not None:
            self._stop_at = max(round(at_s * SAMPLE_RATE), self.pos)
        self._session.input_progress.set()
        await self.task
        end = self.pos if self._stop_at is None else max(self.pos, self._stop_at)
        return end / SAMPLE_RATE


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
        self.channel_timeout_s = cfg.timeouts.channel_timeout_s
        self.gain = gain_from_db(cfg.passthrough.attenuation_db)
        self.recover_after = cfg.passthrough.recover_after
        self.segmenter = Segmenter(
            pause_s=cfg.segmentation.pause_ms / 1000.0,
            max_s=cfg.segmentation.max_segment_s,
            min_s=cfg.segmentation.min_segment_s,
        )
        self.buffer = InputBuffer()
        self.input_end_s = 0.0
        self._queue: list[_Entry] = []
        self._segments = 0
        self._next_play = 0
        self.input_done = False
        self._slot_added = asyncio.Event()
        self.input_progress = asyncio.Event()
        self._period: PassthroughPeriod | None = None
        self._period_backlog = 0
        """Queue entries before this index were waiting when the period began (AK-11)."""
        self._streak = 0
        self._stream: _OriginalStream | None = None
        self._triggers: list[asyncio.Task[None]] = []
        self._stage_failing: dict[str, bool] = {"vad": False, "recognition": False}
        self.on_passthrough: Callable[[bool], None] | None = None
        """Told when Passthrough starts (True) and ends (False), e.g. Listener pages (PROJ-4)."""

    @property
    def session_id(self) -> str:
        return self.records.session_id

    # --- input and Segmentation -------------------------------------------------------

    def _stage_state(self, stage: str, failing: bool, reason: str = "") -> None:
        if failing and not self._stage_failing[stage]:
            self.log.warning(f"{stage} failing", stage=stage, reason=reason)
            if stage == "recognition":  # AK-21; a failing VAD keeps the channel (AK-23)
                self._add_event(_Event("recognition", reason, automatic_return=True))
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
            self.input_progress.set()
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
            self._add_event(_Event("recognition", exc.reason, automatic_return=True))
            words = []
        for cut in self.segmenter.finish(words):
            self._dispatch(cut)
        self.input_done = True
        self._slot_added.set()
        self.input_progress.set()

    def _add_event(self, event: _Event) -> None:
        self._queue.append(event)
        self._slot_added.set()

    def trigger_passthrough(self, reason: str, stage: str = "external") -> None:
        """Send the Language Channel into Passthrough from outside, without automatic return
        (AK-20; e.g. the budget cap of PROJ-6). Segments already waiting are played first."""
        self.log.info("passthrough requested", stage=stage, reason=reason)
        self._add_event(_Event(stage, reason, automatic_return=False))

    async def _simulated_trigger(self, at_s: float, reason: str) -> None:
        await self.clock.sleep_until(at_s)
        self.trigger_passthrough(reason)

    def _dispatch(self, cut: Cut) -> None:
        self._segments += 1
        segment = Segment(
            index=self._segments,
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
        self._queue.append(_SegmentEntry(segment, task, self._stage_failing["recognition"]))
        self._slot_added.set()

    async def _render(self, segment: Segment) -> ChannelOutput | StageError:
        """The channel engine with the channel time limit counted from the cut (AK-3, AK-5)."""
        remaining = segment.cut_at_s + self.channel_timeout_s - self.clock.now()
        try:
            return await asyncio.wait_for(self.channel.render(segment), max(remaining, 0.0))
        except TimeoutError:
            failure = StageError("channel", f"timeout after {self.channel_timeout_s:g} s")
        except StageError as exc:
            failure = exc
        except Exception as exc:
            failure = StageError("channel", f"{type(exc).__name__}: {exc}")
        finally:
            segment.audio = AudioClip()  # Source audio no longer needed (long Sessions)
        # no warning per Segment (AK-12): the Passthrough start is logged once
        self.log.debug(
            "segment failed", segment=segment.index, stage=failure.stage, reason=failure.reason
        )
        return failure

    # --- ordered playback ---------------------------------------------------------------

    async def _player(self) -> None:
        while True:
            while self._next_play >= len(self._queue):
                if self.input_done:
                    if self._stream is not None:
                        await self._stream.stop(None)  # original until the end of the input
                    return
                self._slot_added.clear()
                await self._slot_added.wait()
            entry = self._queue[self._next_play]
            if isinstance(entry, _Event):
                self._on_event(entry)
                self._next_play += 1
                continue
            assert entry.task is not None
            await asyncio.wait({entry.task})
            result = entry.task.result()
            entry.task = None  # free the rendered audio later
            if self._period is not None:
                await self._passthrough_segment(entry, result)
            elif isinstance(result, StageError):
                self.records.write_failed(entry.segment, result.stage, result.reason)
                self._next_play += 1
                self._enter(result.stage, result.reason, entry.segment.index, True)
            else:
                await self._speak(entry.segment, result)

    async def _speak(self, segment: Segment, result: ChannelOutput) -> None:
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

    # --- Passthrough (PROJ-3) -------------------------------------------------------------

    def _enter(self, stage: str, reason: str, segment: int | None, automatic: bool) -> None:
        start = self.clock.now()
        period = PassthroughPeriod(
            channel=self.records.channel,
            start_s=start,
            stage=stage,
            reason=reason,
            segment=segment,
            automatic_return=automatic,
        )
        self._period = period
        self._period_backlog = len(self._queue)
        self._streak = 0
        self.records.start_period(period)
        self.log.warning(
            "passthrough started",
            stage=stage,
            reason=reason,
            segment=segment,
            start_s=round(start, 3),
            automatic_return=automatic,
        )
        self._stream = _OriginalStream(
            self, round(start * SAMPLE_RATE), self.gain, notice_tone("interrupted")
        )
        self._notify(True)

    def _notify(self, passthrough: bool) -> None:
        if self.on_passthrough is not None:
            try:
                self.on_passthrough(passthrough)
            except Exception as exc:  # an observer never stops the Session
                self.log.warning("passthrough observer failed", error=_describe(exc))

    def _on_event(self, event: _Event) -> None:
        period = self._period
        if period is None:
            self._enter(event.stage, event.reason, None, event.automatic_return)
            return
        self._streak = 0  # a failure during Passthrough breaks a row of successes
        if not event.automatic_return and period.automatic_return:
            # EC-5: same period, no second notice; no automatic return any more
            period.automatic_return = False
            period.more_reasons.append((event.stage, event.reason))
            self.records.update_period()
            self.log.info(
                "passthrough without automatic return", stage=event.stage, reason=event.reason
            )

    async def _passthrough_segment(
        self, entry: _SegmentEntry, result: ChannelOutput | StageError
    ) -> None:
        period = self._period
        assert period is not None
        backlog = self._next_play < self._period_backlog
        if backlog or not period.automatic_return:
            pass  # AK-11: the backlog is dropped; AK-20: no return
        elif isinstance(result, StageError) or entry.recognition_failing:
            self._streak = 0
        elif entry.segment.words:  # EC-8: a Segment without words is neutral
            self._streak += 1
            if self._streak >= self.recover_after:
                await self._recover(entry.segment, result)
                return
        self.records.write_passthrough(entry.segment, period.stage, period.reason)
        self._next_play += 1

    async def _recover(self, segment: Segment, result: ChannelOutput) -> None:
        """AK-13: the original ends, the notice "translation back", then this translation."""
        period = self._period
        assert period is not None and self._stream is not None
        end = await self._stream.stop(self.clock.now())
        self._stream = None
        self._period = None
        self._streak = 0
        self.records.end_period(period, end)
        self._notify(False)
        self.log.info(
            "translation back",
            stage=period.stage,
            reason=period.reason,
            start_s=round(period.start_s, 3),
            end_s=round(end, 3),
            duration_s=round(period.duration_s, 3),
        )
        await self._play(notice_tone("back"), end)
        await self._speak(segment, result)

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
        if self.channel_timeout_s < self.timeout_s:
            self.log.info(
                "the channel time limit is shorter than the stage time limit and applies first",
                channel_timeout_s=self.channel_timeout_s,
                stage_timeout_s=self.timeout_s,
            )
        for trigger in self.config.passthrough.simulated_triggers:
            self._triggers.append(
                asyncio.create_task(self._simulated_trigger(trigger.at_s, trigger.reason))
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
            tasks: list[asyncio.Task[Any]] = [seg_task, play_task, stop_task, *self._triggers]
            tasks += [e.task for e in self._queue if isinstance(e, _SegmentEntry) and e.task]
            if self._stream is not None:
                tasks.append(self._stream.task)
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
            segments=self._segments,
            ok=self.records.ok,
            failed=self.records.failed,
            error=error,
            passthrough=self.records.passthrough,
            passthrough_periods=len(self.records.periods),
            passthrough_total_s=round(sum(p.duration_s for p in self.records.periods), 3),
        )

    def _finish(self, status: Status, error: str | None) -> str | None:
        now = self.clock.now()
        end_s = max(now, self.input_end_s) if status == "completed" else now
        try:
            if self._period is not None:  # AK-25, AK-26: the open period ends with the Session
                period, self._period = self._period, None
                self.records.end_period(period, max(end_s, period.start_s))
                self.log.info(
                    "passthrough ended with the session",
                    start_s=round(period.start_s, 3),
                    end_s=round(end_s, 3),
                    duration_s=round(period.duration_s, 3),
                )
            if status != "completed":
                reason = "session ended before playback"
                for entry in self._queue[self._next_play :]:
                    if not isinstance(entry, _SegmentEntry):
                        continue
                    task = entry.task
                    done = task is not None and task.done() and not task.cancelled()
                    result = task.result() if task is not None and done else None
                    if isinstance(result, StageError):
                        self.records.write_failed(entry.segment, result.stage, result.reason)
                    else:
                        self.records.write_failed(entry.segment, "session", reason)
            self.records.write_info(
                status=status,
                error=error,
                ended_at_s=round(end_s, 3),
                input_end_s=round(self.input_end_s, 3),
                segments=self._segments,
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
            segments=self._segments,
            ok=self.records.ok,
            failed=self.records.failed,
            passthrough=self.records.passthrough,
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
    extra_sinks: list[OutputSink] | None = None,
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
    sinks.extend(extra_sinks or [])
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
