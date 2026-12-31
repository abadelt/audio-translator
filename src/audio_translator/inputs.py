"""Audio input: one contract for files, local devices and (later) network sources."""

from __future__ import annotations

import asyncio
import contextlib
import math
from array import array
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Protocol

from audio_translator.audio import FRAME_S, SAMPLE_RATE, AudioClip, AudioFrame, read_wav
from audio_translator.clock import SessionClock
from audio_translator.config import DeviceInput, FileInput, LoadedConfig, SimulatedDeviceInput
from audio_translator.devices import (
    SimulatedDevice,
    find_simulated,
    load_sounddevice,
    open_stream,
    resolve_device,
    simulated_devices_path,
)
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
            stream = open_stream(
                sd,
                "input",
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


class SimulatedSignal:
    """The sound of a simulated device, sample by sample, endless (file looped)."""

    def __init__(self, device: SimulatedDevice) -> None:
        self._pos = 0
        self._clip: array[int]
        if device.signal == "file":
            assert device.file is not None
            self._clip = _load_clip(device.file, "device").samples or array("h", [0])
        elif device.signal == "silence":
            self._clip = array("h", [0]) * SAMPLE_RATE
        else:  # a 440 Hz tone, one second (whole periods) looped
            amplitude = min(32767.0, 32768.0 * 10 ** (device.level_dbfs / 20))
            self._clip = array(
                "h",
                (
                    round(amplitude * math.sin(2 * math.pi * 440 * i / SAMPLE_RATE))
                    for i in range(SAMPLE_RATE)
                ),
            )

    def take(self, n: int) -> array[int]:
        out: array[int] = array("h")
        while len(out) < n:
            piece = self._clip[self._pos : self._pos + n - len(out)]
            out.extend(piece)
            self._pos = (self._pos + len(piece)) % len(self._clip)
        return out


class SimulatedDeviceSource:
    """A device from ``AT_SIMULATED_DEVICES`` played live; gone when removed from the file."""

    CHECK_S = 0.5

    def __init__(self, device: SimulatedDevice) -> None:
        self.device = device
        self.name = device.name

    def connected(self) -> bool:
        try:
            find_simulated(self.name, "input.device")
        except ConfigError:
            return False
        return True

    async def frames(self, clock: SessionClock) -> AsyncIterator[AudioFrame]:
        try:
            signal = SimulatedSignal(self.device)
        except ConfigError as exc:
            raise InputLostError(f"cannot open audio device '{self.name}': {exc}") from None
        offset = 0
        checked = 0.0
        while True:
            frame = AudioFrame(start_s=offset / SAMPLE_RATE, samples=signal.take(FRAME_SAMPLES))
            await clock.sleep_until(frame.end_s)
            if frame.end_s - checked >= self.CHECK_S:
                checked = frame.end_s
                if not await asyncio.to_thread(self.connected):
                    raise InputLostError(f"audio device '{self.name}' disappeared")
            yield frame
            offset += FRAME_SAMPLES


def build_source(
    loaded: LoadedConfig, simulated_clock: bool
) -> FileSource | DeviceSource | SimulatedDeviceSource:
    """Create the input from the config; every problem is a ConfigError (nothing started yet)."""
    spec = loaded.config.input
    if isinstance(spec, FileInput | SimulatedDeviceInput):
        path = loaded.resolve(spec.path)
        clip = _load_clip(path)
        if isinstance(spec, SimulatedDeviceInput):
            return FileSource(clip, f"simulated:{path.name}", spec.disconnect_after_s)
        return FileSource(clip, str(path))
    assert isinstance(spec, DeviceInput)
    if simulated_devices_path() is not None:
        if simulated_clock:
            raise ConfigError(
                "input.type", "a real audio device cannot run with the simulated clock"
            )
        return SimulatedDeviceSource(find_simulated(spec.device, "input.device"))
    index = resolve_device(spec.device, "input", "input.device")
    if simulated_clock:
        raise ConfigError("input.type", "a real audio device cannot run with the simulated clock")
    return DeviceSource(index, str(spec.device))


def _load_clip(path: Path, field: str = "input.path") -> AudioClip:
    if not path.is_file():
        raise ConfigError(field, f"file not found: {path}")
    try:
        return read_wav(path)
    except (OSError, ValueError) as exc:
        raise ConfigError(field, f"{path}: {exc}") from None
