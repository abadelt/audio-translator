"""QR codes of the Listener page and the Wi-Fi (AK-9 to AK-14)."""

from __future__ import annotations

import io

import segno

from audio_translator.config import WifiSection

_WIFI_SPECIAL = ("\\", ";", ",", ":", '"')


def _escape(value: str) -> str:
    for char in _WIFI_SPECIAL:
        value = value.replace(char, "\\" + char)
    return value


def wifi_payload(wifi: WifiSection) -> str:
    """Wi-Fi network config in the common ``WIFI:`` format, special characters escaped."""
    parts = [f"T:{wifi.security}", f"S:{_escape(wifi.ssid)}"]
    if wifi.password:
        parts.append(f"P:{_escape(wifi.password)}")
    return "WIFI:" + ";".join(parts) + ";;"


def _make(payload: str) -> segno.QRCode:
    # UTF-8 without an ECI header: what phone cameras expect for umlauts and emoji
    return segno.make_qr(payload, error="m", encoding="utf-8")


def svg(payload: str, title: str) -> str:
    """Dark modules on a white background with a quiet zone, scales to any size."""
    out = io.BytesIO()
    _make(payload).save(
        out,
        kind="svg",
        scale=1,
        border=4,
        dark="#000000",
        light="#ffffff",
        xmldecl=False,
        svgns=True,
        title=title,
        omitsize=True,
    )
    return out.getvalue().decode("utf-8")


def terminal(payload: str) -> str:
    """The QR code as text for the terminal (half blocks, dark on light)."""
    out = io.StringIO()
    _make(payload).terminal(out=out, compact=True, border=2)
    return out.getvalue()
