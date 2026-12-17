"""PROJ-1 fake engines: AK-12 to AK-18, EC-5."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from helpers import WORDLIST

from audio_translator.audio import FRAME_S, SAMPLE_RATE, AudioFrame
from audio_translator.clock import VirtualTimeEventLoop
from audio_translator.engines.base import EngineContext, RecognizedWord
from audio_translator.engines.behavior import FakeBehavior, FakeBehaviorConfig
from audio_translator.engines.fakes import (
    ScriptRecognition,
    WordlistTranslation,
    load_wordlist,
    tone_audio,
)
from audio_translator.errors import EngineError
from audio_translator.logs import SessionLog


def in_virtual_time[T](factory: Callable[[], Awaitable[T]]) -> T:
    async def main() -> T:
        return await factory()

    with asyncio.Runner(loop_factory=VirtualTimeEventLoop) as runner:
        return runner.run(main())


def behavior(now: Callable[[], float] = lambda: 0.0, seed: int = 1, **cfg: Any) -> FakeBehavior:
    return FakeBehavior(FakeBehaviorConfig(**cfg), seed=seed, name="t", now=now)


def ctx() -> EngineContext:
    return EngineContext(
        stage="recognition",
        base_dir=Path("."),
        seed=1,
        source_language="de",
        target_language="en",
        stage_timeout_s=4.0,
        now=lambda: 0.0,
        log=SessionLog(),
    )


def frames(duration_s: float) -> list[AudioFrame]:
    n = round(FRAME_S * SAMPLE_RATE)
    from array import array

    return [
        AudioFrame(k * FRAME_S, array("h", bytes(2 * n)))
        for k in range(round(duration_s / FRAME_S))
    ]


def test_ak12_recognition_emits_each_word_not_before_its_end() -> None:
    words = [RecognizedWord("Guten", 0.5, 1.03), RecognizedWord("Morgen,", 1.1, 1.71)]
    rec = ScriptRecognition(words, behavior(), ctx())

    async def run() -> list[tuple[float, str]]:
        out = []
        for frame in frames(3.0):
            for w in await rec.feed(frame):
                out.append((frame.end_s, w.text))
        return out

    emitted = asyncio.run(run())
    assert [t for _, t in emitted] == ["Guten", "Morgen,"]
    for (at, _), w in zip(emitted, words, strict=True):
        assert w.end_s <= at < w.end_s + FRAME_S + 1e-9


def translator(source: str = "de", target: str = "en") -> WordlistTranslation:
    return WordlistTranslation(load_wordlist(WORDLIST, source, target), behavior())


def test_ak13_translation_word_by_word() -> None:
    tr = translator()
    assert tr.translate_text("Guten Morgen, liebe Kollegen.") == "good morning, dear colleagues."
    assert tr.translate_text("Ich sehe Anna.") == "I [[sehe]] [[Anna]]."


def test_ak13_reverse_direction_en_de() -> None:
    assert translator("en", "de").translate_text("good morning, dear team.") == (
        "Guten Morgen, liebe Team."
    )


def test_ec5_segment_only_with_unknown_words_is_passed_through_marked() -> None:
    assert translator().translate_text("Xylofon Quark!") == "[[Xylofon]] [[Quark]]!"


def test_ak14_tone_synthesis_duration_and_audible() -> None:
    clip = tone_audio("a" * 14 + " " + "b" * 13, chars_per_second=14)  # 28 characters
    assert abs(clip.duration_s - 2.0) <= 0.05
    window = SAMPLE_RATE // 20
    for start in range(0, len(clip.samples) - window, window):
        part = clip.samples[start : start + window]
        rms = math.sqrt(sum(s * s for s in part) / len(part))
        assert rms > 3000, f"silence at {start / SAMPLE_RATE:.2f} s"


def test_ak15_extra_delay_of_500_ms() -> None:
    async def measure(**cfg: Any) -> float:
        b = behavior(**cfg)
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await b.run()
        return loop.time() - t0

    assert in_virtual_time(lambda: measure()) == pytest.approx(0.0, abs=0.001)
    assert in_virtual_time(lambda: measure(delay_ms=500)) == pytest.approx(0.5, abs=0.02)


def test_ak15_extra_delay_real_clock() -> None:
    async def measure() -> float:
        b = behavior(delay_ms=500)
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await b.run()
        return loop.time() - t0

    assert asyncio.run(measure()) == pytest.approx(0.5, abs=0.02)


def test_ak15_jitter_is_reproducible_with_the_seed() -> None:
    def delays(seed: int) -> list[float]:
        b = behavior(seed=seed, delay_ms=100, jitter_ms=300)
        return [b.next_call()[1] for _ in range(10)]

    assert delays(3) == delays(3)
    assert delays(3) != delays(4)
    assert all(0.1 <= d <= 0.4 for d in delays(3))


def test_ak16_every_third_call_fails() -> None:
    async def run() -> list[int]:
        b = behavior(fail_every=3)
        failed = []
        for n in range(1, 10):
            try:
                await b.run()
            except EngineError:
                failed.append(n)
        return failed

    assert asyncio.run(run()) == [3, 6, 9]


def test_ak17_outage_from_second_10() -> None:
    clock = {"t": 0.0}
    b = behavior(now=lambda: clock["t"], fail_from_s=10)
    results = []
    for t in [0.0, 5.0, 9.99, 10.0, 12.0, 30.0]:
        clock["t"] = t
        results.append(b.next_call()[2] is not None)
    assert results == [False, False, False, True, True, True]


def test_ak18_hanging_engine_never_answers() -> None:
    async def run() -> bool:
        try:
            await asyncio.wait_for(behavior(hang=True).run(), 1000)
        except TimeoutError:
            return True
        return False

    assert in_virtual_time(run) is True
