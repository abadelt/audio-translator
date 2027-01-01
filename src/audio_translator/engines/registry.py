"""Engine registry: config names (or ``module:factory`` import paths) to engine factories."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from audio_translator.config import EngineChoice, validation_issues
from audio_translator.engines import cascade, fakes, silero
from audio_translator.engines.base import (
    EngineContext,
    LanguageChannelEngine,
    RecognitionEngine,
    SynthesisEngine,
    TranslationEngine,
    VadEngine,
)
from audio_translator.engines.mistral import (
    make_mistral_recognition,
    make_mistral_synthesis,
    make_mistral_translation,
)
from audio_translator.errors import ConfigError

EngineFactory = Callable[[dict[str, Any], EngineContext], object]

CONTRACTS: dict[str, type] = {
    "vad": VadEngine,
    "recognition": RecognitionEngine,
    "translation": TranslationEngine,
    "synthesis": SynthesisEngine,
    "channel": LanguageChannelEngine,
}

REGISTRY: dict[str, dict[str, EngineFactory]] = {
    "vad": {
        "fake": fakes.make_script_vad,
        "energy": fakes.make_energy_vad,
        "silero": silero.make_silero_vad,
    },
    "recognition": {"fake": fakes.make_script_recognition, "mistral": make_mistral_recognition},
    "translation": {"fake": fakes.make_wordlist_translation, "mistral": make_mistral_translation},
    "synthesis": {"fake": fakes.make_tone_synthesis, "mistral": make_mistral_synthesis},
    "channel": {"cascade": cascade.make_cascade, "fake": fakes.make_fake_channel},
}

CLOUD_ENGINES: dict[str, set[str]] = {
    "recognition": {"mistral"},
    "translation": {"mistral"},
    "synthesis": {"mistral"},
}
"""Engines that send audio or text to a cloud service (PROJ-6: notice, start check, costs)."""


def is_cloud(stage: str, name: str) -> bool:
    return name in CLOUD_ENGINES.get(stage, set())


SIMULATED_CLOCK_ENGINES: dict[str, set[str]] = {
    "vad": {"fake", "energy", "silero"},
    "recognition": {"fake"},
    "translation": {"fake"},
    "synthesis": {"fake"},
    "channel": {"cascade"},
}
"""Engines that run correctly with the simulated clock (no real I/O, no threads)."""


def supports_simulated_clock(stage: str, name: str) -> bool:
    """True if this engine may run in the accelerated mode; all others need real time."""
    return name in SIMULATED_CLOCK_ENGINES.get(stage, set())


def register_engine(stage: str, name: str, factory: EngineFactory) -> None:
    """Make an engine available under ``name`` for ``stage``."""
    REGISTRY[stage][name] = factory


def mark_simulated_clock_safe(stage: str, name: str) -> None:
    """Declare that an engine may run in the accelerated mode (e.g. a test engine)."""
    SIMULATED_CLOCK_ENGINES.setdefault(stage, set()).add(name)


def _import_factory(path: str) -> EngineFactory:
    module_name, _, attr = path.partition(":")
    module = importlib.import_module(module_name)
    factory = getattr(module, attr)
    if not callable(factory):
        raise TypeError(f"{path} is not callable")
    return factory  # type: ignore[no-any-return]


def build_engine(stage: str, choice: EngineChoice, ctx: EngineContext) -> object:
    field = f"engines.{stage}"
    name = choice.engine
    if ":" in name:
        try:
            factory = _import_factory(name)
        except (ImportError, AttributeError, TypeError, ValueError) as exc:
            raise ConfigError(f"{field}.engine", f"cannot load engine '{name}': {exc}") from None
    elif name in REGISTRY[stage]:
        factory = REGISTRY[stage][name]
    else:
        known = ", ".join(sorted(REGISTRY[stage]))
        raise ConfigError(
            f"{field}.engine",
            f"unknown engine '{name}' (known: {known}, or 'module:factory')",
        )
    try:
        engine = factory(choice.options, ctx)
    except ValidationError as exc:
        raise ConfigError.many(validation_issues(exc)).prefixed(field) from None
    except ConfigError as exc:
        raise exc.prefixed(field) from None
    if not isinstance(engine, CONTRACTS[stage]):
        raise ConfigError(
            f"{field}.engine", f"engine '{name}' does not fulfil the {stage} contract"
        )
    return engine
