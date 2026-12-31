"""Session config (YAML), validated with Pydantic."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from audio_translator.errors import ConfigError

Language = Literal["de", "en"]
STAGES = ("vad", "recognition", "translation", "synthesis", "channel")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionSection(_Model):
    source_language: Language
    target_language: Language
    seed: int = 0
    clock: Literal["realtime", "simulated"] = "realtime"

    @field_validator("target_language")
    @classmethod
    def _languages_differ(cls, value: str, info: ValidationInfo) -> str:
        if info.data.get("source_language") == value:
            raise ValueError(f"must differ from source_language (both are '{value}')")
        return value


class FileInput(_Model):
    type: Literal["file"]
    path: Path


class DeviceInput(_Model):
    type: Literal["device"]
    device: str | int


class SimulatedDeviceInput(_Model):
    """Plays a file like a live audio device; can 'disappear' after some seconds (tests)."""

    type: Literal["simulated_device"]
    path: Path
    disconnect_after_s: float | None = Field(default=None, gt=0)


InputSection = Annotated[
    FileInput | DeviceInput | SimulatedDeviceInput, Field(discriminator="type")
]


class SegmentationSection(_Model):
    pause_ms: float = Field(default=400, gt=0)
    max_segment_s: float = Field(default=5.0, gt=0)
    min_segment_s: float = Field(default=0.5, ge=0)


class TimeoutsSection(_Model):
    stage_timeout_s: float = Field(gt=0)
    channel_timeout_s: float = Field(default=6.0, gt=0)
    """Time from the cut of a Segment until its translated speech must be ready."""


class PassthroughTrigger(_Model):
    """Simulated trigger from outside the Language Channel (e.g. a budget cap, PROJ-6)."""

    at_s: float = Field(ge=0)
    reason: str = Field(min_length=1)


class PassthroughSection(_Model):
    attenuation_db: float = Field(default=-12.0, le=0)
    """Level of the original audio during Passthrough (dB, never louder)."""
    recover_after: int = Field(default=2, ge=1)
    """Successful Segments in a row that end a Passthrough period."""
    simulated_triggers: list[PassthroughTrigger] = Field(default_factory=list)


class EngineChoice(BaseModel):
    """``engine`` selects the engine; all other keys are that engine's own options."""

    model_config = ConfigDict(extra="allow")
    engine: str

    @property
    def options(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


def _default_vad() -> EngineChoice:
    return EngineChoice(engine="fake")


def _default_channel() -> EngineChoice:
    return EngineChoice(engine="cascade")


class EnginesSection(_Model):
    vad: EngineChoice = Field(default_factory=_default_vad)
    recognition: EngineChoice
    translation: EngineChoice
    synthesis: EngineChoice
    channel: EngineChoice = Field(default_factory=_default_channel)


class OutputSection(_Model):
    speaker: str | int | None = None
    """Optional live output: an audio device name/index, ``default`` or ``simulated``."""


class RecordsSection(_Model):
    dir: Path | None = None


class WifiSection(_Model):
    """Guest Wi-Fi shown as the first step on the QR page (PROJ-4, AK-11)."""

    ssid: str = Field(min_length=1, max_length=32)
    password: str | None = None
    security: Literal["WPA", "WEP", "nopass"] = "WPA"

    @model_validator(mode="after")
    def _password_matches_security(self) -> WifiSection:
        if self.security == "nopass":
            if self.password:
                raise ValueError("password: must be empty for security 'nopass'")
            self.password = None
        elif not self.password:
            raise ValueError(f"password: required for security '{self.security}'")
        return self


def _default_port() -> int:
    value = os.environ.get("PORT", "")
    return int(value) if value.isdigit() else 8000


class ListenersSection(_Model):
    """Delivery to Listeners over LiveKit (PROJ-4). Off unless ``enabled: true`` (AK-2)."""

    enabled: bool = False
    address: str | None = Field(default=None, min_length=1)
    """Host name or IP for the Listener page, QR code and LiveKit; default: detected (AK-7)."""
    port: int = Field(default_factory=_default_port, ge=1, le=65535)
    """Port of the Listener page (default: $PORT, else 8000)."""
    wifi: WifiSection | None = None


class BudgetSection(_Model):
    """Budget cap of a Session with cloud engines (PROJ-6, AK-27)."""

    cap_eur: float = Field(default=10.0, gt=0)
    """Estimated costs at which the Language Channel goes into Passthrough; also the amount
    of every "Continue for another €…"."""


class SessionConfig(_Model):
    session: SessionSection
    input: InputSection
    segmentation: SegmentationSection = Field(default_factory=SegmentationSection)
    timeouts: TimeoutsSection
    engines: EnginesSection
    passthrough: PassthroughSection = Field(default_factory=PassthroughSection)
    output: OutputSection = Field(default_factory=OutputSection)
    records: RecordsSection = Field(default_factory=RecordsSection)
    listeners: ListenersSection = Field(default_factory=ListenersSection)
    budget: BudgetSection = Field(default_factory=BudgetSection)


class LoadedConfig:
    """A validated config plus where it came from (relative paths are resolved against it)."""

    def __init__(self, config: SessionConfig, path: Path | None) -> None:
        self.config = config
        self.path = path
        self.base_dir = path.parent if path is not None else Path.cwd()

    def resolve(self, value: Path) -> Path:
        value = value.expanduser()
        return value if value.is_absolute() else (self.base_dir / value)

    def records_dir(self, override: Path | None = None) -> Path:
        if override is not None:
            return override
        if self.config.records.dir is not None:
            return self.resolve(self.config.records.dir).resolve()
        env = os.environ.get("AT_DATA_DIR")
        base = Path(env) if env else Path("data")
        return (base / "sessions").resolve()


_INPUT_TAGS = {"file", "device", "simulated_device"}


def _loc(loc: tuple[int | str, ...]) -> str:
    items = list(loc)
    if len(items) > 1 and items[0] == "input" and items[1] in _INPUT_TAGS:
        del items[1]  # discriminated-union tag, not a field
    parts: list[str] = []
    for item in items:
        if isinstance(item, int):
            parts.append(f"[{item}]")
        else:
            parts.append(("." if parts else "") + item)
    return "".join(parts)


def validation_issues(exc: ValidationError) -> list[tuple[str, str]]:
    issues = []
    for err in exc.errors():
        msg = err["msg"]
        if err["type"] == "missing":
            msg = "field is required but missing"
        elif msg.startswith("Value error, "):
            msg = msg.removeprefix("Value error, ")
        issues.append((_loc(err["loc"]), msg))
    return issues


def parse_config(data: Any, path: Path | None = None) -> LoadedConfig:
    if not isinstance(data, dict):
        raise ConfigError("(root)", "the config must be a YAML mapping")
    try:
        config = SessionConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError.many(validation_issues(exc)) from None
    return LoadedConfig(config, path)


_YAML_LOADER: type[yaml.SafeLoader] = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
"""libyaml when available: long scripts (90 minutes, 15k words) load much faster."""


def load_yaml(path: Path, field: str) -> Any:
    if not path.is_file():
        raise ConfigError(field, f"file not found: {path}")
    try:
        with path.open(encoding="utf-8") as fh:
            return yaml.load(fh, Loader=_YAML_LOADER)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ConfigError(field, f"cannot read {path}: {exc}") from None


def load_config(path: Path) -> LoadedConfig:
    data = load_yaml(path, "config")
    return parse_config(data, path.resolve())
