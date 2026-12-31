"""Audio primitives: 16 kHz mono 16-bit PCM clips, WAV reading with conversion, WAV writing."""

from __future__ import annotations

import wave
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

SAMPLE_RATE = 16_000
"""Internal sample rate of the pipeline (Hz). All audio is mono, signed 16 bit."""

FRAME_S = 0.02
"""Length of one input AudioFrame in seconds (20 ms)."""


class AudioFormatError(ValueError):
    """The audio file cannot be read or converted."""


def _empty() -> array[int]:
    return array("h")


@dataclass
class AudioClip:
    """A piece of mono 16-bit audio at ``SAMPLE_RATE``."""

    samples: array[int] = field(default_factory=_empty)
    sample_rate: int = SAMPLE_RATE

    @property
    def duration_s(self) -> float:
        return len(self.samples) / self.sample_rate


@dataclass(frozen=True)
class AudioFrame:
    """A short piece of Source audio; ``start_s`` is its position on the input time axis."""

    start_s: float
    samples: array[int]
    filled: bool = False
    """Silence for time a real device lost (blocks lost, slow clock): never 'behind'."""

    @property
    def duration_s(self) -> float:
        return len(self.samples) / SAMPLE_RATE

    @property
    def end_s(self) -> float:
        return self.start_s + self.duration_s


def read_wav(path: Path) -> AudioClip:
    """Read a PCM WAV file and convert it to 16 kHz mono 16 bit."""
    try:
        with wave.open(str(path), "rb") as reader:
            channels = reader.getnchannels()
            width = reader.getsampwidth()
            rate = reader.getframerate()
            data = reader.readframes(reader.getnframes())
    except (wave.Error, EOFError) as exc:
        raise AudioFormatError(
            f"unsupported audio format ({exc}); expected a PCM WAV file"
        ) from exc
    samples = _to_int16(data, width)
    if channels > 1:
        samples = _mix_down(samples, channels)
    if rate != SAMPLE_RATE:
        samples = _resample(samples, rate, SAMPLE_RATE)
    return AudioClip(samples)


def _to_int16(data: bytes, width: int) -> array[int]:
    if width == 2:
        out = array("h")
        out.frombytes(data[: len(data) - len(data) % 2])
        return out
    if width == 1:
        return array("h", ((b - 128) << 8 for b in data))
    if width in (3, 4):
        # keep the two most significant bytes of each little-endian sample
        count = len(data) // width
        buf = bytearray(count * 2)
        buf[0::2] = data[width - 2 :: width][:count]
        buf[1::2] = data[width - 1 :: width][:count]
        out = array("h")
        out.frombytes(bytes(buf))
        return out
    raise AudioFormatError(f"unsupported sample width: {width * 8} bit")


def _mix_down(samples: array[int], channels: int) -> array[int]:
    count = len(samples) // channels
    parts = [samples[c::channels][:count] for c in range(channels)]
    return array("h", (sum(values) // channels for values in zip(*parts, strict=True)))


def _resample(samples: array[int], source_rate: int, target_rate: int) -> array[int]:
    if not samples:
        return array("h")
    count = round(len(samples) * target_rate / source_rate)
    step = source_rate / target_rate
    last = len(samples) - 1
    out = array("h", bytes(2 * count))
    for i in range(count):
        pos = i * step
        j = int(pos)
        if j >= last:
            out[i] = samples[last]
            continue
        frac = pos - j
        out[i] = int(samples[j] + (samples[j + 1] - samples[j]) * frac)
    return out


def write_wav(path: Path, clip: AudioClip) -> None:
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(clip.sample_rate)
        writer.writeframes(clip.samples.tobytes())


class WavStreamWriter:
    """WAV file that is written piece by piece and stays a valid file after every write."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._file: BinaryIO = path.open("wb")
        self._writer = wave.open(self._file, "wb")  # noqa: SIM115 - closed in close()
        self._writer.setnchannels(1)
        self._writer.setsampwidth(2)
        self._writer.setframerate(SAMPLE_RATE)
        self._writer.writeframes(b"")
        self._file.flush()
        self.samples_written = 0
        self._closed = False

    def write(self, samples: array[int]) -> None:
        if not samples:
            return
        self._writer.writeframes(samples.tobytes())
        self._file.flush()
        self.samples_written += len(samples)

    def pad_to(self, sample_index: int) -> None:
        """Write silence up to ``sample_index`` (exclusive)."""
        missing = sample_index - self.samples_written
        chunk = SAMPLE_RATE * 10
        while missing > 0:
            n = min(missing, chunk)
            self.write(array("h", bytes(2 * n)))
            missing -= n

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._writer.close()
        finally:
            self._file.close()
