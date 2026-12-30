"""PROJ-4 without a LiveKit server: config, QR codes, checks, audio feed, web API, load test."""

from __future__ import annotations

import asyncio
import base64
import json
import socket
import subprocess
import sys
from array import array
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import zxingcpp
from fastapi.testclient import TestClient
from helpers import base_config, make_input, write_config

from audio_translator.app import create_app
from audio_translator.audio import SAMPLE_RATE
from audio_translator.config import WifiSection, load_config, parse_config
from audio_translator.errors import ConfigError
from audio_translator.listeners import network, preflight, qr
from audio_translator.listeners.delivery import Delivery
from audio_translator.listeners.loadtest import ListenerResult, Report
from audio_translator.listeners.network import Candidate
from audio_translator.listeners.preflight import DeliveryError, DeliveryPlan
from audio_translator.listeners.publisher import FRAME, ChannelFeed, Publisher
from audio_translator.listeners.web import ListenerInfo
from audio_translator.logs import SessionLog

# Delivery checks need the built Listener page (fresh checkout: `test` runs before `build`).
pytestmark = pytest.mark.usefixtures("frontend_built")


def config_dict(tmp: Path, listeners: dict[str, Any] | None = None) -> dict[str, Any]:
    wav, script, _ = make_input(tmp / "in", "Guten Morgen.")
    cfg = base_config(wav, script, tmp / "records")
    if listeners is not None:
        cfg["listeners"] = listeners
    return cfg


# --- config -------------------------------------------------------------------------------


def test_ak2_delivery_is_off_by_default(tmp_path: Path) -> None:
    loaded = parse_config(config_dict(tmp_path))
    assert loaded.config.listeners.enabled is False
    assert loaded.config.listeners.wifi is None


