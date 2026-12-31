"""Real devices deliver late, lose blocks and run slow or fast (review of PR #10, AK-52).

The simulated devices of the other tests deliver every block on time. Here:

- ``InputTimeline`` alone with made-up arrival times, also for a 90-minute talk;
- ``DeviceSource`` with a ``sounddevice`` stand-in whose stream delivers late, loses
  blocks (and reports an input overflow, like PortAudio) and runs a little slow;
- a whole Session whose input comes late: the original audio and the notice tones still
  reach the Listener delivery, which drops whatever comes later than ``LEAD_S``.
"""

from __future__ import annotations

import asyncio
import itertools
import random
import threading
import time
from array import array
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from helpers import base_config, lag_rows, log_entries, make_input, prepare
from test_passthrough import LONG_TALK

from audio_translator import devices, inputs, outputs
from audio_translator.audio import SAMPLE_RATE, AudioFrame, read_wav
from audio_translator.clock import SessionClock, VirtualTimeEventLoop
from audio_translator.inputs import FRAME_SAMPLES, DeviceSource, InputTimeline
from audio_translator.listeners.publisher import LEAD_S, ChannelFeed, LiveKitSink
from audio_translator.passthrough import attenuate, gain_from_db, mix_into, notice_tone
from audio_translator.session import ORIGINAL_MARGIN_S, Session, SessionOutcome

BLOCK_S = FRAME_SAMPLES / SAMPLE_RATE


def test_the_margin_fits_into_the_lead_of_the_listener_delivery() -> None:
    assert 0 < ORIGINAL_MARGIN_S < LEAD_S


# --- InputTimeline -----------------------------------------------------------------------


def simulate(
    blocks: int,
    *,
    delay_s: float = 0.0,
    rate: float = 1.0,
    lost: Callable[[int], bool] = lambda _k: False,
    jitter_s: float = 0.0,
    seed: int = 1,
) -> tuple[InputTimeline, list[float]]:
    """Feed ``blocks`` 20 ms blocks; returns the timeline and the delay after each block."""
    rnd = random.Random(seed)
    timeline = InputTimeline()
    delays = []
    for k in range(blocks):
        if lost(k):
            continue
        arrival = (k + 1) * BLOCK_S * rate + delay_s + rnd.random() * jitter_s
        gap, kept, _ = timeline.place(arrival, array("h", bytes(2 * FRAME_SAMPLES)))
        assert gap >= 0 and len(kept) <= FRAME_SAMPLES
        delays.append(arrival - timeline.position / SAMPLE_RATE)
    return timeline, delays


def test_a_punctual_device_is_left_alone() -> None:
    timeline, _ = simulate(3000, jitter_s=0.03)
    assert timeline.filled_s == 0 and timeline.dropped_s == 0
    assert timeline.position == 3000 * FRAME_SAMPLES


def test_a_late_device_is_brought_to_the_session_clock() -> None:
    timeline, delays = simulate(500, delay_s=0.6)
    assert 0.55 <= timeline.filled_s <= 0.65
    assert all(abs(d) < 0.02 for d in delays)  # taken over with the first block


def test_lost_blocks_are_filled_with_silence() -> None:
    timeline, delays = simulate(1000, lost=lambda k: 200 <= k < 210 or 600 <= k < 605)
    assert timeline.filled_s == pytest.approx(0.3, abs=0.021)
    assert max(delays[700:]) < 0.02
    assert max(delays) < 0.21  # never more than the lost time


def test_a_slow_device_does_not_drift_away() -> None:
    _, delays = simulate(3000, rate=1.01)  # 1 % slow: 0.6 s behind after a minute
    assert max(delays) < InputTimeline.MAX_LATE_S + 0.02 + InputTimeline.WINDOW_S * 0.01


def test_a_fast_device_does_not_run_ahead() -> None:
    timeline, delays = simulate(3000, rate=0.99)
    assert timeline.dropped_s > 0.4
    assert min(delays) > -InputTimeline.MAX_EARLY_S - 0.02


def test_a_90_minute_talk_stays_at_the_session_clock() -> None:
    blocks = round(90 * 60 / BLOCK_S)
    rnd = random.Random(5)
    lost_blocks = set(rnd.sample(range(blocks), 400))
    timeline, delays = simulate(
        blocks,
        delay_s=0.11,
        rate=1.0002,  # 200 ppm slow: 1.1 s in 90 minutes
        lost=lambda k: k in lost_blocks,
        jitter_s=0.04,
    )
    assert max(delays[-30000:]) < InputTimeline.MAX_LATE_S + 0.04 + 2 * BLOCK_S + 0.005
    assert timeline.filled_s == pytest.approx(0.11 + 1.08 + 400 * BLOCK_S, abs=0.15)


# --- DeviceSource with a sounddevice stand-in -------------------------------------------


