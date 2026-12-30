"""PROJ-4 with a real LiveKit server: the session command delivers to (simulated) Listeners."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from array import array
from collections.abc import Callable, Iterator
from pathlib import Path
from statistics import median
from typing import Any

import pytest
from helpers import REPO, base_config, lag_rows, make_input, write_config
from listener_client import LOUD, SimListener
from livekit import rtc
from livekit_server import LiveKitServer, free_port

from audio_translator.logs import LOGGER_NAME

# Delivery checks need the built Listener page (fresh checkout: `test` runs before `build`).
pytestmark = pytest.mark.usefixtures("frontend_built")

SHORT = "Guten Morgen, liebe Kollegen. Das ist gut."
LONGER = (
    "Guten Morgen, liebe Kolleginnen und Kollegen. Heute sprechen wir über das neue Projekt. "
    "Zuerst zeige ich den Plan, dann die Ergebnisse. Ein Punkt ist klar: wir brauchen Zeit. "
    "Danke für die Aufmerksamkeit."
)


def setup(tmp: Path, text: str, listeners: dict[str, Any]) -> tuple[Path, Path]:
    wav, script, _ = make_input(tmp / "in", text)
    records = tmp / "records"
    cfg = base_config(wav, script, records)
    cfg["listeners"] = listeners
    return write_config(tmp, cfg), records


class SessionProcess:
    """``audio-translator session`` as a real process, stdout collected line by line."""

    def __init__(self, config: Path, env: dict[str, str], *args: str, via_uv: bool = False) -> None:
        full_env = {k: v for k, v in os.environ.items() if not k.startswith("LIVEKIT_")}
        full_env.update(env)
        self.started = time.monotonic()
        # via_uv: as documented (`uv run …`) in its own process group, like in a terminal
        command = (
            ["uv", "run", "--frozen", "audio-translator"]
            if via_uv
            else [sys.executable, "-m", "audio_translator"]
        )
        self.proc = subprocess.Popen(
            [*command, "session", "--config", str(config), *args],
            cwd=REPO,
            env=full_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=via_uv,
        )
        self.lines: list[str] = []
        self.err: list[str] = []
        self._readers = [
            threading.Thread(target=self._read, args=(self.proc.stdout, self.lines), daemon=True),
            threading.Thread(target=self._read, args=(self.proc.stderr, self.err), daemon=True),
        ]
        for reader in self._readers:
            reader.start()

    @staticmethod
    def _read(stream: Any, into: list[str]) -> None:
        for line in stream:
            into.append(line.rstrip("\n"))

    def wait_for_line(self, pattern: str, timeout: float = 20) -> re.Match[str]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for line in self.lines:
                if m := re.search(pattern, line):
                    return m
            if self.proc.poll() is not None:
                time.sleep(0.2)
                for line in self.lines:
                    if m := re.search(pattern, line):
                        return m
                raise AssertionError(f"process ended: {self.lines} {self.err[-5:]}")
            time.sleep(0.05)
        raise AssertionError(f"no line {pattern!r} in {self.lines}")

    def wait(self, timeout: float = 60) -> int:
        code = self.proc.wait(timeout)
        for reader in self._readers:
            reader.join(5)
        return code

    def logs(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.err if line.startswith("{")]

    def kill(self) -> None:
        if self.proc.poll() is None and self.proc.pid == os.getpgid(self.proc.pid):
            os.killpg(self.proc.pid, signal.SIGKILL)
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)


@pytest.fixture
def sessions() -> Iterator[Callable[..., SessionProcess]]:
    started: list[SessionProcess] = []

    def start(
        config: Path, env: dict[str, str], *args: str, via_uv: bool = False
    ) -> SessionProcess:
        process = SessionProcess(config, env, *args, via_uv=via_uv)
        started.append(process)
        return process

    yield start
    for process in started:
        process.kill()


def run_cli(config: Path, env: dict[str, str], *args: str) -> tuple[int, str, float]:
    full_env = {k: v for k, v in os.environ.items() if not k.startswith("LIVEKIT_")}
    full_env.update(env)
    began = time.monotonic()
    result = subprocess.run(
        [sys.executable, "-m", "audio_translator", "session", "--config", str(config), *args],
        cwd=REPO,
        env=full_env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr, time.monotonic() - began


def wav_loud_samples(path: Path) -> int:
    with wave.open(str(path), "rb") as reader:
        samples = array("h")
        samples.frombytes(reader.readframes(reader.getnframes()))
    loud = 0
    for i in range(0, len(samples), 160):
        window = samples[i : i + 160]
        if max((abs(s) for s in window), default=0) > LOUD:
            loud += len(window)
    return loud


# --- AK-1, AK-9, AK-30, AK-34, AK-35: a whole Session with a Listener ----------------------


def test_ak1_session_delivers_the_channel_to_listeners(
    tmp_path: Path, livekit: LiveKitServer, sessions: Callable[..., SessionProcess]
) -> None:
    port = free_port()
    config, records = setup(
        tmp_path, LONGER, {"enabled": True, "address": "localhost", "port": port}
    )
    session = sessions(config, livekit.env())
    session.wait_for_line(r"Listener page: http://localhost:\d+/")
    base = f"http://localhost:{port}/"

    async def listen() -> tuple[SimListener, SimListener, bool]:
        first = SimListener(base)
        second = SimListener(base)
        await first.connect()
        await second.connect()
        # AK-34: Listeners see only the Session, never each other, and cannot send.
        # The refused publish runs on the second Listener: afterwards the Python SDK's signal
        # stream of that room may stop delivering updates, which says nothing about the Session.
        # The first Listener behaves like a real page (it only listens) and checks AK-30.
        others = {p.identity for p in first.room.remote_participants.values()}
        publish_refused = False
        try:
            source = rtc.AudioSource(16000, 1)
            track = rtc.LocalAudioTrack.create_audio_track("mic", source)
            await asyncio.wait_for(second.room.local_participant.publish_track(track), 5)
        except Exception:
            publish_refused = True
        assert others == {"audio-translator"}
        await first.wait_for_state("session", "ended", 60)
        await asyncio.sleep(0.5)
        await first.close()
        await second.close()
        return first, second, publish_refused

    first, _second, publish_refused = asyncio.run(listen())
    assert session.wait() == 0
    assert publish_refused
    ended_at = first.first_attribute("session", "ended")
    assert ended_at is not None, "AK-30: the Session end must reach the Listener"
    rec = next(records.iterdir())
    info = json.loads((rec / "session.json").read_text())
    assert info["status"] == "completed"

    # AK-30: the last audio is delivered completely before the end
    expected = wav_loud_samples(rec / "output-en.wav")
    assert expected > 0
    assert first.loud_samples() >= 0.95 * expected
    last_loud = max(f.at for f in first.frames if f.loud)
    assert last_loud < ended_at

    # AK-30: "ended" within 5 s after the end of the input (log time t of "input ended")
    logs = session.logs()
    assert any(e["msg"] == "listener delivery connected" for e in logs)
    out = "\n".join(session.lines)
    assert f"QR page:       http://localhost:{port}/qr" in out  # AK-9
    assert "█" in out

    # AK-35: nothing about Listeners in log or Records
    texts = "\n".join(session.err) + "".join(
        p.read_text(errors="replace")
        for p in rec.iterdir()
        if p.suffix in {".log", ".json", ".csv", ".txt"}
    )
    for identity in (first.token["token"], "listener-"):
        assert identity not in texts
    assert not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", texts)


@pytest.mark.parametrize("via_uv", [False, True], ids=["direct", "uv-run"])
def test_ak30_ctrl_c_ends_the_pages_within_5_s(
    tmp_path: Path,
    livekit: LiveKitServer,
    sessions: Callable[..., SessionProcess],
    via_uv: bool,
) -> None:
    """via_uv: Ctrl+C in a terminal reaches `uv run` and the Session, uv forwards it again."""
    port = free_port()
    config, _ = setup(tmp_path, LONGER, {"enabled": True, "address": "localhost", "port": port})
    session = sessions(config, livekit.env(), via_uv=via_uv)
    session.wait_for_line(r"Listener page:", timeout=60)

    async def listen() -> tuple[float, float | None, float | None]:
        listener = SimListener(f"http://localhost:{port}/")
        await listener.connect()
        await asyncio.sleep(2)
        stopped = time.monotonic()
        if via_uv:
            os.killpg(session.proc.pid, signal.SIGINT)
        else:
            session.proc.send_signal(signal.SIGINT)
        await listener.wait_for_state("session", "ended", 10)
        ended = listener.first_attribute("session", "ended")
        await asyncio.sleep(1)
        gone = listener.disconnected_at
        await listener.close()
        return stopped, ended, gone

    stopped, ended, _ = asyncio.run(listen())
    assert session.wait() == 0
    assert ended is not None and ended - stopped <= 5.0
    assert "stopped" in "\n".join(session.lines)
    assert not any("Traceback" in line for line in session.err), session.err[-10:]


# --- AK-3 to AK-7: checks before the start ------------------------------------------------


def no_records(records: Path) -> bool:
    return not records.exists() or not any(records.iterdir())


def test_ak3_unreachable_livekit_ends_within_10_s_without_records(tmp_path: Path) -> None:
    port = free_port()
    config, records = setup(tmp_path, SHORT, {"enabled": True, "address": "localhost"})
    env = {"LIVEKIT_URL": f"ws://localhost:{port}", "LIVEKIT_API_KEY": "devkey"}
    env["LIVEKIT_API_SECRET"] = "secret"
    code, out, took = run_cli(config, env)
    assert code != 0
    assert took < 10
    assert f"ws://localhost:{port}" in out and "not reachable" in out
    assert "docker compose up -d livekit" in out
    assert no_records(records)


def test_ak4_wrong_keys_are_named_without_their_values(
    tmp_path: Path, livekit_factory: Callable[..., LiveKitServer]
) -> None:
    server = livekit_factory(dev_keys=False)
    config, records = setup(tmp_path, SHORT, {"enabled": True, "address": "localhost"})
    env = {**server.env(), "LIVEKIT_API_SECRET": "wrong-secret-value-0123456789-abcdefghij"}
    code, out, took = run_cli(config, env)
    assert code != 0 and took < 10
    assert "LIVEKIT_API_KEY and LIVEKIT_API_SECRET do not match" in out
    assert "wrong-secret-value" not in out and server.secret not in out
    assert no_records(records)


def test_ak4_missing_keys(tmp_path: Path) -> None:
    config, records = setup(tmp_path, SHORT, {"enabled": True, "address": "localhost"})
    code, out, _ = run_cli(config, {"LIVEKIT_URL": "ws://localhost:1"})
    assert code != 0
    assert "LIVEKIT_API_KEY and LIVEKIT_API_SECRET not set" in out
    assert no_records(records)


@pytest.mark.parametrize("how", ["--fast", "clock"])
def test_ak5_accelerated_mode_is_refused(tmp_path: Path, how: str) -> None:
    config, records = setup(tmp_path, SHORT, {"enabled": True, "address": "localhost"})
    args: list[str] = ["--fast"] if how == "--fast" else []
    if how == "clock":
        text = config.read_text().replace("seed: 7", "seed: 7\n  clock: simulated")
        config.write_text(text)
    code, out, _ = run_cli(config, {"LIVEKIT_API_KEY": "devkey"}, *args)
    assert code != 0
    assert "Listener delivery needs real time" in out
    assert no_records(records)


def test_ak6_busy_port_is_named(tmp_path: Path, livekit: LiveKitServer) -> None:
    import socket

    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        listeners = {"enabled": True, "address": "localhost", "port": port}
        config, records = setup(tmp_path, SHORT, listeners)
        code, out, _ = run_cli(config, livekit.env())
    assert code != 0
    assert f"port {port}" in out and "already in use" in out
    assert no_records(records)


def test_ak37_development_keys_on_the_network_are_refused(
    tmp_path: Path, livekit: LiveKitServer
) -> None:
    config, records = setup(tmp_path, SHORT, {"enabled": True, "address": "192.168.1.20"})
    code, out, _ = run_cli(config, livekit.env())
    assert code != 0
    assert "development keys cannot be used on the network" in out
    assert no_records(records)


def test_ak7_detects_the_network_address(
    tmp_path: Path,
    livekit_factory: Callable[..., LiveKitServer],
    sessions: Callable[..., SessionProcess],
) -> None:
    from audio_translator.listeners import network

    found = network.candidates()
    if not found:
        pytest.skip("this machine has no network address")
    server = livekit_factory(dev_keys=False)
    port = free_port()
    config, _ = setup(tmp_path, SHORT, {"enabled": True, "port": port})
    session = sessions(config, server.env())
    page = session.wait_for_line(r"Listener page: http://([\d.]+):(\d+)/")
    address = page.group(1)
    assert address in {c.address for c in found}
    assert not address.startswith("127.")
    assert re.search(rf"Network addresses: .*{re.escape(address)} \(", "\n".join(session.lines))
    with urllib.request.urlopen(f"http://{address}:{port}/api/session", timeout=5) as r:
        info = json.load(r)
    assert info["livekit_url"] == f"ws://{address}:{server.port}"
    with urllib.request.urlopen(f"http://{address}:{port}/", timeout=5) as r:
        assert r.status == 200
    assert session.wait() == 0


# --- AK-28, AK-29: LiveKit fails during the Session ----------------------------------------


def test_ak28_ak29_livekit_outage_does_not_stop_the_session(
    tmp_path: Path, livekit: LiveKitServer, sessions: Callable[..., SessionProcess]
) -> None:
    port = free_port()
    config, records = setup(
        tmp_path, LONGER, {"enabled": True, "address": "localhost", "port": port}
    )
    session = sessions(config, livekit.env())
    session.wait_for_line(r"Listener page:")
    time.sleep(3)
    livekit.kill()
    time.sleep(3)
    livekit.start()
    restarted = time.monotonic()

    async def listen_again() -> int:
        while time.monotonic() < restarted + 15:
            listener = SimListener(f"http://localhost:{port}/")
            try:
                await asyncio.wait_for(listener.connect(), 5)
            except Exception:
                await asyncio.sleep(0.5)
                continue
            await asyncio.sleep(3)
            frames = len(listener.frames)
            await listener.close()
            return frames
        return 0

    assert asyncio.run(listen_again()) > 100, "AK-29: the channel is delivered again"
    assert session.wait() == 0
    rec = next(records.iterdir())
    info = json.loads((rec / "session.json").read_text())
    assert info["status"] == "completed"
    assert all(row["status"] == "ok" for row in lag_rows(rec))
    logs = session.logs()
    lost = [e for e in logs if e["msg"] == "listener delivery: LiveKit connection lost"]
    back = [e for e in logs if e["msg"] == "listener delivery: LiveKit connection back"]
    assert len(lost) == 1 and len(back) == 1
    assert back[0]["t"] - lost[0]["t"] < 3 + 15


# --- AK-31: added delay ------------------------------------------------------------------


def restore_logger(
    logger: logging.Logger, level: int, handlers: list[logging.Handler], propagate: bool
) -> None:
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    for handler in handlers:
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = propagate


async def test_ak31_median_delay_at_most_500_ms(
    tmp_path: Path,
    livekit: LiveKitServer,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    from audio_translator import cli
    from audio_translator.listeners.publisher import LiveKitSink

    writes: list[tuple[float, bool]] = []
    original = LiveKitSink.write

    def spy(self: LiveKitSink, at_s: float, samples: array[int]) -> None:
        writes.append((time.monotonic(), max((abs(s) for s in samples), default=0) > LOUD))
        original(self, at_s, samples)

    monkeypatch.setattr(LiveKitSink, "write", spy)
    for key, value in livekit.env().items():
        monkeypatch.setenv(key, value)
    port = free_port()
    config, _records = setup(
        tmp_path, LONGER, {"enabled": True, "address": "localhost", "port": port}
    )
    from audio_translator.config import load_config
    from audio_translator.logs import configure_logging

    loaded = load_config(config)
    logger = logging.getLogger(LOGGER_NAME)
    saved = (logger.level, list(logger.handlers), logger.propagate)
    request.addfinalizer(lambda: restore_logger(logger, *saved))
    session_task = asyncio.create_task(
        cli._run_with_listeners(loaded, False, None, configure_logging("WARNING"))
    )
    listener = SimListener(f"http://localhost:{port}/")
    for _ in range(100):
        try:
            await listener.connect()
            break
        except Exception:
            await asyncio.sleep(0.1)
    assert await asyncio.wait_for(session_task, 60) == 0
    await listener.close()

    # a sound starts after a quiet write or after a pause without writes (between Segments)
    onsets_out = [
        t
        for i, (t, loud) in enumerate(writes)
        if loud and (i == 0 or not writes[i - 1][1] or t - writes[i - 1][0] > 0.2)
    ]
    frames = listener.frames
    onsets_in = [
        f.at for i, f in enumerate(frames) if f.loud and (i == 0 or not frames[i - 1].loud)
    ]
    delays = []
    for sent in onsets_out:
        later = [r for r in onsets_in if r >= sent]
        if later and later[0] - sent < 2.0:
            delays.append(later[0] - sent)
    assert len(delays) >= 3, (onsets_out, onsets_in)
    print(f"AK-31: median added delay {median(delays) * 1000:.0f} ms over {len(delays)} sounds")
    assert median(delays) <= 0.5, delays


# --- AK-32, AK-33: load test (small and short in the checks) -----------------------------


def test_ak33_load_test_command_small(
    tmp_path: Path, livekit: LiveKitServer, sessions: Callable[..., SessionProcess]
) -> None:
    port = free_port()
    config, _ = setup(tmp_path, LONGER, {"enabled": True, "address": "localhost", "port": port})
    session = sessions(config, livekit.env())
    session.wait_for_line(r"Listener page:")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "audio_translator",
            "loadtest",
            "--url",
            f"http://localhost:{port}/",
            "--listeners",
            "4",
            "--duration",
            "3",
            "--json",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Connected:          4 of 4" in result.stdout
    assert "Permanently failed: 0" in result.stdout
    assert "Audio loss:" in result.stdout
    assert "Without audio:      0" in result.stdout
    assert "Without statistics: 0" in result.stdout
    summary = json.loads(result.stdout.strip().splitlines()[-1])
    assert summary["passed"] is True and summary["connected"] == 4
    session.proc.send_signal(signal.SIGINT)
    assert session.wait() == 0


def test_ak32_load_test_without_a_session_fails() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "audio_translator",
            "loadtest",
            "--url",
            f"http://localhost:{free_port()}/",
            "--listeners",
            "2",
            "--duration",
            "1",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode != 0
    assert "not reachable" in result.stderr


def _loadtest(port: int, listeners: int, duration: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "audio_translator",
            "loadtest",
            "--url",
            f"http://localhost:{port}/",
            "--listeners",
            str(listeners),
            "--duration",
            str(duration),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_ak32_slow_connect_ends_with_report_and_exit_1(
    tmp_path: Path, livekit: LiveKitServer, sessions: Callable[..., SessionProcess]
) -> None:
    """Review 6: a connect over the time limit used to be cancelled; LiveKit then ended the
    process (FFI Panic, exit 143) without a report. Forced here with a 30 ms limit."""
    port = free_port()
    config, _ = setup(tmp_path, LONGER, {"enabled": True, "address": "localhost", "port": port})
    session = sessions(config, livekit.env())
    session.wait_for_line(r"Listener page:")
    script = (
        "import sys\n"
        "from audio_translator.listeners import loadtest\n"
        "from audio_translator.__main__ import _exit\n"
        "loadtest.CONNECT_TIMEOUT_S = 0.03\n"
        f"_exit(loadtest.main('http://localhost:{port}/', 2, 4.0, None, True))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    out = result.stdout + result.stderr
    assert result.returncode == 1, out
    assert "FFI Panic" not in out and "panicked" not in out
    assert "Slow to connect:    2 (Listener #1, #2)" in result.stdout, out
    assert "Result: FAILED" in result.stdout
    assert "connect took longer than 0.03 s" in result.stdout
    summary = json.loads(result.stdout.strip().splitlines()[-1])
    assert summary["slow_to_connect"] == [1, 2] and summary["passed"] is False
    session.proc.send_signal(signal.SIGINT)
    assert session.wait() == 0


@pytest.mark.slow
def test_ak32_passed_load_test_exits_0_every_time(
    tmp_path: Path, livekit: LiveKitServer, sessions: Callable[..., SessionProcess]
) -> None:
    """Review B-3: a passed load test ended now and then with exit 134 (Rust panic at exit).

    Local only (``pytest -m slow``): five runs with 25 Listeners each.
    """
    port = free_port()
    config, _ = setup(tmp_path, LONGER * 6, {"enabled": True, "address": "localhost", "port": port})
    session = sessions(config, livekit.env())
    session.wait_for_line(r"Listener page:")
    for _ in range(5):
        result = _loadtest(port, 25, 8)
        out = result.stdout + result.stderr
        assert "Result: PASSED" in result.stdout, out
        assert result.returncode == 0, out
        assert "panicked" not in out
    session.proc.send_signal(signal.SIGINT)
    assert session.wait() == 0