def test_port_defaults_to_env_then_8000(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PORT", raising=False)
    assert parse_config(config_dict(tmp_path, {"enabled": True})).config.listeners.port == 8000
    monkeypatch.setenv("PORT", "9123")
    assert parse_config(config_dict(tmp_path, {"enabled": True})).config.listeners.port == 9123
    cfg = config_dict(tmp_path, {"enabled": True, "port": 8443})
    assert parse_config(cfg).config.listeners.port == 8443


@pytest.mark.parametrize(
    ("wifi", "field"),
    [
        ({"ssid": "Guest"}, "listeners.wifi"),
        ({"ssid": "Guest", "password": "x", "security": "nopass"}, "listeners.wifi"),
        ({"ssid": "", "password": "x"}, "listeners.wifi.ssid"),
        ({"ssid": "Guest", "password": "x", "security": "WPA3"}, "listeners.wifi.security"),
    ],
)
def test_invalid_wifi_is_a_config_error(tmp_path: Path, wifi: dict[str, Any], field: str) -> None:
    with pytest.raises(ConfigError) as exc:
        parse_config(config_dict(tmp_path, {"enabled": True, "wifi": wifi}))
    assert [f for f, _ in exc.value.issues] == [field]


def test_unknown_listeners_field_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as exc:
        parse_config(config_dict(tmp_path, {"enabled": True, "adress": "x"}))
    assert exc.value.issues[0][0] == "listeners.adress"


# --- QR codes (AK-14) ---------------------------------------------------------------------


def decode(payload: str) -> str:
    """Render the QR code like the pages do and read it back with a QR reader."""
    matrix = np.array(qr._make(payload).matrix, dtype=np.uint8)
    matrix = np.pad(matrix, 4)
    image = np.where(np.kron(matrix, np.ones((8, 8), dtype=np.uint8)) > 0, 0, 255).astype(np.uint8)
    results = zxingcpp.read_barcodes(image)
    assert len(results) == 1
    return str(results[0].text)


def parse_wifi(text: str) -> dict[str, str]:
    assert text.startswith("WIFI:") and text.endswith(";;")
    fields: dict[str, str] = {}
    body, key, current, escaped = text[5:-1], "", "", False
    for char in body:
        if escaped:
            current += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":" and not key:
            key, current = current, ""
        elif char == ";":
            fields[key], key, current = current, "", ""
        else:
            current += char
    return fields


def test_ak14_listener_qr_reads_as_the_exact_address() -> None:
    url = "http://192.168.178.20:8000/"
    assert decode(url) == url


@pytest.mark.parametrize(
    ("ssid", "password"),
    [
        ("Gäste-WLAN", "geheim123"),
        ('Guest;Net "1"', 'p@ss:w,rd\\x;"'),
        ("Café:Wi,Fi", "äöü ß€ 😀"),
    ],
)
def test_ak14_wifi_qr_survives_special_characters(ssid: str, password: str) -> None:
    wifi = WifiSection(ssid=ssid, password=password)
    fields = parse_wifi(decode(qr.wifi_payload(wifi)))
    assert fields == {"T": "WPA", "S": ssid, "P": password}


def test_wifi_without_password() -> None:
    wifi = WifiSection(ssid="Open", security="nopass")
    assert qr.wifi_payload(wifi) == "WIFI:T:nopass;S:Open;;"


def test_ak13_svg_is_dark_on_white() -> None:
    svg = qr.svg("http://x/", "title")
    assert 'fill="#fff"' in svg and 'stroke="#000"' in svg
    assert "<title>title</title>" in svg


def test_ak9_terminal_qr_is_text() -> None:
    text = qr.terminal("http://192.168.1.2:8000/")
    assert len(text.splitlines()) > 10
    assert "█" in text


# --- network address (AK-7, AK-8, EC-9) -------------------------------------------------


def test_ak7_detected_address_prefers_the_route(monkeypatch: pytest.MonkeyPatch) -> None:
    found = [Candidate("172.17.0.1", "docker0"), Candidate("192.168.1.20", "wlan0")]
    monkeypatch.setattr(preflight, "candidates", lambda: found)
    monkeypatch.setattr(preflight, "route_address", lambda: "192.168.1.20")
    assert preflight.resolve_address(None) == ("192.168.1.20", found)


def test_ak7_without_route_a_private_address_wins() -> None:
    found = [Candidate("8.8.4.4", "eth1"), Candidate("10.0.0.5", "eth0")]
    assert network.choose(found, None) == found[1]


def test_ak7_detected_addresses_are_real_interfaces() -> None:
    for c in network.candidates():
        assert not c.address.startswith(("127.", "169.254."))
        assert c.interface


def test_ak8_address_from_the_config_is_used_as_is() -> None:
    assert preflight.resolve_address("venue-laptop.local") == ("venue-laptop.local", [])
    assert preflight.public_url("ws://localhost:7880", "10.1.2.3") == "ws://10.1.2.3:7880"
    assert preflight.public_url("ws://livekit.venue:7880", "10.1.2.3") == "ws://livekit.venue:7880"


def test_ec9_no_network_and_no_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preflight, "candidates", lambda: [])
    with pytest.raises(DeliveryError, match=r"listeners\.address"):
        preflight.resolve_address(None)


def test_loopback_names() -> None:
    assert network.is_loopback("localhost")
    assert network.is_loopback("127.0.0.1")
    assert network.is_loopback("::1")
    assert not network.is_loopback("192.168.1.2")
    assert not network.is_loopback("venue.local")


# --- checks before the start (AK-4, AK-5, AK-6, AK-37) -----------------------------------


def run_preflight(tmp: Path, listeners: dict[str, Any], env: dict[str, str], **kw: Any) -> Any:
    loaded = load_config(write_config(tmp, config_dict(tmp, listeners)))
    return asyncio.run(preflight.preflight(loaded, env=env, **{"simulated": False, **kw}))


DEV_ENV = {"LIVEKIT_URL": "ws://localhost:1", "LIVEKIT_API_KEY": "devkey"}


def test_ak5_accelerated_mode_is_refused(tmp_path: Path) -> None:
    with pytest.raises(DeliveryError, match="real time"):
        run_preflight(tmp_path, {"enabled": True}, {}, simulated=True)


