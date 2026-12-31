"""Audio input: one contract for files, local devices and (later) network sources."""

from __future__ import annotations

import asyncio
import contextlib
import math
from array import array
from collections import deque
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
from audio_translator.logs import SessionLog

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


class InputTimeline:
    """Keeps the time axis of a real device at the Session clock (AK-52, long Sessions).

    A device counts its own samples: blocks lost on the way (input overflow, a busy
    computer) and a device clock that runs a little slow or fast would let the input fall
    further and further behind the Session clock (or run ahead of it), never to catch up.
    ``place`` compares the arrival time of every block with its position on the input axis.
    The smallest lateness within ``WINDOW_S`` is the real delay without jitter. Above
    ``MAX_LATE_S`` the lost time is filled with silence, below ``-MAX_EARLY_S`` (device too
    fast) samples are dropped, both so that the delay is about zero again. The delay of
    the first block (the latency of the device) is taken over at once.
    """

    WINDOW_S = 1.0
    MAX_LATE_S = 0.06
    MAX_EARLY_S = 0.03

    def __init__(self) -> None:
        self.position = 0
        """Next sample index on the input time axis."""
        self._window: deque[tuple[float, float]] = deque()
        self._window_start: float | None = None
        self._drop = 0
        self.filled_s = 0.0
        self.dropped_s = 0.0

    def _reset_window(self, arrival_s: float) -> None:
        self._window.clear()
        self._window_start = arrival_s

    def place(self, arrival_s: float, chunk: array[int]) -> tuple[int, array[int], int]:
        """Where ``chunk`` (arrived at session time ``arrival_s``) goes on the input axis.

        Returns (silence samples to insert before it, the samples to keep, samples dropped).
        """
        first = self._window_start is None
        if first:
            self._window_start = arrival_s
        dropped = 0
        if self._drop:
            dropped = min(self._drop, len(chunk))
            chunk = chunk[dropped:]
            self._drop -= dropped
        lateness = arrival_s - (self.position + len(chunk)) / SAMPLE_RATE
        self._window.append((arrival_s, lateness))
        while self._window and self._window[0][0] < arrival_s - self.WINDOW_S:
            self._window.popleft()
        gap = 0
        assert self._window_start is not None
        if first or arrival_s - self._window_start >= self.WINDOW_S:
            # the first block: the delay of the device itself, at once (no "behind" start)
            floor = lateness if first else min(late for _, late in self._window)
            if floor > self.MAX_LATE_S:
                gap = round(floor * SAMPLE_RATE)
                self.filled_s += gap / SAMPLE_RATE
                self._reset_window(arrival_s)
            elif floor < -self.MAX_EARLY_S:
                self._drop = round(-floor * SAMPLE_RATE)
                more = min(self._drop, len(chunk))
                chunk = chunk[more:]
                self._drop -= more
                dropped += more
                self._reset_window(arrival_s)
        self.dropped_s += dropped / SAMPLE_RATE
        self.position += gap + len(chunk)
        return gap, chunk, dropped


class DeviceSource:
    """Local audio device (line feed or microphone) through sounddevice."""

    STALL_S = 2.0
    STATUS_LOG_S = 10.0
    """Callback problems (e.g. input overflow) are logged at most this often."""

    def __init__(self, device: int, name: str) -> None:
        self.device = device
        self.name = name
        self.log: SessionLog | None = None
        """Set by the Session: filled gaps, drops and callback problems are logged."""

    def _warn(self, msg: str, **fields: object) -> None:
        if self.log is not None:
            self.log.warning(msg, device=self.name, **fields)

    async def frames(self, clock: SessionClock) -> AsyncIterator[AudioFrame]:
        sd: Any = load_sounddevice()
        if sd is None:
            raise InputLostError("audio backend not available")
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[bytes, str, float] | None] = asyncio.Queue()

        def callback(indata: Any, _frames: int, _time: Any, status: Any) -> None:
            # the arrival time is taken here: a busy Session reads the queue later
            item = (bytes(indata), str(status) if status else "", loop.time())
            loop.call_soon_threadsafe(queue.put_nowait, item)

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
        timeline = InputTimeline()
        problems = 0
        problems_logged: float | None = None
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), self.STALL_S)
                except TimeoutError:
                    raise InputLostError(
                        f"audio device '{self.name}' disappeared (no audio for {self.STALL_S:g} s)"
                    ) from None
                if item is None:
                    raise InputLostError(f"audio device '{self.name}' disappeared")
                data, status, arrived = item
                arrival_s = clock.at(arrived)
                if status:
                    problems += 1
                    if problems_logged is None or arrival_s - problems_logged >= self.STATUS_LOG_S:
                        self._warn("audio input problem", status=status, count=problems)
                        problems_logged = arrival_s
                        problems = 0
                chunk = array("h")
                chunk.frombytes(data)
                at = timeline.position
                gap, chunk, dropped = timeline.place(arrival_s, chunk)
                if gap:
                    self._warn(
                        "audio input behind the session clock: lost time filled with silence",
                        at_s=round(at / SAMPLE_RATE, 3),
                        gap_ms=round(1000 * gap / SAMPLE_RATE),
                        filled_total_s=round(timeline.filled_s, 3),
                    )
                    for offset in range(0, gap, FRAME_SAMPLES):
                        n = min(FRAME_SAMPLES, gap - offset)
                        yield AudioFrame(
                            start_s=(at + offset) / SAMPLE_RATE,
                            samples=array("h", bytes(2 * n)),
                            filled=True,
                        )
                    at += gap
                if dropped:
                    self._warn(
                        "audio input ahead of the session clock: samples dropped",
                        at_s=round(at / SAMPLE_RATE, 3),
                        dropped_ms=round(1000 * dropped / SAMPLE_RATE),
                        dropped_total_s=round(timeline.dropped_s, 3),
                    )
                if chunk:
                    yield AudioFrame(start_s=at / SAMPLE_RATE, samples=chunk)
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
