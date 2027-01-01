"""Silero VAD (PROJ-6, AK-8, AK-9): speech and pauses, locally with the bundled ONNX model.

The model rates windows of 512 samples (32 ms at 16 kHz). Speech starts once
``min_speech_ms`` in a row are above ``threshold`` and ends once ``min_silence_ms`` in a row are
below ``threshold - 0.15``. One model call takes well under a millisecond, so it runs directly
in the event loop (this also keeps it usable with the simulated clock).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from audio_translator.audio import SAMPLE_RATE, AudioFrame
from audio_translator.engines.base import EngineContext, SpeechSpan
from audio_translator.errors import ConfigError, EngineError

MODEL_PATH = Path(__file__).parent / "data" / "silero_vad.onnx"
WINDOW = 512
CONTEXT = 64
WINDOW_S = WINDOW / SAMPLE_RATE


class SileroVadConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    threshold: float = Field(default=0.5, gt=0, lt=1)
    """Speech probability from which a window counts as speech."""
    min_speech_ms: float = Field(default=64, ge=0)
    """Speech must last this long to count (short clicks and knocks are not speech)."""
    min_silence_ms: float = Field(default=96, ge=0)
    """Speech ends after this much silence (short dips inside a word are bridged)."""
    model: Path | None = None
    """Another Silero ONNX model (default: the bundled v6.3)."""


class SileroVad:
    """VAD engine: returns the speech of each frame (input time axis)."""

    def __init__(self, cfg: SileroVadConfig, model_path: Path) -> None:
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        self._session = ort.InferenceSession(
            str(model_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._threshold = cfg.threshold
        self._off = max(cfg.threshold - 0.15, 0.01)
        self._min_speech = max(1, round(cfg.min_speech_ms / 1000 / WINDOW_S))
        self._min_silence = max(1, round(cfg.min_silence_ms / 1000 / WINDOW_S))
        self._sr = np.array(SAMPLE_RATE, dtype=np.int64)
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros(CONTEXT, dtype=np.float32)
        self._pending = np.zeros(0, dtype=np.float32)
        self._pending_start = 0.0
        self._expected: float | None = None
        self._speaking = False
        self._run = 0
        """Windows in a row that point to the other state (speech while silent, or vice versa)."""
        self._run_start = 0.0
        self._speech_start = 0.0

    def probability(self, window: np.ndarray[Any, np.dtype[np.float32]]) -> float:
        inp = np.concatenate([self._context, window])[np.newaxis, :]
        out, self._state = self._session.run(
            None, {"input": inp, "state": self._state, "sr": self._sr}
        )
        self._context = window[-CONTEXT:]
        return float(out[0][0])

    async def detect(self, frame: AudioFrame) -> SpeechSpan | None:
        if self._expected is not None and abs(frame.start_s - self._expected) > 0.002:
            # the input jumped (e.g. time a device lost): start the buffer anew
            self._pending = np.zeros(0, dtype=np.float32)
            self._pending_start = frame.start_s
        elif self._expected is None:
            self._pending_start = frame.start_s
        self._expected = frame.end_s
        samples = np.frombuffer(frame.samples.tobytes(), dtype=np.int16).astype(np.float32)
        self._pending = np.concatenate([self._pending, samples / 32768.0])
        first: float | None = None
        last = frame.start_s
        try:
            while len(self._pending) >= WINDOW:
                window = self._pending[:WINDOW]
                start = self._pending_start
                self._pending = self._pending[WINDOW:]
                self._pending_start = start + WINDOW_S
                span = self._step(self.probability(window), start)
                if span is not None:
                    first = span[0] if first is None else min(first, span[0])
                    last = max(last, span[1])
        except Exception as exc:  # onnxruntime errors: the stage fails, never the Session
            raise EngineError(f"Silero VAD failed: {type(exc).__name__}: {exc}") from None
        if first is None:
            return None
        return SpeechSpan(first, max(last, first))

    def _step(self, prob: float, start: float) -> tuple[float, float] | None:
        """One window: returns the speech it confirms (may reach back a few windows)."""
        end = start + WINDOW_S
        if not self._speaking:
            if prob >= self._threshold:
                if self._run == 0:
                    self._run_start = start
                self._run += 1
                if self._run >= self._min_speech:
                    self._speaking = True
                    self._run = 0
                    self._speech_start = self._run_start
                    return (self._run_start, end)
            else:
                self._run = 0
            return None
        if prob < self._off:
            if self._run == 0:
                self._run_start = start
            self._run += 1
            if self._run >= self._min_silence:
                self._speaking = False
                self._run = 0
            return None  # silence (or a short dip, bridged below once speech goes on)
        if self._run:
            span = (self._run_start, end)  # the dip was too short: it counts as speech
            self._run = 0
            return span
        return (start, end)


def make_silero_vad(options: dict[str, Any], ctx: EngineContext) -> SileroVad:
    cfg = SileroVadConfig.model_validate(options)
    path = ctx.resolve(cfg.model) if cfg.model is not None else MODEL_PATH
    if not path.is_file():
        raise ConfigError("model", f"file not found: {path}")
    try:
        return SileroVad(cfg, path)
    except ImportError:
        raise ConfigError("engine", "the Silero VAD needs onnxruntime (uv sync)") from None
    except Exception as exc:
        raise ConfigError("model", f"cannot load the Silero model {path}: {exc}") from None
