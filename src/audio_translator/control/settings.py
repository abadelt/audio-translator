"""Settings of the web app, from environment variables (PROJ-5, see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import ValidationError

from audio_translator.config import WifiSection, validation_issues
from audio_translator.listeners.network import is_loopback

EXAMPLE_VALUES = {
    "OPERATOR_PASSWORD": {"change-me"},
    "SESSION_SECRET": {"change-me-to-a-long-random-string"},
}
"""The values from .env.example: they lock the Operator view like a missing value (AK-12)."""

TRUE = {"1", "true", "yes", "on"}


@dataclass
class AppSettings:
    config_dir: Path
    port: int
    address: str | None
    """Address of the Listener page, QR code and LiveKit for phones; None: detect."""
    bind_host: str
    remote_operator: bool
    wifi: WifiSection | None
    operator_password: str = field(repr=False)
    session_secret: str = field(repr=False)
    problems: list[str] = field(default_factory=list)
    """Settings that are wrong (shown in the terminal); the app still starts."""

    @property
    def operator_locked(self) -> list[str]:
        """Names of the missing settings that lock the Operator view (AK-12)."""
        missing = []
        for name, value in (
            ("OPERATOR_PASSWORD", self.operator_password),
            ("SESSION_SECRET", self.session_secret),
        ):
            if not value or value in EXAMPLE_VALUES[name]:
                missing.append(name)
        return missing


def _port(env: dict[str, str], problems: list[str]) -> int:
    value = env.get("PORT", "").strip()
    if not value:
        return 8000
    if value.isdigit() and 1 <= int(value) <= 65535:
        return int(value)
    problems.append(f"PORT={value!r} is not a port number; using 8000")
    return 8000


def _wifi(env: dict[str, str], problems: list[str]) -> WifiSection | None:
    ssid = env.get("AT_WIFI_SSID", "").strip()
    if not ssid:
        return None
    data: dict[str, str | None] = {"ssid": ssid, "password": env.get("AT_WIFI_PASSWORD") or None}
    security = env.get("AT_WIFI_SECURITY", "").strip()
    if security:
        data["security"] = security
    try:
        return WifiSection.model_validate(data)
    except ValidationError as exc:
        issues = "; ".join(f"{f}: {r}" for f, r in validation_issues(exc))
        problems.append(f"Wi-Fi settings (AT_WIFI_*) ignored: {issues}")
        return None


def load_settings(env: dict[str, str] | None = None) -> AppSettings:
    env = dict(os.environ) if env is None else env
    problems: list[str] = []
    address = env.get("AT_ADDRESS", "").strip() or None
    host = env.get("HOST", "").strip()
    if not host:
        host = "127.0.0.1" if address is not None and is_loopback(address) else "0.0.0.0"
    return AppSettings(
        config_dir=Path(env.get("AT_CONFIG_DIR", "").strip() or "config").expanduser(),
        port=_port(env, problems),
        address=address,
        bind_host=host,
        remote_operator=env.get("AT_OPERATOR_REMOTE", "").strip().lower() in TRUE,
        wifi=_wifi(env, problems),
        operator_password=env.get("OPERATOR_PASSWORD", ""),
        session_secret=env.get("SESSION_SECRET", ""),
        problems=problems,
    )
