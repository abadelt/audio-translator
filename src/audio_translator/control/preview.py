"""Level of the selected recording device before the Session starts (PROJ-5, AK-21, EC-5/6).

The device is opened only to measure its level, while a view asks for it; after ``IDLE_S``
without a request, or before a Session starts, it is closed again. Nothing is stored or
passed on to engines or Listeners.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from audio_translator.audio import FRAME_S, SAMPLE_RATE
from audio_translator.devices import (
    INSTALL_HINT,
    SimulatedDevice,
    find_simulated,
    load_sounddevice,
    open_stream,
    resolve_device,
)
from audio_translator.errors import ConfigError
from audio_translator.inputs import FRAME_SAMPLES, SimulatedSignal
from audio_translator.levels import LevelMeter

IDLE_S = 10.0
RETRY_S = 1.0


@dataclass(frozen=True)
class PreviewTarget:
    kind: str
    """``simulated`` (AT_SIMULATED_DEVICES), ``device`` (sounddevice) or ``file_device``
    (a config's ``simulated_device`` input: a file played like a device)."""
    name: str
    path: Path | None = None


class LevelPreview:
    def __init__(self) -> None:
        self.target: PreviewTarget | None = None
        self.meter = LevelMeter()
        self.problem: str | None = None
        self.connected = False
        self._task: asyncio.Task[None] | None = None
        self._last_request = 0.0

    def want(self, target: PreviewTarget | None) -> None:
        """Keep measuring ``target`` (called with every level request)."""
        self._last_request = time.monotonic()
        if target == self.target and self._task is not None and not self._task.done():
            return
        self._cancel()
        self.target = target
        self.meter = LevelMeter()
        self.problem = None
        self.connected = False
        if target is not None:
            self._task = asyncio.create_task(self._run(target), name="level-preview")

    def _cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()
        self._task = None

    async def stop(self) -> None:
        task = self._task
        self._cancel()
        self.target = None
        if task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def snapshot(self) -> dict[str, Any]:
        return {
            "device": self.target.name if self.target else None,
            "connected": self.connected,
            "problem": self.problem,
            **self.meter.snapshot(),
        }

    def _idle(self) -> bool:
        return time.monotonic() - self._last_request > IDLE_S

    async def _run(self, target: PreviewTarget) -> None:
        try:
            if target.kind == "device":
                await self._run_device(target)
            else:
                await self._run_simulated(target)
        finally:
            self.connected = False
            if self.target == target:
                self._task = None
                self.target = None

    async def _run_simulated(self, target: PreviewTarget) -> None:
        loop = asyncio.get_running_loop()
        signal: SimulatedSignal | None = None
        checked = 0.0
        next_at = loop.time()
        while not self._idle():
            now = loop.time()
            if target.kind == "simulated" and now - checked >= 0.5:
                checked = now
                try:
                    device = await asyncio.to_thread(find_simulated, target.name, "input")
                except ConfigError:
                    signal = None
                    self._missing(target.name)
                    await asyncio.sleep(RETRY_S)
                    continue
                if signal is None:
                    signal = SimulatedSignal(device)
            elif signal is None:
                assert target.path is not None
                try:
                    signal = SimulatedSignal(SimulatedDevice(name=target.name, file=target.path))
                except ConfigError as exc:
                    self.problem = str(exc)
                    await asyncio.sleep(RETRY_S)
                    continue
            self.connected, self.problem = True, None
            self.meter.feed(signal.take(FRAME_SAMPLES))
            next_at = max(next_at + FRAME_S, now - 0.2)
            await asyncio.sleep(max(next_at - loop.time(), 0.0))

    def _missing(self, name: str) -> None:
        self.connected = False
        self.problem = f"The device '{name}' is not connected."
        self.meter = LevelMeter()

    async def _run_device(self, target: PreviewTarget) -> None:
        sd: Any = load_sounddevice()
        if sd is None:
            self.problem = f"Audio support is not installed: {INSTALL_HINT}."
            return
        loop = asyncio.get_running_loop()
        while not self._idle():
            try:
                # the device may have been plugged in since the last try (EC-5)
                index = await asyncio.to_thread(
                    resolve_device, target.name, "input", "input", refresh=True
                )
            except ConfigError:
                self._missing(target.name)
                await asyncio.sleep(RETRY_S)
                continue
            frames: asyncio.Queue[bytes | None] = asyncio.Queue()

            def callback(
                indata: Any, _n: int, _t: Any, _s: Any, q: asyncio.Queue[bytes | None] = frames
            ) -> None:
                loop.call_soon_threadsafe(q.put_nowait, bytes(indata))

            def finished(q: asyncio.Queue[bytes | None] = frames) -> None:
                loop.call_soon_threadsafe(q.put_nowait, None)

            try:
                stream = open_stream(
                    sd,
                    "input",
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=FRAME_SAMPLES,
                    device=index,
                    callback=callback,
                    finished_callback=finished,
                )
                stream.start()
            except Exception as exc:
                self.connected = False
                self.problem = (
                    f"Cannot open '{target.name}': {exc}. Check that the operating system "
                    "allows this program to use the microphone."
                )
                await asyncio.sleep(RETRY_S)
                continue
            try:
                self.connected, self.problem = True, None
                while not self._idle():
                    try:
                        data = await asyncio.wait_for(frames.get(), 2.0)
                    except TimeoutError:
                        data = None
                    if data is None:
                        self._missing(target.name)
                        break
                    chunk: array[int] = array("h")
                    chunk.frombytes(data)
                    self.meter.feed(chunk)
            finally:
                with contextlib.suppress(Exception):
                    stream.close(ignore_errors=True)
