"""PROJ-5: access to the Operator view, login, lockout, other websites (AK-5, AK-7 to AK-14)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from audio_translator.app import create_app
from audio_translator.control.api import OperatorAccess
from audio_translator.control.auth import COOKIE_NAME, LOCK_S, LOGIN_TTL_S, Auth, is_local_client
from audio_translator.control.controller import Controller
from audio_translator.control.server import warnings
from audio_translator.control.settings import AppSettings, load_settings

PASSWORD = "correct horse battery"
SECRET = "a-long-secret-for-the-cookies-0123456789"
LOCAL = ("127.0.0.1", 50000)
REMOTE = ("192.168.1.23", 50000)
WRITE = {"X-Operator-Request": "1"}


def settings(tmp: Path, **env: str) -> AppSettings:
    base = {
        "OPERATOR_PASSWORD": PASSWORD,
        "SESSION_SECRET": SECRET,
        "AT_CONFIG_DIR": str(tmp),
        "AT_ADDRESS": "localhost",
    }
    base.update(env)
    return load_settings({k: v for k, v in base.items() if v != "-"})


def client(s: AppSettings, address: tuple[str, int] = LOCAL) -> TestClient:
    controller = Controller(s)
    access = OperatorAccess(s)
    return TestClient(create_app(controller, controller=controller, access=access), client=address)


def login(c: TestClient, password: str = PASSWORD) -> int:
    return c.post("/api/operator/login", json={"password": password}, headers=WRITE).status_code


OPERATOR_ROUTES = [
    ("GET", "/api/operator/state"),
    ("GET", "/api/operator/configs"),
    ("GET", "/api/operator/inputs"),
    ("GET", "/api/operator/level"),
    ("POST", "/api/operator/start"),
    ("POST", "/api/operator/stop"),
    ("POST", "/api/operator/language"),
    ("POST", "/api/operator/original"),
    ("POST", "/api/operator/select"),
]


def test_ak7_other_devices_get_404_even_when_logged_in(tmp_path: Path) -> None:
    s = settings(tmp_path)
    local = client(s)
    assert login(local) == 200
    cookie = local.cookies.get(COOKIE_NAME)
    assert cookie
    remote = client(s, REMOTE)
    remote.cookies.set(COOKIE_NAME, cookie)
    for path in ["/operator", "/operator.html", "/api/operator/status", "/api/operator/login"]:
        method = "POST" if path.endswith("login") else "GET"
        assert remote.request(method, path, headers=WRITE).status_code == 404, path
    for method, path in OPERATOR_ROUTES:
        assert remote.request(method, path, headers=WRITE, json={}).status_code == 404, path
    # Listener page and QR page stay reachable
    assert remote.get("/api/session").status_code == 200
    assert remote.get("/api/qr").status_code == 200


def test_ak8_network_access_when_switched_on(tmp_path: Path) -> None:
    s = settings(tmp_path, AT_OPERATOR_REMOTE="1")
    remote = client(s, REMOTE)
    assert remote.get("/api/operator/state").status_code == 401
    assert login(remote) == 200
    assert remote.get("/api/operator/state").status_code == 200
    text = " ".join(warnings(s, []))
    assert "unencrypted" in text and "separate network" in text


def test_ak9_nothing_without_login(tmp_path: Path) -> None:
    c = client(settings(tmp_path))
    for method, path in OPERATOR_ROUTES:
        r = c.request(method, path, headers=WRITE, json={"language": "en", "on": True})
        assert r.status_code == 401, path
        assert "session" not in r.text.lower() or "login" in r.text.lower()
    status = c.get("/api/operator/status").json()
    assert status == {"locked": [], "logged_in": False, "retry_after_s": 0, "remote": False}


def test_ak10_login_lasts_12_hours_also_after_a_restart(tmp_path: Path) -> None:
    clock = [1_000_000.0]
    auth = Auth(PASSWORD, SECRET, now=lambda: clock[0])
    result = auth.login(PASSWORD)
    assert result.ok and result.cookie
    restarted = Auth(PASSWORD, SECRET, now=lambda: clock[0])
    assert restarted.valid(result.cookie)
    clock[0] += LOGIN_TTL_S - 1
    assert restarted.valid(result.cookie)
    clock[0] += 2
    assert not restarted.valid(result.cookie)
    # a new password ends old logins; a forged signature is refused
    assert not Auth("another password", SECRET).valid(auth.issue())
    assert not auth.valid(auth.issue()[:-2] + "xx")


def test_ak10_log_out_ends_the_login_in_this_browser(tmp_path: Path) -> None:
    c = client(settings(tmp_path))
    assert login(c) == 200
    assert c.get("/api/operator/state").status_code == 200
    assert c.post("/api/operator/logout", headers=WRITE).status_code == 200
    assert c.get("/api/operator/state").status_code == 401


def test_ak10_cookie_flags(tmp_path: Path) -> None:
    c = client(settings(tmp_path))
    r = c.post("/api/operator/login", json={"password": PASSWORD}, headers=WRITE)
    header = r.headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=strict" in header
    assert f"max-age={LOGIN_TTL_S}" in header


def test_ak11_wrong_password_and_lockout() -> None:
    mono = [0.0]
    auth = Auth(PASSWORD, SECRET, monotonic=lambda: mono[0])
    for _ in range(4):
        r = auth.login("wrong")
        assert not r.ok and r.retry_after_s == 0
    r = auth.login("wrong")
    assert not r.ok and r.retry_after_s == LOCK_S
    # locked: even the right password is not taken, the wait time is shown
    r = auth.login(PASSWORD)
    assert not r.ok and 0 < r.retry_after_s <= LOCK_S
    mono[0] += LOCK_S + 0.1
    assert auth.login(PASSWORD).ok


def test_ak11_api_answers_without_hint(tmp_path: Path) -> None:
    c = client(settings(tmp_path))
    r = c.post("/api/operator/login", json={"password": "nope"}, headers=WRITE)
    assert r.status_code == 401
    assert PASSWORD not in r.text
    for _ in range(4):
        r = c.post("/api/operator/login", json={"password": "nope"}, headers=WRITE)
    assert r.status_code == 429
    assert r.json()["retry_after_s"] == pytest.approx(30, abs=1)
    assert c.get("/api/operator/status").json()["retry_after_s"] > 25


@pytest.mark.parametrize(
    ("env", "missing"),
    [
        ({"OPERATOR_PASSWORD": "-"}, ["OPERATOR_PASSWORD"]),
        ({"OPERATOR_PASSWORD": "change-me"}, ["OPERATOR_PASSWORD"]),
        ({"SESSION_SECRET": "change-me-to-a-long-random-string"}, ["SESSION_SECRET"]),
        ({"OPERATOR_PASSWORD": "", "SESSION_SECRET": "-"}, ["OPERATOR_PASSWORD", "SESSION_SECRET"]),
    ],
)
def test_ak12_missing_or_example_settings_lock_the_view(
    tmp_path: Path, env: dict[str, str], missing: list[str]
) -> None:
    s = settings(tmp_path, **env)
    assert s.operator_locked == missing
    c = client(s)
    status = c.get("/api/operator/status").json()
    assert status["locked"] == missing
    assert login(c, "change-me") == 503
    assert c.get("/api/operator/state").status_code == 503
    assert c.get("/api/session").status_code == 200  # the Listener page works
    assert c.get("/api/qr").status_code == 200
    assert all(name in " ".join(warnings(s, missing)) for name in missing)


def test_ak13_requests_from_other_websites_are_refused(tmp_path: Path) -> None:
    c = client(settings(tmp_path))
    assert login(c) == 200
    # no special header (a form or a simple request from another site)
    assert c.post("/api/operator/stop", json={}).status_code == 403
    # header but another origin
    r = c.post("/api/operator/stop", json={}, headers={**WRITE, "Origin": "http://evil.example"})
    assert r.status_code == 403
    # login from another site is refused, too
    r = c.post(
        "/api/operator/login",
        json={"password": PASSWORD},
        headers={**WRITE, "Origin": "http://evil.example"},
    )
    assert r.status_code == 403
    # no CORS: the app never allows other origins to read answers
    r = c.options(
        "/api/operator/state",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}
    # same origin works
    r = c.post("/api/operator/stop", json={}, headers={**WRITE, "Origin": "http://testserver"})
    assert r.status_code == 409  # allowed, but no Session runs


def test_ak14_no_secrets_in_answers_or_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    c = client(settings(tmp_path))
    login(c, "wrong-guess-123")
    login(c)
    cookie = c.cookies.get(COOKIE_NAME) or ""
    answers = " ".join(
        c.get(p).text
        for p in ["/api/operator/state", "/api/operator/status", "/api/operator/configs"]
    )
    logged = " ".join(r.getMessage() + str(getattr(r, "fields", "")) for r in caplog.records)
    for secret in [PASSWORD, SECRET, cookie, "wrong-guess-123"]:
        assert secret not in answers
        assert secret not in logged
    assert "operator logged in" in logged and "operator login failed" in logged


def test_ak5_session_command_has_no_operator_view() -> None:
    c = TestClient(create_app(), client=LOCAL)
    for path in ["/operator", "/operator.html", "/api/operator/status", "/api/operator/state"]:
        assert c.get(path).status_code == 404


def test_local_client_detection() -> None:
    assert is_local_client("127.0.0.1")
    assert is_local_client("::1")
    assert is_local_client("::ffff:127.0.0.1")
    assert not is_local_client("192.168.1.2")
    assert not is_local_client("testclient")
    assert not is_local_client(None)


def test_ak6_qr_page_shows_the_final_address_before_any_session(tmp_path: Path) -> None:
    s = settings(
        tmp_path, AT_ADDRESS="10.1.2.3", PORT="8123", AT_WIFI_SSID="Gast", AT_WIFI_PASSWORD="pw"
    )
    c = client(s)
    assert c.get("/api/session").json()["state"] == "waiting"
    qr = c.get("/api/qr").json()
    assert qr["listener_url"] == "http://10.1.2.3:8123/"
    assert qr["wifi"]["ssid"] == "Gast"
    assert c.get("/api/qr/listener.svg").status_code == 200
    assert c.get("/api/qr/wifi.svg").status_code == 200


def _raw_get(app: Any, raw_path: str, client_addr: tuple[str, int]) -> int:
    """GET with the path exactly as sent (no normalizing by the HTTP client)."""
    from urllib.parse import unquote

    status: list[int] = []
    messages = [{"type": "http.request", "body": b"", "more_body": False}]

    async def receive() -> dict[str, Any]:
        if messages:
            return messages.pop()
        await asyncio.sleep(1)  # the response is complete by then
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            status.append(message["status"])

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": unquote(raw_path),
        "raw_path": raw_path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": client_addr,
        "server": ("testserver", 80),
    }
    asyncio.run(app(scope, receive, send))
    return status[0]


OTHER_SPELLINGS = [
    "/operator.html",
    "//operator.html",
    "/%2e/operator.html",
    "/./operator.html",
    "/OPERATOR.html",
    "/Operator",
    "//operator",
    "/assets/../operator.html",
    "/%2Foperator.html",
]


def test_ak7_other_spellings_of_the_operator_page_get_404(tmp_path: Path) -> None:
    from audio_translator.app import FRONTEND_DIST, is_operator_file, is_operator_path

    for path in OTHER_SPELLINGS:
        assert is_operator_path(path), path
    assert not is_operator_path("/") and not is_operator_path("/qr")
    assert is_operator_file("OPERATOR.HTML") and is_operator_file("assets/operator-x.js")
    if not (FRONTEND_DIST / "operator.html").is_file():
        pytest.skip("frontend not built")
    s = settings(tmp_path)
    controller = Controller(s)
    app = create_app(controller, controller=controller, access=OperatorAccess(s))
    assets = sorted(p.name for p in (FRONTEND_DIST / "assets").glob("operator*"))
    asset_paths = [f"/assets/{n}" for n in assets] + [f"//assets/{n}" for n in assets]
    for path in OTHER_SPELLINGS + asset_paths + [f"/assets/{n.upper()}" for n in assets]:
        assert _raw_get(app, path, REMOTE) == 404, path
    # on this machine the page and its files are there
    assert _raw_get(app, "/operator", LOCAL) == 200
    for path in [f"/assets/{n}" for n in assets]:
        assert _raw_get(app, path, LOCAL) == 200, path
    # the Listener page stays reachable from other devices
    assert _raw_get(app, "/", REMOTE) == 200
    # in the session command there is no Operator view at all (AK-5)
    plain = create_app()
    for path in ["/operator.html", "//operator.html", "/%2e/operator.html"]:
        assert _raw_get(plain, path, LOCAL) == 404, path
