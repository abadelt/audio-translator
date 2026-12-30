"""A simulated Listener for tests: gets a key from the Listener page and records what arrives."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
import urllib.request
from array import array
from dataclasses import dataclass, field
from typing import Any

from livekit import rtc

LOUD = 1000
"""Sample level that counts as sound (the fake speech is much louder, silence is 0)."""


def http_json(url: str, body: dict[str, Any] | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


@dataclass
class Received:
    at: float
    """time.monotonic() of arrival"""
    loud: bool
    samples: int


@dataclass
class SimListener:
    base_url: str
    channel: str = "en"
    room: rtc.Room = field(default_factory=rtc.Room)
    frames: list[Received] = field(default_factory=list)
    attributes: list[tuple[float, dict[str, str]]] = field(default_factory=list)
    disconnected_at: float | None = None
    token: dict[str, Any] = field(default_factory=dict)
    _reader: asyncio.Task[None] | None = None
    _changed: asyncio.Event = field(default_factory=asyncio.Event)

    async def connect(self) -> None:
        self.token = await asyncio.to_thread(
            http_json, self.base_url + "api/token", {"channel": self.channel}
        )
        subscribed = asyncio.Event()

        def on_track(track: rtc.Track, pub: rtc.RemoteTrackPublication, *_a: Any) -> None:
            if pub.name == self.channel:
                self._reader = asyncio.ensure_future(self._read(track))
                subscribed.set()

        def on_attributes(_changed: dict[str, str], participant: rtc.Participant) -> None:
            self.attributes.append((time.monotonic(), dict(participant.attributes)))
            self._changed.set()

        def on_disconnected(*_a: Any) -> None:
            self.disconnected_at = time.monotonic()

        self.room.on("track_subscribed", on_track)
        self.room.on("participant_attributes_changed", on_attributes)
        self.room.on("disconnected", on_disconnected)
        await self.room.connect(self.token["livekit_url"], self.token["token"])
        for p in self.room.remote_participants.values():
            self.attributes.append((time.monotonic(), dict(p.attributes)))
        await asyncio.wait_for(subscribed.wait(), 10)

    async def _read(self, track: rtc.Track) -> None:
        async for event in rtc.AudioStream(track, sample_rate=16000, num_channels=1):
            samples = array("h")
            samples.frombytes(bytes(event.frame.data))
            loud = max((abs(s) for s in samples), default=0) > LOUD
            self.frames.append(Received(time.monotonic(), loud, len(samples)))

    async def wait_for_state(self, key: str, value: str, within_s: float) -> bool:
        async def wait() -> None:
            while self.state(key) != value:
                self._changed.clear()
                await self._changed.wait()

        try:
            await asyncio.wait_for(wait(), within_s)
        except TimeoutError:
            return False
        return True

    def state(self, key: str) -> str | None:
        return self.attributes[-1][1].get(key) if self.attributes else None

    def first_attribute(self, key: str, value: str) -> float | None:
        for at, attrs in self.attributes:
            if attrs.get(key) == value:
                return at
        return None

    def loud_samples(self, since: float = 0.0) -> int:
        return sum(f.samples for f in self.frames if f.loud and f.at >= since)

    async def close(self) -> None:
        if self._reader is not None:
            self._reader.cancel()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self.room.disconnect(), 5)
