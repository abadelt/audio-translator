"""Deterministic fake engines for every stage (offline, no GPU)."""

from __future__ import annotations

import asyncio
import math
import re
from array import array
from pathlib import Path
from typing import Any

from pydantic import Field

from audio_translator.audio import SAMPLE_RATE, AudioClip, AudioFrame
from audio_translator.config import load_yaml
from audio_translator.engines.base import (
    ChannelOutput,
    EngineContext,
    RecognizedWord,
    Segment,
    SpeechSpan,
)
from audio_translator.engines.behavior import FakeBehavior, FakeBehaviorConfig
from audio_translator.engines.script import load_script
from audio_translator.errors import ConfigError, EngineError

# --- VAD --------------------------------------------------------------------------------


class ScriptVadConfig(FakeBehaviorConfig):
    script: Path | None = None


class ScriptVad:
    """Fake VAD: speech wherever the script has a word."""

    def __init__(self, words: list[RecognizedWord], behavior: FakeBehavior) -> None:
        self._spans = [(w.start_s, w.end_s) for w in words]
        self._i = 0
        self._behavior = behavior

    async def detect(self, frame: AudioFrame) -> SpeechSpan | None:
        await self._behavior.run()
        start, end = frame.start_s, frame.end_s
        while self._i < len(self._spans) and self._spans[self._i][1] <= start:
            self._i += 1
        first: float | None = None
        last = start
        i = self._i
        while i < len(self._spans) and self._spans[i][0] < end:
            first = max(self._spans[i][0], start) if first is None else first
            last = min(self._spans[i][1], end)
            i += 1
        return SpeechSpan(first, last) if first is not None else None


def make_script_vad(options: dict[str, Any], ctx: EngineContext) -> ScriptVad:
    cfg = ScriptVadConfig.model_validate(options)
    path = ctx.resolve(cfg.script) if cfg.script is not None else ctx.script_path
    if path is None:
        raise ConfigError("script", "the fake VAD needs a script (or the fake recognition)")
    behavior = FakeBehavior(cfg, seed=ctx.seed, name="vad", now=ctx.now)
    return ScriptVad(load_script(path), behavior)


class EnergyVadConfig(FakeBehaviorConfig):
    threshold_dbfs: float = Field(default=-45.0, lt=0)


class EnergyVad:
    """Light VAD: speech when the frame's RMS level is above a threshold."""

    def __init__(self, threshold_dbfs: float, behavior: FakeBehavior) -> None:
        self._threshold = 32768.0 * 10 ** (threshold_dbfs / 20)
        self._behavior = behavior

    async def detect(self, frame: AudioFrame) -> SpeechSpan | None:
        await self._behavior.run()
        if not frame.samples:
            return None
        rms = math.sqrt(sum(s * s for s in frame.samples) / len(frame.samples))
        return SpeechSpan(frame.start_s, frame.end_s) if rms >= self._threshold else None


def make_energy_vad(options: dict[str, Any], ctx: EngineContext) -> EnergyVad:
    cfg = EnergyVadConfig.model_validate(options)
    behavior = FakeBehavior(cfg, seed=ctx.seed, name="vad", now=ctx.now)
    return EnergyVad(cfg.threshold_dbfs, behavior)


# --- Recognition ------------------------------------------------------------------------


class ScriptRecognitionConfig(FakeBehaviorConfig):
    script: Path