class LateStream:
    """Delivers 20 ms blocks ``delay_s`` late, loses the blocks in ``lost``, runs at ``rate``."""

    def __init__(self, sd: LateDevice, **kwargs: Any) -> None:
        self.sd = sd
        self.callback = kwargs["callback"]
        self.closed = False
        sd.streams.append(self)

    def start(self) -> None:
        threading.Thread(target=self._feed, daemon=True).start()

    def _feed(self) -> None:
        t0 = time.monotonic()
        k = 0
        overflow = False
        while not self.closed:
            due = t0 + (k + 1) * BLOCK_S * self.sd.rate + self.sd.delay_s
            time.sleep(max(due - time.monotonic(), 0.0))
            if self.closed:
                return
            if k in self.sd.lost:
                overflow = True
            else:
                status = "input overflow" if overflow else None
                overflow = False
                self.callback(self.sd.block(k), FRAME_SAMPLES, None, status)
            k += 1

    def close(self, ignore_errors: bool = False) -> None:
        self.closed = True


class LateDevice:
    """A ``sounddevice`` module with one input device "Late Mic"."""

    def __init__(self, signal: array[int] | None = None) -> None:
        self.delay_s = 0.0
        self.rate = 1.0
        self.lost: set[int] = set()
        self.signal = signal
        self.streams: list[LateStream] = []
        self.default = SimpleNamespace(device=[0, -1])

    def block(self, k: int) -> bytes:
        if self.signal is None:
            return array("h", [3000, -3000] * (FRAME_SAMPLES // 2)).tobytes()
        piece = self.signal[k * FRAME_SAMPLES : (k + 1) * FRAME_SAMPLES]
        piece.extend(array("h", bytes(2 * (FRAME_SAMPLES - len(piece)))))
        return piece.tobytes()

    def query_devices(self) -> list[dict[str, Any]]:
        return [{"name": "Late Mic", "max_input_channels": 1, "max_output_channels": 0}]

    def RawInputStream(self, **kwargs: Any) -> LateStream:
        return LateStream(self, **kwargs)


@pytest.fixture
def late(monkeypatch: pytest.MonkeyPatch) -> LateDevice:
    fake = LateDevice()
    monkeypatch.delenv("AT_SIMULATED_DEVICES", raising=False)
    for module in (devices, inputs, outputs):
        monkeypatch.setattr(module, "load_sounddevice", lambda: fake)
    return fake


class ListLog:
    def __init__(self) -> None:
        self.entries: list[tuple[str, dict[str, Any]]] = []

    def warning(self, msg: str, **fields: Any) -> None:
        self.entries.append((msg, fields))

    def messages(self) -> list[str]:
        return [m for m, _ in self.entries]


async def collect(source: DeviceSource, seconds: float) -> list[tuple[float, AudioFrame]]:
    clock = SessionClock()
    clock.start()
    got: list[tuple[float, AudioFrame]] = []
    async for frame in source.frames(clock):
        got.append((clock.now(), frame))
        if clock.now() >= seconds:
            break
    return got


def test_device_late_lossy_and_slow_stays_at_the_clock(late: LateDevice) -> None:
    late.delay_s = 0.3
    late.rate = 1.02
    late.lost = set(range(60, 65))
    source = DeviceSource(0, "Late Mic")
    log = ListLog()
    source.log = log  # type: ignore[assignment]
    got = asyncio.run(collect(source, 4.5))
    # one contiguous axis: every frame starts where the one before ended
    for (_, a), (_, b) in itertools.pairwise(got):
        assert b.start_s == pytest.approx(a.end_s, abs=1e-9)
    # the frames are about live: the delay of the device at once, the lost blocks (at about
    # 1.5 s) after the window of the timeline
    behind = [now - frame.end_s for now, frame in got if 0.5 < now < 1.4 or now > 3.2]
    assert behind and max(behind) < 0.1, max(behind)
    # lost blocks and filled time are in the log
    assert "audio input problem" in log.messages()
    fills = [f for m, f in log.entries if m.startswith("audio input behind the session clock")]
    assert fills and sum(f["gap_ms"] for f in fills) >= 300 + 100


def test_without_problems_nothing_is_logged(late: LateDevice) -> None:
    source = DeviceSource(0, "Late Mic")
    log = ListLog()
    source.log = log  # type: ignore[assignment]
    got = asyncio.run(collect(source, 1.5))
    assert log.entries == []
    assert got[-1][1].end_s == pytest.approx(len(got) * BLOCK_S)


def test_ak52_session_with_a_late_device_keeps_translating(
    late: LateDevice, tmp_path: Path
) -> None:
    """600 ms late: before, every frame was 'behind real time' and no Segment was spoken."""
    wav, script, _ = make_input(tmp_path / "in", LONG_TALK)
    late.signal = read_wav(wav).samples
    late.delay_s = 0.6
    cfg = base_config(wav, script, tmp_path / "records")
    cfg["input"] = {"type": "device", "device": "Late Mic"}
    session = prepare(cfg, tmp_path, simulated=False)

    async def main() -> SessionOutcome:
        stop = asyncio.Event()
        asyncio.get_running_loop().call_later(7.0, stop.set)
        return await session.run(stop)

    outcome = asyncio.run(main())
    spoken = [r for r in lag_rows(outcome.records_dir) if r["status"] == "ok"]
    assert len(spoken) >= 2
    entries = log_entries(outcome.records_dir)
    assert any(e["msg"].startswith("audio input behind the session clock") for e in entries)
    assert not [e for e in entries if e["msg"].startswith("behind real time")]


# --- the original reaches the Listener delivery although the input is late ---------------


class LateSource:
    """The input of a file, but every frame arrives ``delay_s`` after its time on the axis."""

    def __init__(self, inner: Any, delay_s: float) -> None:
        self.inner = inner
        self.name = inner.name
        self.delay_s = delay_s

    async def frames(self, clock: SessionClock) -> Any:
        async for frame in self.inner.frames(clock):
            await clock.sleep_until(frame.end_s + self.delay_s)
            yield frame


class Pump:
    """Takes the feed like the publisher: ``LEAD_S`` behind the clock, late writes dropped."""

    def __init__(self, session: Session) -> None:
        self.feed = ChannelFeed()
        self.sent: array[int] = array("h")
        session.sinks.append(LiveKitSink(self.feed))
        self._session = session

    async def run(self) -> None:
        while True:
            due = round((self._session.clock.now() - LEAD_S) * SAMPLE_RATE)
            while (frame := self.feed.take(due)) is not None:
                self.sent.extend(frame)
            await asyncio.sleep(0.01)


def run_late(
    session: Session, delay_s: float, actions: list[tuple[float, Callable[[Session], object]]]
) -> tuple[SessionOutcome, Pump, dict[str, int]]:
    session.source = LateSource(session.source, delay_s)
    pump = Pump(session)
    shifts: dict[str, int] = {}

    def probe(s: Session) -> None:
        stream = s._original or s._stream
        assert stream is not None
        shifts["shift"] = stream.shift

    async def main() -> SessionOutcome:
        loop = asyncio.get_running_loop()
        for at, action in actions:
            loop.call_later(at, action, session)
        task = asyncio.create_task(pump.run())
        try:
            return await session.run(asyncio.Event())
        finally:
            task.cancel()

    actions = [*actions, (10.0, probe)]
    with asyncio.Runner(loop_factory=VirtualTimeEventLoop) as runner:
        outcome = runner.run(main())
    return outcome, pump, shifts


def session_info(rec: Path) -> dict[str, Any]:
    import json

    data: dict[str, Any] = json.loads((rec / "session.json").read_text("utf-8"))
    return data


@pytest.mark.parametrize("delay_s", [0.05, 0.11, 0.15, 0.3])
def test_ak31_original_reaches_the_listeners_although_the_input_is_late(
    tmp_path: Path, delay_s: float
) -> None:
    wav, script, _ = make_input(tmp_path / "in", LONG_TALK)
    cfg = base_config(wav, script, tmp_path / "records")
    session = prepare(cfg, tmp_path)
    to_en: Callable[[Session], object] = lambda s: s.set_source_language("en")  # noqa: E731
    to_de: Callable[[Session], object] = lambda s: s.set_source_language("de")  # noqa: E731
    outcome, pump, shifts = run_late(session, delay_s, [(6.0, to_en), (14.0, to_de)])
    original = session_info(outcome.records_dir)["original_audio"]["en"][0]
    shift = shifts["shift"]
    # never more delay than the input has (plus one frame of the file source)
    assert shift <= round((delay_s + 0.021) * SAMPLE_RATE)
    src = read_wav(wav).samples
    a = round((original["start_s"] + 0.05) * SAMPLE_RATE)
    b = round((original["end_s"] - 0.05) * SAMPLE_RATE)
    sent = pump.sent[a:b]
    expected = src[a - shift : b - shift]
    assert any(expected)
    assert sent == expected, "every sample of the original reached the Listener delivery"
    # the original ends without waiting for the late input
    assert original["end_s"] < 14.0 + 0.1


@pytest.mark.parametrize("delay_s", [0.11, 0.3])
def test_ak53_notice_tone_reaches_the_listeners_although_the_input_is_late(
    tmp_path: Path, delay_s: float
) -> None:
    wav, script, _ = make_input(tmp_path / "in", LONG_TALK)
    cfg = base_config(wav, script, tmp_path / "records")
    session = prepare(cfg, tmp_path)
    play: Callable[[Session], object] = lambda s: s.play_original()  # noqa: E731
    outcome, pump, shifts = run_late(session, delay_s, [(5.0, play)])
    period = session_info(outcome.records_dir)["passthrough_periods"]["en"][0]
    shift = shifts["shift"]
    src = read_wav(wav).samples
    tone = notice_tone("interrupted").samples
    a = round(period["start_s"] * SAMPLE_RATE)
    b = round((period["end_s"] - 0.2) * SAMPLE_RATE)
    expected = attenuate(src[a - shift : b - shift], gain_from_db(-12.0))
    mix_into(expected, tone, 0)
    sent = pump.sent[a:b]
    assert sent[: len(tone)] == expected[: len(tone)], "the notice tone is complete"
    assert sent == expected
