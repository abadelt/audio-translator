"""Load test: many simulated Listeners on a running Session (AK-32, AK-33).

``audio-translator loadtest --url http://<address>:<port>/`` connects simulated Listeners the
same way phones do (Session info and listen-only key from the Listener page, then the
channel's audio track from LiveKit) and keeps them connected for the given time. A Listener
that loses its connection tries again every 2 s, like the page.

Audio loss is counted per Listener against the packets it should have received: the
channel sends one packet every 20 ms (no DTX), so a Listener connected for ``up_s`` seconds
should get about 50 packets per second. Missing = packets lost on the way, packets that
never arrived while connected (no audio), and the packets missed while not connected.
A Listener without any audio or without statistics fails the test and is named in the report.

A connection attempt that takes longer than ``CONNECT_TIMEOUT_S`` also fails the test and is
named in the report ("Slow to connect"). The running ``room.connect`` is never cancelled: if
it is cut off, LiveKit's native library waits in vain for the Room to get ready and ends the
whole process (``FFI Panic … ReadyForRoomEventRequest``, exit 143) before any report.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
import time
from collections.abc import Coroutine
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin

import aiohttp

if TYPE_CHECKING:
    from livekit import rtc

RETRY_S = 2.0
CONNECT_TIMEOUT_S = 10.0
LATE_CONNECT_WAIT_S = 30.0
"""How long after the end of the test a slow ``room.connect`` may still finish."""
MAX_LOSS_PCT = 1.0
PACKETS_PER_S = 50.0
"""The channel's Opus packets per second (20 ms frames, DTX off in the publisher)."""
STARTUP_GRACE_S = 0.5
"""Time after subscribing until the first packet may arrive; not counted as loss."""
EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


class LoadTestError(Exception):
    pass


@dataclass
class ListenerResult:
    connected_once: bool = False
    connected_at_end: bool = False
    reconnects: int = 0
    received: int = 0
    lost: int = 0
    up_s: float = 0.0
    down_s: float = 0.0
    """Time without a connection after the first one (missed audio)."""
    stats_missing: int = 0
    """Connections whose statistics could not be read (audio unknown)."""
    slow_connects: int = 0
    """Connection attempts that took longer than ``CONNECT_TIMEOUT_S``."""
    errors: list[str] = field(default_factory=list)

    @property
    def expected(self) -> float:
        """Packets this Listener should have received while it was connected."""
        return PACKETS_PER_S * max(self.up_s - STARTUP_GRACE_S * (1 + self.reconnects), 0.0)

    @property
    def not_arrived(self) -> float:
        """Packets neither received nor reported lost while connected."""
        return max(self.expected - self.received - self.lost, 0.0)

    @property
    def missed(self) -> float:
        """Packets sent while this Listener was not connected."""
        return PACKETS_PER_S * self.down_s


@dataclass
class Report:
    listeners: int
    duration_s: float
    channel: str
    results: list[ListenerResult]

    @property
    def connected(self) -> int:
        return sum(r.connected_once for r in self.results)

    @property
    def failed(self) -> int:
        """Never connected, or without a connection at the end of the test."""
        return sum(not r.connected_once or not r.connected_at_end for r in self.results)

    @property
    def without_audio(self) -> list[int]:
        """Listeners (numbered from 1) that connected but never received a packet."""
        return [
            i
            for i, r in enumerate(self.results, 1)
            if r.connected_once and r.received == 0 and not r.stats_missing
        ]

    @property
    def without_stats(self) -> list[int]:
        """Listeners (numbered from 1) whose statistics could not be read."""
        return [i for i, r in enumerate(self.results, 1) if r.stats_missing]

    @property
    def slow_to_connect(self) -> list[int]:
        """Listeners (numbered from 1) with a connection attempt over ``CONNECT_TIMEOUT_S``."""
        return [i for i, r in enumerate(self.results, 1) if r.slow_connects]

    @property
    def loss_pct(self) -> float:
        received = sum(r.received for r in self.results)
        missing = sum(r.lost + r.not_arrived + r.missed for r in self.results)
        total = received + missing
        if total <= 0:
            return 100.0
        return 100.0 * missing / total

    @property
    def passed(self) -> bool:
        return (
            self.connected == self.listeners
            and self.failed == 0
            and not self.without_audio
            and not self.without_stats
            and not self.slow_to_connect
            and self.loss_pct < MAX_LOSS_PCT
        )

    def text(self) -> str:
        verdict = "PASSED" if self.passed else "FAILED"
        lines = [
            f"Load test: {self.listeners} simulated Listeners, {self.duration_s:g} s, "
            f"channel {self.channel}",
            f"Connected:          {self.connected} of {self.listeners}",
            f"Permanently failed: {self.failed}",
            f"Reconnects:         {sum(r.reconnects for r in self.results)}",
            f"Without audio:      {_numbers(self.without_audio)}",
            f"Without statistics: {_numbers(self.without_stats)}",
            f"Slow to connect:    {_numbers(self.slow_to_connect)} (limit {CONNECT_TIMEOUT_S:g} s)",
            f"Audio loss:         {self.loss_pct:.2f} % (limit < {MAX_LOSS_PCT:g} %)",
            f"Result: {verdict} (needs: all connected, none failed permanently, "
            f"all with audio and statistics, none slow to connect, loss < {MAX_LOSS_PCT:g} %)",
        ]
        errors = sorted({e for r in self.results for e in r.errors})
        if errors:
            lines.append("Errors seen: " + "; ".join(errors[:5]))
        return "\n".join(lines)