class ScriptRecognition:
    """Fake recognition: emits each script word once the audio has reached its end.

    One fed audio frame counts as one call for the simulated behaviour. Words that become
    final during a failing call are lost (AK-34). ``delay_ms``/``jitter_ms`` delay each word.
    """

    def __init__(self, words: list[RecognizedWord], behavior: FakeBehavior, ctx: EngineContext):
        self._words = words
        self._next = 0
        self._behavior = behavior
        self._log = ctx.log
        cfg = behavior.config
        rng = behavior.rng
        self._release = [
            w.end_s
            + (cfg.delay_ms + (rng.uniform(0.0, cfg.jitter_ms) if cfg.jitter_ms > 0 else 0.0))
            / 1000.0
            for w in words
        ]

    def _take(self, position_s: float) -> list[RecognizedWord]:
        out: list[RecognizedWord] = []
        while self._next < len(self._words) and self._release[self._next] <= position_s + 1e-9:
            out.append(self._words[self._next])
            self._next += 1
        return out

    async def feed(self, frame: AudioFrame) -> list[RecognizedWord]:
        n, _delay, reason, hangs = self._behavior.next_call()
        words = self._take(frame.end_s)
        if hangs:
            await asyncio.Event().wait()
        if reason is not None:
            if words:
                self._log.warning(
                    "recognition lost words", stage="recognition", call=n, words=len(words)
                )
            raise EngineError(reason)
        return words

    async def finish(self, end_s: float) -> list[RecognizedWord]:
        _n, _delay, reason, hangs = self._behavior.next_call()
        if hangs:
            await asyncio.Event().wait()
        if reason is not None:
            raise EngineError(reason)
        out: list[RecognizedWord] = []
        ignored = 0
        while self._next < len(self._words):
            w = self._words[self._next]
            self._next += 1
            if w.start_s < end_s:
                out.append(RecognizedWord(w.text, w.start_s, min(w.end_s, end_s)))
            else:
                ignored += 1
        if ignored:
            self._log.warning(
                "script continues after the end of the audio; words ignored",
                stage="recognition",
                ignored_words=ignored,
                audio_end_s=round(end_s, 3),
            )
        return out


def make_script_recognition(options: dict[str, Any], ctx: EngineContext) -> ScriptRecognition:
    cfg = ScriptRecognitionConfig.model_validate(options)
    path = ctx.resolve(cfg.script)
    words = load_script(path)
    behavior = FakeBehavior(cfg, seed=ctx.seed, name="recognition", now=ctx.now)
    return ScriptRecognition(words, behavior, ctx)


# --- Translation ------------------------------------------------------------------------

_TOKEN = re.compile(r"^(\W*)(.*?)(\W*)$", re.DOTALL)


class WordlistTranslationConfig(FakeBehaviorConfig):
    wordlist: Path


class WordlistTranslation:
    """Fake translation word by word; unknown words pass through marked as ``[[word]]``."""

    def __init__(self, table: dict[str, str], behavior: FakeBehavior) -> None:
        self._table = table
        self._behavior = behavior

    def translate_text(self, text: str) -> str:
        out = []
        for token in text.split():
            match = _TOKEN.match(token)
            assert match is not None
            prefix, core, suffix = match.groups()
            if not core:
                out.append(token)
                continue
            target = self._table.get(core.casefold())
            out.append(f"{prefix}{target if target is not None else f'[[{core}]]'}{suffix}")
        return " ".join(out)

    async def translate(self, text: str, source_language: str, target_language: str) -> str:
        await self._behavior.run()
        return self.translate_text(text)


def load_wordlist(path: Path, source: str, target: str) -> dict[str, str]:
    field = "wordlist"
    data = load_yaml(path, field)
    if not isinstance(data, dict):
        raise ConfigError(field, f"{path}: expected a mapping with 'languages' and 'words'")
    languages = data.get("languages")
    words = data.get("words")
    if not (isinstance(languages, list) and len(languages) == 2):
        raise ConfigError(field, f"{path}: 'languages' must be a list of two languages")
    if not isinstance(words, dict):
        raise ConfigError(field, f"{path}: 'words' must be a mapping")
    pairs: list[tuple[str, str]] = []
    for key, value in words.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise ConfigError(
                field, f"{path}: entry {key!r}: {value!r}: both sides must be text (quote them)"
            )
        pairs.append((key, value))
    if [source, target] == languages:
        mapping = pairs
    elif [target, source] == languages:
        mapping = [(v, k) for k, v in pairs]
    else:
        raise ConfigError(
            field, f"{path}: covers {languages[0]}<->{languages[1]}, not {source}->{target}"
        )
    table: dict[str, str] = {}
    for src, tgt in mapping:
        table.setdefault(src.casefold(), tgt)
    return table


