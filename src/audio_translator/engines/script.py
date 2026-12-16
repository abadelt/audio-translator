"""Script of the fake recognition: words with start, end and text (incl. punctuation)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from audio_translator.config import load_yaml
from audio_translator.engines.base import RecognizedWord
from audio_translator.errors import ConfigError


def load_script(path: Path, field: str = "script") -> list[RecognizedWord]:
    """Load and check a script. Times must be ascending and must not overlap (EC-4)."""
    data = load_yaml(path, field)
    words_data: Any = data.get("words") if isinstance(data, dict) else None
    if not isinstance(words_data, list):
        raise ConfigError(field, f"{path}: expected a mapping with a list 'words'")
    words: list[RecognizedWord] = []
    for i, item in enumerate(words_data, start=1):
        where = f"{path}: word {i}"
        if not (isinstance(item, list | tuple) and len(item) == 3):
            raise ConfigError(field, f"{where}: expected [start, end, text]")
        start, end, text = item
        if isinstance(start, bool) or not isinstance(start, int | float):
            raise ConfigError(field, f"{where}: start must be a number")
        if isinstance(end, bool) or not isinstance(end, int | float):
            raise ConfigError(field, f"{where}: end must be a number")
        if not isinstance(text, str) or not text.strip() or len(text.split()) != 1:
            raise ConfigError(field, f"{where}: text must be one word")
        if start < 0:
            raise ConfigError(field, f"{where} ('{text}'): start must not be negative")
        if end <= start:
            raise ConfigError(field, f"{where} ('{text}'): end must be after start")
        if words and start < words[-1].end_s:
            raise ConfigError(
                field,
                f"{where} ('{text}'): times overlap or are not ascending "
                f"(starts at {start} before the previous word ends at {words[-1].end_s})",
            )
        words.append(RecognizedWord(text=text.strip(), start_s=float(start), end_s=float(end)))
    return words


def dump_script(words: list[RecognizedWord], language: str) -> str:
    lines = [f"language: {language}", "words:" if words else "words: []"]
    for w in words:
        text = w.text.replace('"', '\\"')
        lines.append(f'  - [{w.start_s:.3f}, {w.end_s:.3f}, "{text}"]')
    return "\n".join(lines) + "\n"
