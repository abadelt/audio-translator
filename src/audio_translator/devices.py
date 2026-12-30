"""Optional local audio devices through ``sounddevice`` (PortAudio). Not needed for tests."""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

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


# --- PROJ-5: list of input devices, simulated devices --------------------------------------

SIMULATED_DEVICES_ENV = "AT_SIMULATED_DEVICES"
"""Path of a YAML file with simulated recording devices; replaces the real ones (tests)."""


class SimulatedDevice(BaseModel):
    """A recording device that does not exist: plays a file (looped), silence or a tone.

    Deleting it from the file counts as unplugging it (AK-29, EC-5).
    """

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    file: Path | None = None
    signal: Literal["file", "silence", "tone"] = "file"
    level_dbfs: float = Field(default=-12.0, le=0)
    """Level of the tone (``signal: tone``); 0 overdrives the input."""

    @model_validator(mode="after")
    def _file_for_file(self) -> SimulatedDevice:
        if self.signal == "file" and self.file is None:
            raise ValueError("file: required for signal 'file'")
        return self


class _SimulatedFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    devices: list[SimulatedDevice] = Field(default_factory=list)


def simulated_devices_path() -> Path | None:
    value = os.environ.get(SIMULATED_DEVICES_ENV, "").strip()
    return Path(value).expanduser() if value else None


def load_simulated_devices(path: Path) -> list[SimulatedDevice]:
    """Read the file anew on every call: editing it plugs devices in and out."""
    from audio_translator.config import load_yaml, validation_issues

    data = load_yaml(path, SIMULATED_DEVICES_ENV)
    try:
        parsed = _SimulatedFile.model_validate(data or {})
    except ValidationError as exc:
        raise ConfigError.many(
            [(f"{SIMULATED_DEVICES_ENV}.{f}", r) for f, r in validation_issues(exc)]
        ) from None
    base = path.resolve().parent
    for device in parsed.devices:
        if device.file is not None and not device.file.is_absolute():
            device.file = base / device.file
    return parsed.devices


@dataclass
class InputDevices:
    """Connected recording devices (names) or why none can be listed (EC-6)."""

    names: list[str] = field(default_factory=list)
    problem: str | None = None
    simulated: bool = False


def list_input_devices() -> InputDevices:
    sim = simulated_devices_path()
    if sim is not None:
        try:
            return InputDevices([d.name for d in load_simulated_devices(sim)], simulated=True)
        except ConfigError as exc:
            return InputDevices(problem=str(exc), simulated=True)
    sd = load_sounddevice()
    if sd is None:
        return InputDevices(problem=f"Audio support is not installed: {INSTALL_HINT}.")
    try:
        devices = list(sd.query_devices())
    except Exception as exc:
        return InputDevices(
            problem=f"Cannot list audio devices ({exc}). Check that the operating system "
            "allows this program to use the microphone."
        )
    names = [str(d.get("name")) for d in devices if d.get("max_input_channels", 0) > 0]
    return InputDevices(names)


def find_simulated(spec: str | int, field_name: str) -> SimulatedDevice:
    """The simulated device named ``spec`` (exact, else the only one containing it)."""
    path = simulated_devices_path()
    assert path is not None
    devices = load_simulated_devices(path)
    text = str(spec)
    for device in devices:
        if device.name == text:
            return device
    matches = [d for d in devices if text.casefold() in d.name.casefold()]
    if len(matches) == 1:
        return matches[0]
    names = ", ".join(d.name for d in devices) or "none"
    raise ConfigError(field_name, f"unknown audio input device '{spec}' (available: {names})")


def device_connected(spec: str | int) -> bool:
    """Whether the device named in a config is connected now (AK-20)."""
    try:
        if simulated_devices_path() is not None:
            find_simulated(spec, "input.device")
        else:
            resolve_device(spec, "input", "input.device")
    except ConfigError:
        return False
    return True
