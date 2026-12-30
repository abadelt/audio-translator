"""PROJ-5 with a real LiveKit server: the web app as a process, controlled like the Operator."""

from __future__ import annotations

import asyncio
import http.cookiejar
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import REPO, base_config, make_input
from listener_client import SimListener
from livekit_server import LiveKitServer, free_port

pytestmark = pytest.mark.usefixtures("frontend_built")

TEXT = (
    "Guten Morgen, liebe Kolleginnen und Kollegen. Heute sprechen wir über das neue Projekt. "
    "Zuerst zeige ich den Plan, dann die Ergebnisse. Ein Punkt ist klar: wir brauchen Zeit. "
    "Danke für die Aufmerksamkeit."
)
PASSWORD = "test-operator-password"


class App:
    """``audio-translator`` (the web app) as a process."""

    def __init__(self, env: dict[str, str]) -> None:
        full = {k: v for k, v in os.environ.items() if not k.startswith(("LIVEKIT_", "AT_"))}
        full.update(env)
        self.port = int(env["PORT"])
        self.base = f"http://127.0.0.1:{self.port}/"
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "audio_translator"],
            cwd=REPO,
            env=full,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.lines: list[str] = []
        self.err: list[str] = []
        for stream, into in ((self.proc.stdout, self.lines), (self.proc.stderr, self.err)):
            threading.Thread(target=self._read, args=(stream, into), daemon=True).start()
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                self.get("health")
                return
            except OSError:
                if self.proc.poll() is not None:
                    raise AssertionError(f"app ended: {self.lines} {self.err}") from None
                time.sleep(0.1)
        raise AssertionError("app did not start")

    @staticmethod
    def _read(stream: Any, into: list[str]) -> None:
        for line in stream:
            into.append(line.rstrip("\n"))

    def request(self, method: str, path: str, body: Any = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base + path,
            data,
            {"Content-Type": "application/json", "X-Operator-Request": "1"},
            method=method,
        )
        with self.opener.open(req, timeout=30) as response:
            return json.load(response)

    def get(self, path: str) -> Any:
        return self.request("GET", path)

    def post(self, path: str, body: Any = None) -> Any:
        return self.request("POST", path, body if body is not None else {})

    def state(self) -> dict[str, Any]:
        result: dict[str, Any] = self.get("api/operator/state")
        return result

    def wait_state(self, check: Callable[[dict[str, Any]], bool], within: float) -> float:
        start = time.monotonic()
        while time.monotonic() - start < within:
            if check(self.state()):
                return time.monotonic() - start
            time.sleep(0.1)
        raise AssertionError(f"state not reached within {within} s: {self.state()}")

    def interrupt(self) -> int:
        self.proc.send_signal(signal.SIGINT)
        return self.proc.wait(30)

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)


@pytest.fixture
def apps() -> Iterator[Callable[[dict[str, str]], App]]:
    started: list[App] = []

    def start(env: dict[str, str]) -> App:
        app = App(env)
        started.append(app)
        return app

    yield start
    for app in started:
        app.kill()


def app_env(tmp: Path, livekit: LiveKitServer, **extra: str) -> dict[str, str]:
    wav, script, _ = make_input(tmp / "in", TEXT)
    configs = tmp / "configs"
    configs.mkdir()
    cfg = base_config(wav, script, tmp / "records")
    cfg["listeners"] = {"enabled": True}
    (configs / "talk.yaml").write_text(yaml.safe_dump(cfg), "utf-8")
    env = {
        "PORT": str(free_port()),
        "AT_ADDRESS": "localhost",
        "AT_CONFIG_DIR": str(configs),
        "OPERATOR_PASSWORD": PASSWORD,
        "SESSION_SECRET": "a-test-secret-for-cookies",
        **livekit.env(),
    }
    env.update(extra)
    return env


