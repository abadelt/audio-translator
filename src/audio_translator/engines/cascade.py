"""Default Language Channel engine: text translation, then speech synthesis (ADR 0001)."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextvars import ContextVar
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict

from audio_translator.audio import AudioClip
from audio_translator.engines.base import (
    ChannelOutput,
    EngineContext,
    Segment,
    StreamingSynthesisEngine,
    SynthesisEngine,
    TranslationEngine,
)
from audio_translator.errors import ConfigError, EngineError, SkipSegment, StageError

T = TypeVar("T")

StageObserver = Callable[[str, str | None], None]
"""Told the outcome of every stage call: stage name and failure reason (None: success)."""

stage_observer: ContextVar[StageObserver | None] = ContextVar("stage_observer", default=None)
"""Set by a Session for its tasks (PROJ-5: health of each stage in the Operator view)."""


StageTimer = Callable[[str, float], None]
"""Told the response time of a stage (seconds), e.g. for the replay report (PROJ-6, AK-37)."""

stage_timer: ContextVar[StageTimer | None] = ContextVar("stage_timer", default=None)


def record_stage_time(stage: str, seconds: float) -> None:
    timer = stage_timer.get()
    if timer is not None:
        with contextlib.suppress(Exception):
            timer(stage, seconds)


def _observe(stage: str, reason: str | None) -> None:
    observer = stage_observer.get()
    if observer is not None:
        with contextlib.suppress(Exception):  # an observer never breaks the pipeline
            observer(stage, reason)


TIMED_STAGES = ("translation", "synthesis")
"""Stages whose call time is their response time (recognition reports its own)."""


async def call_stage[T](
    stage: str, call: Awaitable[T], timeout_s: float, *, timed: bool = True
) -> T:
    """Run one stage call with the stage time limit; any failure becomes a StageError."""
    started = time.monotonic()
    try:
        result = await asyncio.wait_for(call, timeout_s)
    except (SkipSegment, StopAsyncIteration):
        raise
    except TimeoutError:
        failure = StageError(stage, f"timeout after {timeout_s:g} s")
    except EngineError as exc:
        failure = StageError(stage, str(exc))
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        failure = StageError(stage, f"{type(exc).__name__}: {exc}")
    else:
        _observe(stage, None)
        if timed and stage in TIMED_STAGES:
            record_stage_time(stage, time.monotonic() - started)
        return result
    _observe(stage, failure.reason)
    raise failure


async def guarded_stream(
    stage: str, stream: AsyncIterator[AudioClip], timeout_s: float
) -> AsyncIterator[AudioClip]:
    """The rest of a speech stream: a stall longer than the stage time limit or a break-off
    becomes a StageError (PROJ-6, EC-5)."""
    try:
        while True:
            try:
                piece = await call_stage(stage, anext(stream), timeout_s, timed=False)
            except StopAsyncIteration:
                return
            if piece.samples:
                yield piece
    finally:
        with contextlib.suppress(Exception):
            await stream.aclose()  # type: ignore[attr-defined]


class CascadeChannel:
    def __init__(
        self,
        translation: TranslationEngine,
        synthesis: SynthesisEngine,
        source_language: str,
        target_language: str,
        timeout_s: float,
    ) -> None:
        self._translation = translation
        self._synthesis = synthesis
        self._source = source_language
        self._target = target_language
        self._timeout = timeout_s

    async def render(self, segment: Segment) -> ChannelOutput:
        try:
            text = await call_stage(
                "translation",
                self._translation.translate(segment.text, self._source, self._target),
                self._timeout,
            )
        except SkipSegment:
            return ChannelOutput(audio=AudioClip(), text="", skipped=True)  # EC-4
        if isinstance(self._synthesis, StreamingSynthesisEngine):
            return await self._render_stream(text)
        audio = await call_stage(
            "synthesis", self._synthesis.synthesize(text, self._target), self._timeout
        )
        return ChannelOutput(audio=audio, text=text)

    async def _render_stream(self, text: str) -> ChannelOutput:
        """Ready with the first tone; the rest follows while it plays (AK-46)."""
        assert isinstance(self._synthesis, StreamingSynthesisEngine)
        stream = self._synthesis.stream(text, self._target)
        try:
            while True:
                try:
                    first = await call_stage("synthesis", anext(stream), self._timeout)
                except StopAsyncIteration:
                    _observe("synthesis", "no audio")
                    raise StageError("synthesis", "no audio") from None
                if first.samples:
                    break
        except BaseException:
            with contextlib.suppress(Exception):
                await stream.aclose()  # type: ignore[attr-defined]
            raise
        return ChannelOutput(
            audio=first, text=text, stream=guarded_stream("synthesis", stream, self._timeout)
        )


class _NoOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")


def make_cascade(options: dict[str, Any], ctx: EngineContext) -> CascadeChannel:
    _NoOptions.model_validate(options)
    translation = ctx.stages.get("translation")
    synthesis = ctx.stages.get("synthesis")
    if not isinstance(translation, TranslationEngine):
        raise ConfigError("engine", "the cascade needs a translation engine")
    if not isinstance(synthesis, SynthesisEngine):
        raise ConfigError("engine", "the cascade needs a speech synthesis engine")
    return CascadeChannel(
        translation, synthesis, ctx.source_language, ctx.target_language, ctx.stage_timeout_s
    )
