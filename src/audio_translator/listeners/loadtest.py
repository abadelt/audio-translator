"""Load test: many simulated Listeners on a running Session (AK-32, AK-33).

``audio-translator loadtest --url http://<address>:<port>/`` connects simulated Listeners the
same way phones do (Session info and listen-only key from the Listener page, then the
channel's audio track from LiveKit) and keeps them connected for the given time. A Listener
that loses its connection tries again every 2 s, like the page.

Audio loss = packets lost on the way plus the packets missed while a Listener was not
connected, relative to all packets it should have received.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import sys
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin

import aiohttp

if TYPE_CHECKING:
    from livekit import rtc

RETRY_S = 2.0
CONNECT_TIMEOUT_S = 10.0
MAX_LOSS_PCT = 1.0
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
    errors: list[str] = field(default_factory=list)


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
    def loss_pct(self) -> float:
        received = sum(r.received for r in self.results)
        lost = sum(r.lost for r in self.results)
        up = sum(r.up_s for r in self.results)
        rate = received / up if up > 0 else 0.0
        missed = sum(r.down_s for r in self.results) * rate
        total = received + lost + missed
        if total <= 0:
            return 100.0
        return 100.0 * (lost + missed) / total

    @property
    def passed(self) -> bool:
        return (
            self.connected == self.listeners
            and self.failed == 0
            and self.loss_pct < MAX_LOSS_PCT
            and sum(r.received for r in self.results) > 0
        )

    def text(self) -> str:
        verdict = "PASSED" if self.passed else "FAILED"
        lines = [
            f"Load test: {self.listeners} simulated Listeners, {self.duration_s:g} s, "
            f"channel {self.channel}",
            f"Connected:          {self.connected} of {self.listeners}",
            f"Permanently failed: {self.failed}",
            f"Reconnects:         {sum(r.reconnects for r in self.results)}",
            f"Audio loss:         {self.loss_pct:.2f} % (limit < {MAX_LOSS_PCT:g} %)",
            f"Result: {verdict} (needs: all connected, none failed permanently, "
            f"loss < {MAX_LOSS_PCT:g} %)",
        ]
        errors = sorted({e for r in self.results for e in r.errors})
        if errors:
            lines.append("Errors seen: " + "; ".join(errors[:5]))
        return "\n".join(lines)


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
            await asyncio.wait_for(
                room.connect(
                    token["livekit_url"],
                    token["token"],
                    rtc.RoomOptions(auto_subscribe=True),
                ),
                CONNECT_TIMEOUT_S,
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


async def _collect(room: rtc.Room, result: ListenerResult) -> None:
    with contextlib.suppress(Exception):
        received, lost = _packets(await asyncio.wait_for(room.get_rtc_stats(), 5))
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
    try:
        report = asyncio.run(run(url, listeners, duration_s, channel))
    except LoadTestError as exc:
        print(f"Load test not started: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(report.text(), flush=True)
    if as_json:
        print(
            json.dumps(
                {
                    "listeners": report.listeners,
                    "duration_s": report.duration_s,
                    "connected": report.connected,
                    "failed": report.failed,
                    "loss_pct": round(report.loss_pct, 3),
                    "passed": report.passed,
                }
            )
        )
    return EXIT_PASSED if report.passed else EXIT_FAILED