def test_ak4_missing_keys_are_named(tmp_path: Path) -> None:
    with pytest.raises(DeliveryError, match="LIVEKIT_API_SECRET not set") as exc:
        run_preflight(tmp_path, {"enabled": True, "address": "localhost"}, DEV_ENV)
    assert "LIVEKIT_API_KEY and" not in str(exc.value)


def test_ak37_development_keys_only_on_localhost(tmp_path: Path) -> None:
    env = {**DEV_ENV, "LIVEKIT_API_SECRET": "secret"}
    with pytest.raises(DeliveryError, match="development keys") as exc:
        run_preflight(tmp_path, {"enabled": True, "address": "192.168.1.20"}, env)
    assert "secret" not in str(exc.value).replace("LIVEKIT_API_SECRET", "")


def test_ak6_port_in_use_is_named(tmp_path: Path) -> None:
    with socket.socket() as busy:
        busy.bind(("0.0.0.0", 0))
        busy.listen()
        port = busy.getsockname()[1]
        env = {**DEV_ENV, "LIVEKIT_API_SECRET": "secret"}
        with pytest.raises(DeliveryError, match=f"port {port} .*already in use"):
            run_preflight(tmp_path, {"enabled": True, "address": "localhost", "port": port}, env)


@pytest.mark.parametrize(
    ("held_on", "address"),
    [("127.0.0.1", "0.0.0.0"), ("0.0.0.0", "localhost"), ("127.0.0.1", "localhost")],
)
def test_ak6_port_held_by_another_program_is_refused(held_on: str, address: str) -> None:
    # On macOS/BSD, SO_REUSEADDR alone would let 0.0.0.0 and 127.0.0.1 share the port
    with socket.socket() as busy:
        busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        busy.bind((held_on, 0))
        busy.listen()
        port = busy.getsockname()[1]
        with pytest.raises(DeliveryError, match=f"port {port} .*already in use"):
            preflight.bind_port(address, port)


def test_ak6_probe_sees_a_listening_program() -> None:
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        assert preflight._someone_listens("127.0.0.1", port)
    assert not preflight._someone_listens("127.0.0.1", port)


def test_ak6_port_can_be_taken_again_right_after_a_session() -> None:
    first = preflight.bind_port("localhost", 0)
    port = first.getsockname()[1]
    first.setblocking(True)
    with socket.create_connection(("127.0.0.1", port)) as client:
        conn, _ = first.accept()
        conn.close()  # the server closes first: its side stays in TIME_WAIT
        client.recv(1)
    first.close()
    again = preflight.bind_port("localhost", port)
    again.close()


# --- the audio feed to LiveKit ------------------------------------------------------------


def tone(n: int, value: int = 1000) -> array[int]:
    return array("h", [value] * n)


def test_feed_fills_gaps_with_silence_and_keeps_positions() -> None:
    feed = ChannelFeed()
    feed.write(0.02, tone(FRAME))  # 20 ms in: 10 ms...30 ms is not written yet
    first = feed.take(FRAME)
    assert first is not None and max(first) == 0
    assert feed.take(FRAME) is None  # not due yet
    second = feed.take(2 * FRAME)
    assert second is not None and max(second) == 0
    third = feed.take(3 * FRAME)
    assert third is not None and list(third) == [1000] * FRAME


def test_feed_drops_audio_that_comes_too_late() -> None:
    feed = ChannelFeed()
    assert feed.take(2 * FRAME) is not None and feed.take(2 * FRAME) is not None
    feed.write(0.0, tone(3 * FRAME))  # the first 20 ms are already gone
    frame = feed.take(3 * FRAME)
    assert frame is not None and list(frame) == [1000] * FRAME
    assert feed.take(3 * FRAME) is None  # nothing more is due


def test_feed_skips_ahead_to_the_live_position() -> None:
    feed = ChannelFeed()
    feed.write(0.0, tone(SAMPLE_RATE))
    feed.skip_to(SAMPLE_RATE - FRAME)
    assert feed.position == SAMPLE_RATE - FRAME
    frame = feed.take(SAMPLE_RATE)
    assert frame is not None and feed.take(10 * SAMPLE_RATE) is not None


