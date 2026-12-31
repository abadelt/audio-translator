"""Prepared Session configs in the config folder (PROJ-5, AK-15 to AK-18, EC-8).

The folder is read anew on every call, so new and changed files count without a restart
(AK-17). Files without a ``session`` section (e.g. the LiveKit config) are not listed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from audio_translator.config import (
    DeviceInput,
    FileInput,
    LoadedConfig,
    SimulatedDeviceInput,
    load_yaml,
    parse_config,
)
from audio_translator.control.settings import AppSettings
from audio_translator.engines.registry import is_cloud
from audio_translator.errors import ConfigError

SUFFIXES = (".yaml", ".yml")


@dataclass
class ConfigEntry:
    id: str
    """File name inside the config folder; the only way to pick a config."""
    path: Path
    name: str
    source_language: str | None = None
    target_language: str | None = None
    input_kind: str | None = None
    """``file``, ``device`` or ``simulated_device``."""
    input_label: str | None = None
    device: str | None = None
    """The device named in the config (``input.type: device``)."""
    delivery: bool = False
    cloud: bool = False
    """Audio and text go to a cloud service (PROJ-6, AK-13)."""
    budget_eur: float | None = None
    issues: list[tuple[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    loaded: LoadedConfig | None = None

    @property
    def valid(self) -> bool:
        return not self.issues and self.loaded is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "source_language": self.source_language,
            "target_language": self.target_language,
            "input": {"kind": self.input_kind, "label": self.input_label, "device": self.device},
            "delivery": self.delivery,
            "cloud": self.cloud,
            "budget_eur": self.budget_eur,
            "valid": self.valid,
            "issues": [{"field": f, "reason": r} for f, r in self.issues],
            "notes": list(self.notes),
        }


def _input(entry: ConfigEntry, loaded: LoadedConfig) -> None:
    spec = loaded.config.input
    entry.input_kind = spec.type
    if isinstance(spec, DeviceInput):
        entry.device = str(spec.device)
        entry.input_label = str(spec.device)
    elif isinstance(spec, FileInput | SimulatedDeviceInput):
        path = loaded.resolve(spec.path)
        entry.input_label = path.name
        if not path.is_file():
            entry.issues.append(("input.path", f"file not found: {path}"))


def _deviations(entry: ConfigEntry, loaded: LoadedConfig, settings: AppSettings) -> None:
    """EC-8: address, port or Wi-Fi in the config do not apply in the web app."""
    listeners = loaded.config.listeners
    given = listeners.model_fields_set
    if "address" in given and listeners.address != settings.address:
        entry.notes.append(
            f"listeners.address ({listeners.address}) is ignored: the app uses "
            f"{settings.address or 'the detected address'} (AT_ADDRESS)."
        )
    if "port" in given and listeners.port != settings.port:
        entry.notes.append(
            f"listeners.port ({listeners.port}) is ignored: the app uses port {settings.port}."
        )
    if "wifi" in given and listeners.wifi != settings.wifi:
        entry.notes.append("listeners.wifi is ignored: the app uses the Wi-Fi of its settings.")


def read_entry(path: Path, settings: AppSettings, folder: Path) -> ConfigEntry | None:
    """One file of the folder; None if it is no Session config (no ``session`` section)."""
    entry = ConfigEntry(id=path.relative_to(folder).as_posix(), path=path, name=path.stem)
    try:
        data = load_yaml(path, "config")
    except ConfigError as exc:
        entry.issues = list(exc.issues)
        return entry
    if not isinstance(data, dict) or "session" not in data:
        return None
    session = data.get("session")
    if isinstance(session, dict):
        entry.source_language = _text(session.get("source_language"))
        entry.target_language = _text(session.get("target_language"))
    try:
        loaded = parse_config(data, path.resolve())
    except ConfigError as exc:
        entry.issues = list(exc.issues)
        return entry
    entry.loaded = loaded
    _input(entry, loaded)
    entry.delivery = loaded.config.listeners.enabled
    engines = loaded.config.engines
    entry.cloud = any(
        is_cloud(stage, getattr(engines, stage).engine)
        for stage in ("recognition", "translation", "synthesis")
    )
    entry.budget_eur = loaded.config.budget.cap_eur if entry.cloud else None
    _deviations(entry, loaded, settings)
    return entry


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


@dataclass
class ConfigList:
    folder: Path
    entries: list[ConfigEntry]
    problem: str | None = None

    def find(self, config_id: str) -> ConfigEntry | None:
        return next((e for e in self.entries if e.id == config_id), None)


def list_configs(settings: AppSettings) -> ConfigList:
    folder = settings.config_dir.resolve()
    hint = "Copy one of the examples from config/ in the repository (see config/README.md)."
    if not folder.is_dir():
        return ConfigList(folder, [], f"The config folder {folder} does not exist. {hint}")
    try:
        files = sorted(p for p in folder.iterdir() if p.suffix.lower() in SUFFIXES and p.is_file())
    except OSError as exc:
        return ConfigList(folder, [], f"Cannot read the config folder {folder}: {exc}")
    entries = [e for p in files if (e := read_entry(p, settings, folder)) is not None]
    problem = None if entries else f"The config folder {folder} has no Session configs. {hint}"
    return ConfigList(folder, entries, problem)