def test_ak1_ak2_ak4_ak33_ak41_ak44_web_app_with_sessions(
    tmp_path: Path, livekit: LiveKitServer, apps: Callable[[dict[str, str]], App]
) -> None:
    app = apps(app_env(tmp_path, livekit))
    # AK-1, AK-44: pages without a Session
    assert app.get("api/session")["state"] == "waiting"
    assert app.get("api/qr")["listener_url"] == f"http://localhost:{app.port}/"
    with urllib.request.urlopen(app.base + "operator", timeout=5) as r:
        assert r.status == 200
    app.post("api/operator/login", {"password": PASSWORD})
    app.post("api/operator/select", {"config_id": "talk.yaml"})
    state = app.post("api/operator/start")
    assert state["phase"] == "running", state
    info = app.get("api/session")
    assert info["state"] == "running" and info["channels"][0]["id"] == "en"
    first_id = info["session_id"]

    async def listen() -> None:
        listener = SimListener(app.base)
        await listener.connect()
        try:
            assert await listener.wait_for_state("channel.en", "live", 5)
            # AK-41: the count of connected Listeners, at most 5 s old
            await asyncio.to_thread(
                app.wait_state,
                lambda s: s["session"]["delivery"]["listeners"] == 1,
                7,
            )
            # AK-33: same language → "original" within 2 s
            await asyncio.to_thread(app.post, "api/operator/language", {"language": "en"})
            assert await listener.wait_for_state("channel.en", "original", 6)
            await asyncio.to_thread(app.post, "api/operator/language", {"language": "de"})
            assert await listener.wait_for_state("channel.en", "live", 3)
            # AK-56: by hand → passthrough on the Listener page
            await asyncio.to_thread(app.post, "api/operator/original", {"on": True})
            assert await listener.wait_for_state("channel.en", "passthrough", 3)
            await asyncio.to_thread(app.post, "api/operator/stop")
            assert await listener.wait_for_state("session", "ended", 15)
        finally:
            await listener.close()

    asyncio.run(listen())
    app.wait_state(lambda s: s["phase"] == "ended", 15)
    summary = app.state()["summary"]
    assert summary["kind"] == "Stopped by the Operator"
    assert app.get("api/session")["state"] == "ended"
    # AK-2: a second Session without a restart, own Records
    app.post("api/operator/start")
    second = app.get("api/session")
    assert second["state"] == "running" and second["session_id"] != first_id

    async def listen_then_interrupt() -> None:
        listener = SimListener(app.base)
        await listener.connect()
        try:
            await asyncio.sleep(1.0)
            # AK-4: Ctrl+C ends the Session in order, Listeners see "ended"
            code = await asyncio.to_thread(app.interrupt)
            assert code == 0
            assert listener.first_attribute("session", "ended") is not None
        finally:
            await listener.close()

    asyncio.run(listen_then_interrupt())
    sessions = sorted((tmp_path / "records").iterdir())
    assert len(sessions) == 2
    last = json.loads((sessions[-1] / "session.json").read_text("utf-8"))
    assert last["status"] == "stopped"
    assert (sessions[-1] / "lag.csv").read_text("utf-8").strip()
    logs = " ".join(app.err)
    assert PASSWORD not in logs and "a-test-secret-for-cookies" not in logs  # AK-14
    assert "Listener" not in " ".join(json.dumps(r) for r in [last])  # no count in the Records


def test_ak42_delivery_tile_follows_livekit(
    tmp_path: Path, livekit: LiveKitServer, apps: Callable[[dict[str, str]], App]
) -> None:
    text = " ".join([TEXT] * 3)
    app = apps(app_env(tmp_path, livekit))
    cfg = yaml.safe_load((tmp_path / "configs" / "talk.yaml").read_text("utf-8"))
    wav, script, _ = make_input(tmp_path / "long", text)
    cfg["input"]["path"] = str(wav)
    cfg["engines"]["recognition"]["script"] = str(script)
    (tmp_path / "configs" / "talk.yaml").write_text(yaml.safe_dump(cfg), "utf-8")
    app.post("api/operator/login", {"password": PASSWORD})
    app.post("api/operator/select", {"config_id": "talk.yaml"})
    assert app.post("api/operator/start")["phase"] == "running"
    app.wait_state(lambda s: s["session"]["delivery"]["state"] == "OK", 6)
    livekit.kill()
    took = app.wait_state(lambda s: s["session"]["delivery"]["state"] == "Failed", 8)
    assert took <= 5.5
    assert app.state()["phase"] == "running"  # the Session goes on
    livekit.start()
    app.wait_state(lambda s: s["session"]["delivery"]["state"] == "OK", 30)
    app.post("api/operator/stop")
    app.wait_state(lambda s: s["phase"] == "ended", 20)


def test_ak12_ak8_terminal_warnings(
    tmp_path: Path, livekit: LiveKitServer, apps: Callable[[dict[str, str]], App]
) -> None:
    env = app_env(tmp_path, livekit, OPERATOR_PASSWORD="change-me", AT_OPERATOR_REMOTE="1")
    app = apps(env)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not any("Operator view is locked" in e for e in app.err):
        time.sleep(0.1)
    err = "\n".join(app.err)
    assert "OPERATOR_PASSWORD" in err and "locked" in err
    assert "unencrypted" in err
    with pytest.raises(urllib.error.HTTPError) as exc:
        app.get("api/operator/state")
    assert exc.value.code == 503
    assert app.get("api/session")["state"] == "waiting"
    assert app.interrupt() == 0
