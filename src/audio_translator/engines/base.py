"""Engine contracts (one ``Protocol`` per stage plus the Language Channel contract).

Pipeline code only knows these contracts. Concrete engines are chosen by config through
:mod:`audio_translator.engines.registry` and never imported by the pipeline (ADR 0001).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from audio_translator.audio import AudioClip, AudioFrame
from audio_translator.logs import SessionLog

CutReason = Literal["punctuation", "pause", "max_length", "end_of_input", "language_switch"]


@dataclass(frozen=True)
class RecognizedWord:
    """A final word from speech recognition, with its time span on the input time axis."""

    text: str
    start_s: float
    end_s: float


@dataclass
class Segment:
    """A clause or sentence of the Speaker, translated and spoken as one unit."""

    index: int
    start_s: float
    end_s: float
    words: list[RecognizedWord]
    cut_reason: CutReason
    cut_at_s: float
    audio: AudioClip = field(default_factory=AudioClip)

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


@dataclass
class ChannelOutput:
    """What a Language Channel engine returns for one Segment."""

    audio: AudioClip
    text: str | None = None


@dataclass(frozen=True)
class SpeechSpan:
    """The part of one frame that contains speech (input time axis)."""

    start_s: float
    end_s: float


@runtime_checkable
class VadEngine(Protocol):
    async def detect(self, frame: AudioFrame) -> SpeechSpan | None:
        """Return the speech within this frame, or None for silence."""
        ...


@runtime_checkable
class RecognitionEngine(Protocol):
    async def feed(self, frame: AudioFrame) -> list[RecognizedWord]:
        """Return the words that became final with this frame."""
        ...

    async def finish(self, end_s: float) -> list[RecognizedWord]:
        """The input ended at ``end_s``: return the words still pending."""
        ...


@runtime_checkable
class TranslationEngine(Protocol):
    async def translate(self, text: str, source_language: str, target_language: str) -> str: ...


@runtime_checkable
class SynthesisEngine(Protocol):
    async def synthesize(self, text: str, language: str) -> AudioClip: ...


@runtime_checkable
class LanguageChannelEngine(Protocol):
    """Source audio (and its transcript) in, translated audio and optional text out.

    Raises :class:`audio_translator.errors.StageError` when the Segment cannot be rendered.
    """

    async def render(self, segment: Segment) -> ChannelOutput: ...


@dataclass
class EngineContext:
    """Everything an engine factory may need besides its own options."""

    stage: str
    base_dir: Path
    seed: int
    source_language: str
    target_language: str
    stage_timeout_s: float
    now: Callable[[], float]
    log: SessionLog
    script_path: Path | None = None
    """Script of the fake recognition (the script-based fake VAD reuses it)."""
    stages: dict[str, object] = field(default_factory=dict)
    """Already built stage engines (the channel engine composes them)."""

    def resolve(self, path: Path) -> Path:
        path = path.expanduser()
        return path if path.is_absolute() else self.base_dir / path
