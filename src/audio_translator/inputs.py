"""Audio input: one contract for files, local devices and (later) network sources."""

from __future__ import annotations

import asyncio
import contextlib
from array import array
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Protocol

from audio_translator.audio import FRAME_S, SAMPLE_RATE, AudioClip, AudioFrame, read_wav
from audio_translator.clock import SessionClock
from audio_translator.config import DeviceInput, FileInput, LoadedConfig, SimulatedDeviceInput
from audio_translator.devices import load_sounddevice, resolve_device
from audio_translator.errors import ConfigError, InputLostError

FRAME_SAMPLES = round(FRAME_S * SAMPLE_RATE)


class AudioSource(Protocol):
    """Delivers Source audio as 20 ms frames, each when it is 'live' on the session clock."""

    name: str

    def frames(self, clock: SessionClock) -> AsyncIterator[AudioFrame]: ...


class FileSource:
    """Plays a file in real time (on the session clock)."""

    def __init__(self, clip: AudioClip, name: str, disconnect_after_s: float | None = None):
        self.clip = clip
        self.name = name
        self.disconnect_after_s = disconnect_after_s

    @property
    def duration_s(self) -> float:
        return self.clip.duration_s

    async def frames(self, clock: SessionClock) -> AsyncIterator[AudioFrame]:
        samples = self.clip.samples
        for offset in range(0, len(samples), FRAME_SAMPLES):
            chunk = samples[offset : offset + FRAME_SAMPLES]
            frame = AudioFrame(start_s=offset / SAMPLE_RATE, samples=chunk)
            if self.disconnect_after_s is not None and frame.end_s > self.disconnect_after_s:
                await clock.sleep_until(self.disconnect_after_s)
                raise InputLostError(
                    f"audio device '{self.name}' disappeared at {self.disconnect_after_s:g} s"
                )
            await clock.sleep_until(frame.end_s)
            yield frame


class DeviceSource:
    """Local audio device (line feed or microphone) through sounddevice."""

    STALL_S = 2.0

    def __init__(self, device: int, name: str) -> None:
        self.device = device
        self.name = name

    async def frames(self, clock: SessionClock) -> AsyncIterator[AudioFrame]:
        sd: Any = load_sounddevice()
        if sd is None:
            raise InputLostError("audio backend not available")
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[bytes | None] = asyncio.Queue()

        def callback(indata: Any, _frames: int, _time: Any, _status: Any) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, bytes(indata))

        def finished() -> None:
            loop.call_soon_threadsafe(queue.put_nowait, None)

        try:
            stream = sd.RawInputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="int16",
                blocksize=FRAME_SAMPLES,
                device=self.device,
                callback=callback,
                finished_callback=finished,
            )
            stream.start()
        except Exception as exc:
            raise InputLostError(f"cannot open audio device '{self.name}': {exc}") from exc
        received = 0
        try:
            while True:
                try:
                    data = await asyncio.wait_for(queue.get(), self.STALL_S)
                except TimeoutError:
                    raise InputLostError(
                        f"audio device '{self.name}' disappeared (no audio for {self.STALL_S:g} s)"
                    ) from None
                if data is None:
                    raise InputLostError(f"audio device '{self.name}' disappeared")
                chunk = array("h")
                chunk.frombytes(data)
                yield AudioFrame(start_s=received / SAMPLE_RATE, samples=chunk)
                received += len(chunk)
        finally:
            with contextlib.suppress(Exception):  # device may already be gone
                stream.close(ignore_errors=True)


def build_source(loaded: LoadedConfig, simulated_clock: bool) -> FileSource | DeviceSource:
    """Create the input from the config; every problem is a ConfigError (nothing started yet)."""
    spec = loaded.config.input
    if isinstance(spec, FileInput | SimulatedDeviceInput):
        path = loaded.resolve(spec.path)
        clip = _load_clip(path)
        if isinstance(spec, SimulatedDeviceInput):
            return FileSource(clip, f"simulated:{path.name}", spec.disconnect_after_s)
        return FileSource(clip, str(path))
    assert isinstance(spec, DeviceInput)
    index = resolve_device(spec.device, "input", "input.device")
    if simulated_clock:
        raise ConfigError("input.type", "a real audio device cannot run with the simulated clock")
    return DeviceSource(index, str(spec.device))


def _load_clip(path: Path) -> AudioClip:
    if not path.is_file():
        raise ConfigError("input.path", f"file not found: {path}")
    try:
        return read_wav(path)
    except (OSError, ValueError) as exc:
        raise ConfigError("input.path", f"{path}: {exc}") from None
