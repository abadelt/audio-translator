"""Mistral speech synthesis (PROJ-6): Voxtral TTS as a PCM stream (AK-46).

The service sends 24 kHz float32 PCM in Server-Sent Events; each piece is converted to the
pipeline's 16 kHz 16 bit and handed on at once, so playback starts with the first tone.
"""

from __future__ import annotations

import base64
import json
import time
from array import array
from collections.abc import AsyncIterator
from typing import Any

import aiohttp
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from audio_translator.audio import SAMPLE_RATE, AudioClip
from audio_translator.costs import PRICE_SYNTHESIS_EUR_PER_MCHAR, CostMeter
from audio_translator.engines.base import EngineContext
from audio_translator.engines.mistral.common import (
    HttpClient,
    MistralError,
    api_key,
    budget_reached,
    check_endpoint,
    connection_error,
    endpoint,
    missing_key,
    problem,
    read_error,
)
from audio_translator.errors import EngineError

STAGE = "synthesis"
PATH = "/v1/audio/speech"
DEFAULT_MODEL = "voxtral-mini-tts-3-1"
DEFAULT_VOICES = {"en": "voice_1786", "de": "voice_3158"}
"""Sky (British English) and Jonas (German), chosen by the Product Owner (AK-4)."""
SOURCE_RATE = 24_000


class MistralSynthesisConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(default=DEFAULT_MODEL, min_length=1)
    voices: dict[str, str] = Field(default_factory=lambda: dict(DEFAULT_VOICES))
    """Voice per Target Language (``voice_id``)."""
    voice: str | None = Field(default=None, min_length=1)
    """One voice for every language (overrides ``voices``)."""
    price_eur_per_million_chars: float = Field(default=PRICE_SYNTHESIS_EUR_PER_MCHAR, ge=0)
    volume: float = Field(default=1.0, gt=0, le=2)


class Resampler:
    """24 kHz float32 → 16 kHz int16, piece by piece without clicks between pieces."""

    def __init__(self, source_rate: int = SOURCE_RATE, target_rate: int = SAMPLE_RATE) -> None:
        self._step = source_rate / target_rate
        self._buf = np.zeros(0, dtype=np.float64)
        self._pos = 0.0
        """Position of the next output sample in ``_buf`` (in source samples)."""

    def feed(
        self, samples: np.ndarray[Any, np.dtype[np.float32]], volume: float = 1.0
    ) -> array[int]:
        self._buf = np.concatenate([self._buf, samples.astype(np.float64)])
        last = len(self._buf) - 1
        if last < 1 or self._pos > last - 1:
            return array("h")
        count = int((last - 1 - self._pos) // self._step) + 1
        points = self._pos + self._step * np.arange(count)
        out = np.interp(points, np.arange(len(self._buf)), self._buf)
        self._pos += self._step * count
        drop = int(self._pos) - 1
        if drop > 0:
            self._buf = self._buf[drop:]
            self._pos -= drop
        pcm = np.clip(np.round(out * volume * 32767.0), -32768, 32767).astype("<i2")
        return array("h", pcm.tobytes())


def decode_pcm(data: str) -> np.ndarray[Any, np.dtype[np.float32]]:
    raw = base64.b64decode(data)
    return np.frombuffer(raw[: len(raw) - len(raw) % 4], dtype="<f4")


class MistralSynthesis:
    def __init__(self, cfg: MistralSynthesisConfig, ctx: EngineContext) -> None:
        self.cfg = cfg
        self._costs: CostMeter | None = ctx.costs
        self._http = HttpClient()
        self._target = ctx.target_language
        if self._costs is not None:
            self._costs.register(STAGE)

    def voice_for(self, language: str) -> str:
        if self.cfg.voice:
            return self.cfg.voice
        return self.cfg.voices.get(language) or DEFAULT_VOICES.get(language, "voice_1786")

    def _payload(self, text: str, language: str) -> dict[str, Any]:
        return {
            "model": self.cfg.model,
            "input": text,
            "voice_id": self.voice_for(language),
            "response_format": "pcm",
            "stream": True,
        }

    def _count(self, text: str) -> None:
        if self._costs is not None:
            chars = float(len(text))
            self._costs.add(
                STAGE, chars * self.cfg.price_eur_per_million_chars / 1e6, characters=chars
            )

    async def stream(self, text: str, language: str) -> AsyncIterator[AudioClip]:
        """Pieces of speech as they arrive; raises MistralError/EngineError on a break-off."""
        key = api_key()
        if key is None:
            raise missing_key()
        if self._costs is not None and not self._costs.allow():
            raise budget_reached()
        resampler = Resampler()
        done = False
        try:
            async with self._http.session().post(
                endpoint() + PATH,
                json=self._payload(text, language),
                headers=self._http.headers(key),
            ) as response:
                if response.status != 200:
                    raise await read_error(response)
                self._count(text)  # accepted: Mistral bills the characters
                async for raw in response.content:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line.removeprefix("data:").strip()
                    if not payload or payload == "[DONE]":
                        continue
                    try:
                        event = json.loads(payload)
                    except ValueError:
                        continue
                    kind = event.get("type") if isinstance(event, dict) else None
                    if kind == "speech.audio.delta":
                        pcm = resampler.feed(
                            decode_pcm(str(event.get("audio_data", ""))), self.cfg.volume
                        )
                        if pcm:
                            yield AudioClip(pcm)
                    elif kind == "speech.audio.done":
                        done = True
                        break
                    elif kind == "error" or (isinstance(event, dict) and "error" in event):
                        raise MistralError(
                            "speech synthesis failed", kind="segment", detail=str(event)[:200]
                        )
        except (MistralError, EngineError):
            raise
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            raise connection_error(exc) from None
        if not done:
            raise MistralError("speech synthesis broke off", kind="unreachable")

    async def synthesize(self, text: str, language: str) -> AudioClip:
        samples: array[int] = array("h")
        async for piece in self.stream(text, language):
            samples.extend(piece.samples)
        return AudioClip(samples)

    async def check(self) -> None:
        """A tiny real request (AK-15): key, credit, model and voice of the Target Language."""
        voice = self.voice_for(self._target)
        started = time.monotonic()
        try:
            async for _piece in self.stream("OK", self._target):
                pass
        except MistralError as exc:
            extra = ""
            if exc.cause == "voice not available":
                extra = f"Voice '{voice}'."
            elif exc.cause == "model not available":
                extra = f"Model '{self.cfg.model}'."
            raise problem(STAGE, exc, extra) from None
        del started

    async def aclose(self) -> None:
        await self._http.aclose()


def make_mistral_synthesis(options: dict[str, Any], ctx: EngineContext) -> MistralSynthesis:
    cfg = MistralSynthesisConfig.model_validate(options)
    check_endpoint()
    return MistralSynthesis(cfg, ctx)
