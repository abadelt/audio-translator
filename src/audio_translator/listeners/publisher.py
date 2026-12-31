"""Sends the Language Channels to LiveKit: one audio track per channel, state as attributes.

The Session writes audio into a :class:`ChannelFeed` (an output like the WAV file). A pump
hands it to LiveKit in real time, ``LEAD_S`` behind the Session clock, and fills gaps with
silence, so audio flows without a break (Listeners detect a lost connection by missing
packets, AK-27). While LiveKit is unavailable the audio is dropped, never queued: Listeners
always hear the live position (AK-18, AK-29). Connection problems never reach the Session
(AK-28).
"""

from __future__ import annotations

import asyncio
import contextlib
from array import array
from collections.abc import Callable
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from audio_translator.audio import SAMPLE_RATE
from audio_translator.logs import SessionLog

if TYPE_CHECKING:
    from livekit import rtc

FRAME = SAMPLE_RATE // 100
"""10 ms per frame handed to LiveKit."""
LEAD_S = 0.1
"""The pump stays this far behind the Session clock: late writes (Passthrough) still fit."""
MAX_BEHIND_S = 0.5
"""If the pump falls further behind (event loop busy), it skips ahead to the live position."""
END_GRACE_S = 0.5
"""After the last audio is sent and before the pages hear "ended" (AK-30)."""
RETRY_S = 2.0
CONNECT_TIMEOUT_S = 5.0
PUBLISHER_IDENTITY = "audio-translator"
TOKEN_TTL = timedelta(hours=24)


def failure_reason(exc: BaseException) -> str:
    """A readable reason for a failed connection, never empty (e.g. TimeoutError has no text)."""
    if isinstance(exc, TimeoutError):
        return (
            f"no answer within {CONNECT_TIMEOUT_S:g} s (the server or its WebRTC ports "
            f"are not reachable)"
        )
    return str(exc) or type(exc).__name__


class ChannelFeed:
    """Audio of one Language Channel on the Session time axis, waiting to be sent."""

    def __init__(self) -> None:
        self._buf: array[int] = array("h")
        self._base = 0
        """Sample index (Session time axis) of ``_buf[0]``: everything before it is sent."""
        self.end: int | None = None
        """Set by :meth:`close`: nothing after this sample index will come."""

    @property
    def position(self) -> int:
        return self._base

    def write(self, at_s: float, samples: array[int]) -> None:
        start = round(at_s * SAMPLE_RATE)
        if start < self._base:  # too late (already sent as silence): drop that part
            samples = samples[self._base - start :]
            start = self._base
        if not samples:
            return
        offset = start - self._base
        missing = offset + len(samples) - len(self._buf)
        if missing > 0:
            self._buf.extend(array("h", bytes(2 * missing)))
        self._buf[offset : offset + len(samples)] = samples

    def take(self, until: int) -> array[int] | None:
        """The next 10 ms frame if it is due (``until``: due sample index), else None."""
        if self._base + FRAME > until:
            return None
        frame = self._buf[:FRAME]
        del self._buf[:FRAME]
        if len(frame) < FRAME:
            frame.extend(array("h", bytes(2 * (FRAME - len(frame)))))
        self._base += FRAME
        return frame

    def skip_to(self, index: int) -> None:
        drop = index - self._base
        if drop <= 0:
            return
        del self._buf[:drop]
        self._base = index

    def close(self, end_s: float) -> None:
        self.end = max(round(end_s * SAMPLE_RATE), self._base + len(self._buf))

    @property
    def drained(self) -> bool:
        return self.end is not None and self._base >= self.end


class LiveKitSink:
    """Output of the Session (like the WAV file): writes into the channel's feed."""

    def __init__(self, feed: ChannelFeed) -> None:
        self.feed = feed

    def write(self, at_s: float, samples: array[int]) -> None:
        self.feed.write(at_s, samples)

    def close(self, end_s: float) -> None:
        self.feed.close(end_s)


