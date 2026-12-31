"""Outputs of a Language Channel: audio file on the input time axis, optional speaker."""

from __future__ import annotations

from array import array
from pathlib import Path
from typing import Any, Protocol

from audio_translator.audio import SAMPLE_RATE, WavStreamWriter
from audio_translator.devices import load_sounddevice, open_stream, resolve_device


class OutputSink(Protocol):
    def write(self, at_s: float, samples: array[int]) -> None:
        """Play ``samples`` starting at session time ``at_s``."""
        ...

    def close(self, end_s: float) -> None: ...


class WavFileSink:
    """Writes the channel audio so that sample position = session time; silence in between."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._writer = WavStreamWriter(path)

    def write(self, at_s: float, samples: array[int]) -> None:
        target = round(at_s * SAMPLE_RATE)
        if target > self._writer.samples_written + 1:  # 1 sample tolerance for rounding
            self._writer.pad_to(target)
        self._writer.write(samples)

    def close(self, end_s: float) -> None:
        try:
            self._writer.pad_to(round(end_s * SAMPLE_RATE))
        finally:
            self._writer.close()


class SpeakerSink:
    """Live playback on a local audio device (checked manually, AK-23)."""

    def __init__(self, device: int) -> None:
        sd: Any = load_sounddevice()
        assert sd is not None
        self._stream = open_stream(
            sd, "output", samplerate=SAMPLE_RATE, channels=1, dtype="int16", device=device
        )
        self._stream.start()

    def write(self, at_s: float, samples: array[int]) -> None:
        self._stream.write(samples.tobytes())

    def close(self, end_s: float) -> None:
        try:
            self._stream.stop()
        finally:
            self._stream.close()


def check_speaker(spec: str | int | None, simulated_clock: bool) -> int | str | None:
    """Validate ``output.speaker`` before anything starts."""
    from audio_translator.errors import ConfigError

    if spec is None or spec == "simulated":
        return spec
    if simulated_clock:
        raise ConfigError("output.speaker", "a real speaker cannot run with the simulated clock")
    return resolve_device(spec, "output", "output.speaker")


def open_speaker(spec: int | str, records_dir: Path) -> OutputSink:
    if spec == "simulated":
        return WavFileSink(records_dir / "speaker-simulated.wav")
    assert isinstance(spec, int)
    return SpeakerSink(spec)
