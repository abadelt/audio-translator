"""Optional local audio devices through ``sounddevice`` (PortAudio). Not needed for tests."""

from __future__ import annotations

import importlib
from typing import Any

from audio_translator.errors import ConfigError

INSTALL_HINT = "install the audio extra: uv sync --extra audio (needs PortAudio)"


def load_sounddevice() -> Any | None:
    try:
        return importlib.import_module("sounddevice")
    except (ImportError, OSError):
        return None


def resolve_device(spec: str | int, kind: str, field: str) -> int:
    """Find an input or output device by index or (part of its) name."""
    sd = load_sounddevice()
    if sd is None:
        raise ConfigError(
            field, f"unknown audio device '{spec}': no audio backend ({INSTALL_HINT})"
        )
    channels_key = "max_input_channels" if kind == "input" else "max_output_channels"
    try:
        devices = list(sd.query_devices())
    except Exception as exc:
        raise ConfigError(field, f"cannot list audio devices: {exc}") from None
    usable = [(i, d) for i, d in enumerate(devices) if d.get(channels_key, 0) > 0]
    if spec == "default":
        default = sd.default.device[0 if kind == "input" else 1]
        if isinstance(default, int) and default >= 0:
            return default
    if isinstance(spec, int) or (isinstance(spec, str) and spec.isdigit()):
        index = int(spec)
        if any(i == index for i, _ in usable):
            return index
    else:
        matches = [i for i, d in usable if spec.casefold() in str(d.get("name", "")).casefold()]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ConfigError(field, f"audio device '{spec}' is ambiguous ({len(matches)} matches)")
    names = ", ".join(f"{i}: {d.get('name')}" for i, d in usable) or "none"
    raise ConfigError(field, f"unknown audio {kind} device '{spec}' (available: {names})")