def test_feed_is_drained_after_close() -> None:
    feed = ChannelFeed()
    feed.write(0.0, tone(FRAME))
    feed.close(0.02)
    assert not feed.drained
    assert feed.take(10 * FRAME) is not None
    assert feed.take(10 * FRAME) is not None
    assert feed.drained


# --- web API (AK-15, AK-34, AK-35) --------------------------------------------------------


def jwt_claims(token: str) -> dict[str, Any]:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    claims: dict[str, Any] = json.loads(base64.urlsafe_b64decode(payload))
    return claims


def make_publisher() -> Publisher:
    return Publisher(
        url="ws://localhost:7880",
        api_key="key",
        api_secret="a-secret-that-is-long-enough-for-hmac-sha256!!",
        room="session-test",
        channels=["en"],
        log=SessionLog(),
    )


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TimeoutError(), "no answer within 5 s"),
        (ConnectionError(), "ConnectionError"),
        (RuntimeError("engine: bad token"), "engine: bad token"),
    ],
)
def test_ak3_start_failure_always_names_a_reason(
    error: Exception, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    publisher = make_publisher()

    async def fail() -> None:
        raise error

    monkeypatch.setattr(publisher, "_connect", fail)
    with pytest.raises(DeliveryError) as exc:
        asyncio.run(publisher.start())
    message = str(exc.value)
    assert message.startswith("cannot publish to the LiveKit server at ws://localhost:7880: ")
    assert reason in message
    assert not message.rstrip().endswith(":")


def make_client(wifi: WifiSection | None = None) -> TestClient:
    publisher = make_publisher()
    info = ListenerInfo(
        session_id="s1",
        room="session-test",
        channels=["en"],
        listener_url="http://10.0.0.5:8000/",
        qr_url="http://10.0.0.5:8000/qr",
        livekit_url="ws://10.0.0.5:7880",
        wifi=wifi,
        make_token=publisher.listener_token,
    )
    return TestClient(create_app(info))


def test_ak15_session_info_lists_channels_with_own_name_and_code() -> None:
    response = make_client().get("/api/session")
    assert response.status_code == 200
    assert response.json() == {
        "state": "running",
        "channels": [{"id": "en", "name": "English", "code": "EN"}],
        "livekit_url": "ws://10.0.0.5:7880",
        "session_id": "s1",  # PROJ-5: pages notice a new Session
    }
    assert response.headers["cache-control"] == "no-store"


def test_ak34_listener_key_allows_listening_only() -> None:
    client = make_client()
    a = client.post("/api/token", json={"channel": "en"}).json()
    b = client.post("/api/token", json={"channel": "en"}).json()
    claims = jwt_claims(a["token"])
    video = claims["video"]
    assert video["roomJoin"] is True and video["room"] == "session-test"
    assert video["canSubscribe"] is True
    assert video["canPublish"] is False
    assert video["canPublishData"] is False
    assert video["hidden"] is True
    assert video.get("canUpdateOwnMetadata", False) is False
    assert claims["sub"] != jwt_claims(b["token"])["sub"]  # every connection is its own
    assert claims["sub"].startswith("listener-")
    assert a["livekit_url"] == "ws://10.0.0.5:7880"


def test_unknown_channel_gets_no_key() -> None:
    assert make_client().post("/api/token", json={"channel": "fr"}).status_code == 404


def test_ak35_no_cookies_anywhere() -> None:
    client = make_client(WifiSection(ssid="Guest", password="pw"))
    for method, url in [
        ("GET", "/api/session"),
        ("POST", "/api/token"),
        ("GET", "/api/qr"),
        ("GET", "/api/qr/listener.svg"),
        ("GET", "/api/qr/wifi.svg"),
        ("GET", "/health"),
    ]:
        response = client.request(method, url, json={"channel": "en"})
        assert response.status_code == 200, url
        assert "set-cookie" not in response.headers


def test_ak10_qr_info_and_codes() -> None:
    client = make_client()
    assert client.get("/api/qr").json() == {"listener_url": "http://10.0.0.5:8000/", "wifi": None}
    svg = client.get("/api/qr/listener.svg")
    assert svg.headers["content-type"].startswith("image/svg+xml")
    assert "http://10.0.0.5:8000/" in svg.text  # in the title
    assert client.get("/api/qr/wifi.svg").status_code == 404  # AK-12


def test_ak11_wifi_in_qr_info() -> None:
    client = make_client(WifiSection(ssid="Gäste", password="p;w"))
    assert client.get("/api/qr").json()["wifi"] == {
        "ssid": "Gäste",
        "password": "p;w",
        "security": "WPA",
    }
    assert client.get("/api/qr/wifi.svg").status_code == 200


def test_without_a_session_the_api_says_so() -> None:
    client = TestClient(create_app())
    assert client.get("/api/session").status_code == 404
    assert client.post("/api/token", json={"channel": "en"}).status_code == 404


# --- terminal output (AK-7, AK-9) ---------------------------------------------------------


def make_plan(detected: list[Candidate]) -> DeliveryPlan:
    return DeliveryPlan(
        address="192.168.1.20",
        port=8000,
        sock=socket.socket(),
        livekit_url="ws://localhost:7880",
        public_livekit_url="ws://192.168.1.20:7880",
        api_key="k",
        api_secret="s",
        wifi=None,
        detected=detected,
    )


def test_ak7_ak9_terminal_names_all_addresses_and_the_chosen_one() -> None:
    plan = make_plan([Candidate("192.168.1.20", "wlan0"), Candidate("172.17.0.1", "docker0")])
    text = Delivery(plan, ["en"], SessionLog()).describe()
    plan.close()
    assert "192.168.1.20 (wlan0), 172.17.0.1 (docker0)" in text
    assert "Using 192.168.1.20" in text
    assert "Listener page: http://192.168.1.20:8000/" in text
    assert "QR page:       http://192.168.1.20:8000/qr" in text
    assert "█" in text


def test_ak9_address_from_config_lists_no_candidates() -> None:
    plan = make_plan([])
    text = Delivery(plan, ["en"], SessionLog()).describe()
    plan.close()
    assert "Network addresses" not in text
    assert text.startswith("Listener page: http://192.168.1.20:8000/")


# --- load test verdict (AK-32) ------------------------------------------------------------


def result(**kw: Any) -> ListenerResult:
    base: dict[str, Any] = {
        "connected_once": True,
        "connected_at_end": True,
        "received": 1000,
        "up_s": 20.0,
    }
    base.update(kw)
    return ListenerResult(**base)


def test_ak32_passes_only_if_all_connected_none_failed_and_loss_below_1_pct() -> None:
    assert Report(2, 20, "en", [result(), result()]).passed
    assert not Report(2, 20, "en", [result(), result(connected_once=False)]).passed
    assert not Report(2, 20, "en", [result(), result(connected_at_end=False)]).passed
    lossy = Report(2, 20, "en", [result(lost=30), result()])
    assert lossy.loss_pct == pytest.approx(100 * 30 / 2030)
    assert not lossy.passed
    assert Report(2, 20, "en", [result(lost=10), result()]).passed


def test_ak32_listeners_without_audio_fail_and_are_named() -> None:
    # 200 connected, every second one without a single packet (the reviewer's case)
    results = [result() if i % 2 else result(received=0) for i in range(200)]
    report = Report(200, 20, "en", results)
    assert report.connected == 200 and report.failed == 0
    assert report.without_audio == list(range(1, 201, 2))
    assert report.loss_pct > 40
    assert not report.passed
    text = report.text()
    assert "Without audio:      100 (Listener #1, #3," in text
    assert "+80 more" in text and "Result: FAILED" in text


def test_ak32_audio_missing_while_connected_counts_as_loss() -> None:
    # 20 s connected → ~975 packets expected; 900 arrived, none reported lost
    report = Report(1, 20, "en", [result(received=900)])
    assert report.without_audio == []
    assert report.loss_pct == pytest.approx(100 * 75 / 975)
    assert not report.passed


def test_ak32_listeners_without_statistics_fail_and_are_named() -> None:
    report = Report(2, 20, "en", [result(), result(received=0, stats_missing=1)])
    assert report.without_stats == [2]
    assert report.without_audio == []
    assert not report.passed
    assert "Without statistics: 1 (Listener #2)" in report.text()


def test_ak32_slow_connects_fail_and_are_named() -> None:
    report = Report(3, 20, "en", [result(), result(slow_connects=1), result()])
    assert report.slow_to_connect == [2]
    assert report.connected == 3 and report.failed == 0
    assert not report.passed
    assert "Slow to connect:    1 (Listener #2) (limit 10 s)" in report.text()


def test_ak32_slow_connect_is_not_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 6: the running connect must finish, not be cancelled at the time limit."""
    from audio_translator.listeners import loadtest

    monkeypatch.setattr(loadtest, "CONNECT_TIMEOUT_S", 0.01)
    state: dict[str, bool] = {}

    async def slow_connect() -> None:
        try:
            await asyncio.sleep(0.1)
            state["finished"] = True
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    listener = ListenerResult()
    asyncio.run(loadtest._connect(slow_connect(), 0.0, listener))
    assert state == {"finished": True}
    assert listener.slow_connects == 1
    assert any("longer than 0.01 s" in e for e in listener.errors)


def test_ak32_statistics_error_is_recorded() -> None:
    from audio_translator.listeners import loadtest

    class BrokenRoom:
        async def get_rtc_stats(self) -> Any:
            raise RuntimeError("engine closed")

    listener = ListenerResult(connected_once=True)
    asyncio.run(loadtest._collect(BrokenRoom(), listener))  # type: ignore[arg-type]
    assert listener.stats_missing == 1
    assert any("engine closed" in e for e in listener.errors)


def test_ak32_time_without_connection_counts_as_loss() -> None:
    report = Report(1, 20, "en", [result(down_s=1.0)])  # 50 packets/s missed for 1 s
    assert report.loss_pct == pytest.approx(100 * 50 / 1050)
    assert report.failed == 0
    text = report.text()
    assert "Connected:          1 of 1" in text and "Result: FAILED" in text


def test_ak2_session_without_delivery_needs_no_livekit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from helpers import run_config

    monkeypatch.setenv("LIVEKIT_URL", "ws://localhost:1")
    monkeypatch.delenv("LIVEKIT_API_KEY", raising=False)
    outcome = run_config(config_dict(tmp_path), tmp_path)
    assert outcome.status == "completed" and outcome.ok == 1


def test_svg_title_is_escaped() -> None:
    """A Wi-Fi name with markup must not turn the QR image into a script (XSS)."""
    svg = qr.svg("x", "Wi-Fi QR code: <script>alert(1)</script>")
    assert "<script>" not in svg
    assert "&lt;script&gt;" in svg


def test_preflight_names_a_missing_listener_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(preflight, "FRONTEND_DIST", tmp_path / "no-dist")
    with pytest.raises(DeliveryError, match="Listener page is not built"):
        run_preflight(tmp_path, {"enabled": True, "address": "localhost"}, DEV_ENV)


@pytest.mark.parametrize("code", [0, 1])
def test_ak32_exit_after_livekit_keeps_output_and_code(code: int) -> None:
    """Review B-3: with livekit.rtc loaded the process ends without the native cleanup, but
    the exit code stays and buffered output to a pipe is not lost."""
    script = (
        "import logging, sys\n"
        "from livekit import rtc\n"
        "from audio_translator.__main__ import _exit\n"
        "logging.basicConfig(stream=sys.stderr)\n"
        "print('report line')\n"
        "logging.getLogger('x').warning('log line')\n"
        f"_exit({code})\n"
        "print('never')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == code
    assert result.stdout == "report line\n"
    assert "log line" in result.stderr