def _numbers(listeners: list[int]) -> str:
    if not listeners:
        return "0"
    shown = ", ".join(f"#{i}" for i in listeners[:20])
    more = f", +{len(listeners) - 20} more" if len(listeners) > 20 else ""
    return f"{len(listeners)} (Listener {shown}{more})"


async def _get_json(
    http: aiohttp.ClientSession, method: str, url: str, body: dict[str, Any] | None = None
) -> dict[str, Any]:
    async with http.request(method, url, json=body) as response:
        if response.status == 404:
            raise LoadTestError(f"no Session is running at {url}")
        response.raise_for_status()
        data: dict[str, Any] = await response.json()
        return data


def _packets(stats: Any) -> tuple[int, int]:
    received = lost = 0
    for stat in stats.subscriber_stats:
        if stat.WhichOneof("stats") != "inbound_rtp":
            continue
        inbound = stat.inbound_rtp
        if inbound.stream.kind != "audio":
            continue
        received += inbound.received.packets_received
        lost += max(inbound.received.packets_lost, 0)
    return received, lost


async def _one_listener(
    http: aiohttp.ClientSession,
    base: str,
    channel: str,
    start_at: float,
    end_at: float,
    result: ListenerResult,
) -> None:
    from livekit import rtc

    await asyncio.sleep(max(start_at - time.monotonic(), 0))
    while time.monotonic() < end_at:
        room = rtc.Room()
        subscribed = asyncio.Event()
        dropped = asyncio.Event()

        def on_track(
            track: rtc.Track,
            pub: rtc.RemoteTrackPublication,
            *_a: Any,
            done: asyncio.Event = subscribed,
        ) -> None:
            if pub.name == channel:
                done.set()

        room.on("track_subscribed", on_track)
        room.on("disconnected", lambda *_a, done=dropped: done.set())
        began = time.monotonic()
        try:
            token = await _get_json(http, "POST", urljoin(base, "api/token"), {"channel": channel})
            await _connect(
                room.connect(
                    token["livekit_url"], token["token"], rtc.RoomOptions(auto_subscribe=True)
                ),
                end_at,
                result,
            )
            await asyncio.wait_for(subscribed.wait(), CONNECT_TIMEOUT_S)
        except Exception as exc:
            result.errors.append(f"{type(exc).__name__}: {exc}"[:120])
            with contextlib.suppress(Exception):
                await room.disconnect()
            if result.connected_once:
                result.down_s += time.monotonic() - began
            await asyncio.sleep(RETRY_S)
            if result.connected_once:
                result.down_s += RETRY_S
            continue
        if result.connected_once:
            result.reconnects += 1
            result.down_s += time.monotonic() - began
        result.connected_once = True
        up_from = time.monotonic()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(dropped.wait(), max(end_at - time.monotonic(), 0))
        result.up_s += time.monotonic() - up_from
        await _collect(room, result)
        if not dropped.is_set():
            result.connected_at_end = True
            await room.disconnect()
            return
        with contextlib.suppress(Exception):
            await room.disconnect()


