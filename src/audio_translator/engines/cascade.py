"""Default Language Channel engine: text translation, then speech synthesis (ADR 0001)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict

from audio_translator.engines.base import (
    ChannelOutput,
    EngineContext,
    Segment,
    SynthesisEngine,
    TranslationEngine,
)
from audio_translator.errors import ConfigError, EngineError, StageError

T = TypeVar("T")


async def call_stage[T](stage: str, call: Awaitable[T], timeout_s: float) -> T:
    """Run one stage call with the stage time limit; any failure becomes a StageError."""
    try:
        return await asyncio.wait_for(call, timeout_s)
    except TimeoutError:
        raise StageError(stage, f"timeout after {timeout_s:g} s") from None
    except EngineError as exc:
        raise StageError(stage, str(exc)) from None
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        raise StageError(stage, f"{type(exc).__name__}: {exc}") from None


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
        text = await call_stage(
            "translation",
            self._translation.translate(segment.text, self._source, self._target),
            self._timeout,
        )
        audio = await call_stage(
            "synthesis", self._synthesis.synthesize(text, self._target), self._timeout
        )
        return ChannelOutput(audio=audio, text=text)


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