def make_wordlist_translation(options: dict[str, Any], ctx: EngineContext) -> WordlistTranslation:
    cfg = WordlistTranslationConfig.model_validate(options)
    table = load_wordlist(ctx.resolve(cfg.wordlist), ctx.source_language, ctx.target_language)
    behavior = FakeBehavior(cfg, seed=ctx.seed, name="translation", now=ctx.now)
    return WordlistTranslation(table, behavior)


# --- Speech synthesis -------------------------------------------------------------------


class ToneSynthesisConfig(FakeBehaviorConfig):
    chars_per_second: float = Field(default=14.0, gt=0)
    volume: float = Field(default=0.3, gt=0, le=1)


def _period(samples_per_period: int, amplitude: float) -> array[int]:
    n = samples_per_period
    return array("h", (int(amplitude * math.sin(2 * math.pi * i / n)) for i in range(n)))


def tone_audio(text: str, chars_per_second: float, volume: float = 0.3) -> AudioClip:
    """Clearly artificial speech: one tone per character (250-800 Hz), no silence.

    Built from repeated single periods, so it is fast enough to not add Lag in real time.
    """
    total = round(len(text) / chars_per_second * SAMPLE_RATE)
    samples: array[int] = array("h")
    if total == 0:
        return AudioClip(samples)
    amplitude = volume * 32767
    periods: dict[int, array[int]] = {}
    count = len(text)
    for k, ch in enumerate(text):
        start = round(k * total / count)
        length = round((k + 1) * total / count) - start
        n = 64 if ch.isspace() else 20 + ord(ch) % 24  # samples per period
        period = periods.get(n)
        if period is None:
            period = periods[n] = _period(n, amplitude)
        samples.extend((period * (length // n + 1))[:length])
    return AudioClip(samples)


class ToneSynthesis:
    """Fake speech synthesis: tones, duration = characters / chars_per_second."""

    def __init__(self, cfg: ToneSynthesisConfig, behavior: FakeBehavior) -> None:
        self._cfg = cfg
        self._behavior = behavior

    async def synthesize(self, text: str, language: str) -> AudioClip:
        await self._behavior.run()
        return tone_audio(text, self._cfg.chars_per_second, self._cfg.volume)


def make_tone_synthesis(options: dict[str, Any], ctx: EngineContext) -> ToneSynthesis:
    cfg = ToneSynthesisConfig.model_validate(options)
    behavior = FakeBehavior(cfg, seed=ctx.seed, name="synthesis", now=ctx.now)
    return ToneSynthesis(cfg, behavior)


# --- Language Channel without stages ----------------------------------------------------


class FakeChannelConfig(FakeBehaviorConfig):
    chars_per_second: float = Field(default=14.0, gt=0)
    volume: float = Field(default=0.3, gt=0, le=1)


class FakeChannel:
    """Fake Language Channel engine without stages (like a future speech-to-speech engine).

    It "speaks" the recognized text as tones; one Segment is one call.
    """

    def __init__(self, cfg: FakeChannelConfig, behavior: FakeBehavior) -> None:
        self._cfg = cfg
        self._behavior = behavior

    async def render(self, segment: Segment) -> ChannelOutput:
        await self._behavior.run()
        text = segment.text
        return ChannelOutput(
            audio=tone_audio(text, self._cfg.chars_per_second, self._cfg.volume), text=text
        )


def make_fake_channel(options: dict[str, Any], ctx: EngineContext) -> FakeChannel:
    cfg = FakeChannelConfig.model_validate(options)
    behavior = FakeBehavior(cfg, seed=ctx.seed, name="channel", now=ctx.now)
    return FakeChannel(cfg, behavior)