_pending_connects: set[asyncio.Task[None]] = set()
"""Connects still running after the test; kept referenced, never cancelled."""


async def _connect(connecting: Coroutine[Any, Any, None], end_at: float, r: ListenerResult) -> None:
    """Wait for ``room.connect`` without ever cancelling it (see the module docstring).

    Over ``CONNECT_TIMEOUT_S`` the attempt counts as slow; the connection is still awaited
    (at most until ``LATE_CONNECT_WAIT_S`` after the end) and then used or closed as usual.
    """
    task = asyncio.ensure_future(connecting)
    done, _ = await asyncio.wait({task}, timeout=CONNECT_TIMEOUT_S)
    if not done:
        r.slow_connects += 1
        r.errors.append(f"connect took longer than {CONNECT_TIMEOUT_S:g} s")
        late = max(end_at - time.monotonic(), 0.0) + LATE_CONNECT_WAIT_S
        done, _ = await asyncio.wait({task}, timeout=late)
        if not done:
            _pending_connects.add(task)
            raise TimeoutError(f"connect still not done {LATE_CONNECT_WAIT_S:g} s after the end")
    task.result()


async def _collect(room: rtc.Room, result: ListenerResult) -> None:
    try:
        received, lost = _packets(await asyncio.wait_for(room.get_rtc_stats(), 5))
    except Exception as exc:
        result.stats_missing += 1
        result.errors.append(f"statistics: {type(exc).__name__}: {exc}"[:120])
        return
    result.received += received
    result.lost += lost


async def run(url: str, listeners: int, duration_s: float, channel: str | None) -> Report:
    base = url if url.endswith("/") else url + "/"
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        try:
            info = await _get_json(http, "GET", urljoin(base, "api/session"))
        except aiohttp.ClientError as exc:
            raise LoadTestError(f"the Listener page at {base} is not reachable: {exc}") from None
        if info.get("state", "running") != "running":
            raise LoadTestError("no Session is running (start one in the Operator view)")
        ids = [c["id"] for c in info.get("channels", [])]
        if not ids:
            raise LoadTestError("the Session has no Language Channel")
        chosen = channel or ids[0]
        if chosen not in ids:
            raise LoadTestError(f"unknown channel {chosen!r}; the Session has {', '.join(ids)}")
        # connect gradually (20 per second, at most 20 s), like an audience arriving
        ramp = min(listeners / 20.0, 20.0)
        now = time.monotonic()
        end_at = now + ramp + duration_s
        results = [ListenerResult() for _ in range(listeners)]
        tasks = [
            _one_listener(http, base, chosen, now + ramp * i / max(listeners, 1), end_at, r)
            for i, r in enumerate(results)
        ]
        await asyncio.gather(*tasks)
    return Report(listeners, duration_s, chosen, results)


def main(url: str, listeners: int, duration_s: float, channel: str | None, as_json: bool) -> int:
    if listeners < 1 or duration_s <= 0:
        print("loadtest: --listeners must be >= 1 and --duration > 0", file=sys.stderr)
        return EXIT_USAGE
    # Not asyncio.run: on its way out it cancels leftover tasks, and cancelling a running
    # room.connect makes LiveKit end the process before the report is printed.
    loop = asyncio.new_event_loop()
    try:
        report = loop.run_until_complete(run(url, listeners, duration_s, channel))
    except LoadTestError as exc:
        print(f"Load test not started: {exc}", file=sys.stderr)
        return EXIT_USAGE
    finally:
        if not _pending_connects:
            loop.close()
    print(report.text(), flush=True)
    if as_json:
        print(
            json.dumps(
                {
                    "listeners": report.listeners,
                    "duration_s": report.duration_s,
                    "connected": report.connected,
                    "failed": report.failed,
                    "without_audio": report.without_audio,
                    "without_stats": report.without_stats,
                    "slow_to_connect": report.slow_to_connect,
                    "loss_pct": round(report.loss_pct, 3),
                    "passed": report.passed,
                }
            )
        )
    return EXIT_PASSED if report.passed else EXIT_FAILED