class Publisher:
    """The Session's participant in the LiveKit room of the Session."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        api_secret: str,
        room: str,
        channels: list[str],
        log: SessionLog,
        now: Callable[[], float] | None = None,
    ) -> None:
        self._url = url
        self._key = api_key
        self._secret = api_secret
        self.room_name = room
        self.channels = channels
        self.feeds = {c: ChannelFeed() for c in channels}
        self._log = log
        self.now: Callable[[], float] = now or (lambda: 0.0)
        """Session clock; set once the Session exists (audio flows once it runs)."""
        self._attributes: dict[str, str] = {"session": "running"}
        self._attributes.update({f"channel.{c}": "live" for c in channels})
        self._room: rtc.Room | None = None
        self._sources: dict[str, rtc.AudioSource] = {}
        self._connected = False
        self._lost_logged = False
        self._closing = False
        self._dropped = asyncio.Event()
        self._attr_dirty = asyncio.Event()
        self._drained = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    @property
    def url(self) -> str:
        return self._url

    @property
    def api_key(self) -> str:
        return self._key

    @property
    def api_secret(self) -> str:
        return self._secret

    @property
    def identity(self) -> str:
        return PUBLISHER_IDENTITY

    @property
    def connected(self) -> bool:
        return self._connected

    # --- tokens -----------------------------------------------------------------------

    def _token(self) -> str:
        from livekit import api

        grants = api.VideoGrants(
            room_join=True,
            room=self.room_name,
            can_publish=True,
            can_subscribe=False,
            can_publish_data=False,
            can_update_own_metadata=True,  # needed for the state attributes
        )
        return (
            api.AccessToken(self._key, self._secret)
            .with_identity(PUBLISHER_IDENTITY)
            .with_name("Audio Translator")
            .with_grants(grants)
            .with_ttl(TOKEN_TTL)
            .to_jwt()
        )

    def listener_token(self, identity: str) -> str:
        """Listen only: no audio, no data, hidden from everyone else (AK-34)."""
        from livekit import api

        grants = api.VideoGrants(
            room_join=True,
            room=self.room_name,
            can_publish=False,
            can_subscribe=True,
            can_publish_data=False,
            can_update_own_metadata=False,
            hidden=True,
        )
        return (
            api.AccessToken(self._key, self._secret)
            .with_identity(identity)
            .with_grants(grants)
            .with_ttl(TOKEN_TTL)
            .to_jwt()
        )

    # --- connection -------------------------------------------------------------------

    async def _connect(self) -> None:
        from livekit import rtc

        room = rtc.Room()
        dropped = self._dropped
        dropped.clear()

        def on_reconnecting() -> None:
            self._set_connected(False)

        def on_reconnected() -> None:
            self._set_connected(True)
            self._attr_dirty.set()

        def on_disconnected(*_args: Any) -> None:
            dropped.set()

        room.on("reconnecting", on_reconnecting)
        room.on("reconnected", on_reconnected)
        room.on("disconnected", on_disconnected)
        try:
            await asyncio.wait_for(
                room.connect(
                    self._url,
                    self._token(),
                    rtc.RoomOptions(auto_subscribe=False, connect_timeout=CONNECT_TIMEOUT_S),
                ),
                CONNECT_TIMEOUT_S + 1,
            )
            sources: dict[str, rtc.AudioSource] = {}
            for channel in self.channels:
                source = rtc.AudioSource(SAMPLE_RATE, 1, queue_size_ms=200)
                track = rtc.LocalAudioTrack.create_audio_track(channel, source)
                options = rtc.TrackPublishOptions(
                    source=rtc.TrackSource.SOURCE_MICROPHONE, dtx=False, red=True
                )
                await room.local_participant.publish_track(track, options)
                sources[channel] = source
            await room.local_participant.set_attributes(dict(self._attributes))
        except BaseException:
            with contextlib.suppress(Exception):
                await room.disconnect()
            raise
        self._room = room
        self._sources = sources
        self._set_connected(True)

    def _set_connected(self, up: bool) -> None:
        if up == self._connected:
            return
        self._connected = up
        if not up and not self._closing and not self._lost_logged:
            self._lost_logged = True
            self._log.warning("listener delivery: LiveKit connection lost", url=self._url)
        elif up and self._lost_logged:
            self._lost_logged = False
            self._log.info("listener delivery: LiveKit connection back", url=self._url)

    async def _drop_room(self) -> None:
        room, self._room = self._room, None
        self._sources = {}
        if room is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(room.disconnect(), 2)

    async def start(self) -> None:
        """First connection (must succeed), then keep it up and pump the audio."""
        try:
            await self._connect()
        except Exception as exc:
            from audio_translator.listeners.preflight import DeliveryError

            raise DeliveryError(
                f"cannot publish to the LiveKit server at {self._url}: {failure_reason(exc)}"
            ) from None
        self._log.info(
            "listener delivery connected", room=self.room_name, channels=",".join(self.channels)
        )
        self._tasks = [
            asyncio.create_task(self._keep_connected(), name="livekit-connection"),
            asyncio.create_task(self._pump(), name="livekit-pump"),
            asyncio.create_task(self._push_attributes(), name="livekit-attributes"),
        ]

    async def _keep_connected(self) -> None:
        while not self._closing:
            await self._dropped.wait()
            if self._closing:
                return
            self._set_connected(False)
            await self._drop_room()
            while not self._closing:
                try:
                    await self._connect()
                    break
                except Exception:
                    await asyncio.sleep(RETRY_S)

    # --- audio and state ---------------------------------------------------------------

    async def _pump(self) -> None:
        """Hands 10 ms frames to LiveKit in real time, silence where the Session wrote none."""
        from livekit import rtc

        while True:
            due = round((self.now() - LEAD_S) * SAMPLE_RATE)
            sent = False
            for channel, feed in self.feeds.items():
                if feed.drained:
                    continue
                if due - feed.position > MAX_BEHIND_S * SAMPLE_RATE:
                    feed.skip_to(due - FRAME)
                limit = due if feed.end is None else max(due, feed.end)
                while (frame := feed.take(limit)) is not None:
                    sent = True
                    source = self._sources.get(channel) if self._connected else None
                    if source is None:
                        continue
                    try:
                        await source.capture_frame(
                            rtc.AudioFrame(frame.tobytes(), SAMPLE_RATE, 1, FRAME)
                        )
                    except Exception:
                        self._dropped.set()
                        break
            if self.drained:
                self._drained.set()
                return
            if not sent:
                await asyncio.sleep(FRAME / SAMPLE_RATE)

    def set_channel_state(self, channel: str, passthrough: bool) -> None:
        """Live or Passthrough of a Language Channel, shown on the Listener page (AK-24)."""
        self._set_attribute(f"channel.{channel}", "passthrough" if passthrough else "live")

    def set_channel_mode(self, channel: str, mode: str) -> None:
        """``live``, ``passthrough`` or ``original`` (same language, PROJ-5 AK-33)."""
        self._set_attribute(f"channel.{channel}", mode)

    def _set_attribute(self, key: str, value: str) -> None:
        if self._attributes.get(key) != value:
            self._attributes[key] = value
            self._attr_dirty.set()

    async def _push_attributes(self) -> None:
        while True:
            await self._attr_dirty.wait()
            self._attr_dirty.clear()
            room = self._room
            if room is None or not self._connected:
                continue  # sent with the next connection
            try:
                await room.local_participant.set_attributes(dict(self._attributes))
            except Exception:
                self._attr_dirty.set()
                await asyncio.sleep(0.5)

    @property
    def drained(self) -> bool:
        return all(feed.drained for feed in self.feeds.values())

    async def finish(self, *, flush_timeout_s: float = 5.0) -> None:
        """Deliver the last audio, tell the pages that the Session ended, leave (AK-30)."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._drained.wait(), flush_timeout_s)
        for source in list(self._sources.values()):
            with contextlib.suppress(Exception):
                await asyncio.wait_for(source.wait_for_playout(), 1.0)
        await asyncio.sleep(END_GRACE_S)  # the pages' jitter buffers play the last audio
        self._set_attribute("session", "ended")
        room = self._room
        if room is not None and self._connected:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(
                    room.local_participant.set_attributes(dict(self._attributes)), 2
                )
            await asyncio.sleep(0.5)  # let the attribute reach the pages before leaving
        await self.close()
        await self._delete_room()

    async def close(self) -> None:
        self._closing = True
        self._dropped.set()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        await self._drop_room()

    async def _delete_room(self) -> None:
        """Disconnects Listeners that missed the attribute (they show "ended")."""
        from livekit import api

        from audio_translator.listeners.preflight import http_url

        with contextlib.suppress(Exception):
            async with api.LiveKitAPI(http_url(self._url), self._key, self._secret) as lk:
                await asyncio.wait_for(
                    lk.room.delete_room(api.DeleteRoomRequest(room=self.room_name)), 2
                )
