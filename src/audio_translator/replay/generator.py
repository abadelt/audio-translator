"""Generator for the long test talk: 90 minutes, fixed sections, reproducible with a seed.

The talk is built from the sentence corpus (:mod:`audio_translator.replay.corpus`) in a fixed
order of sections (AK-34): normal pace, a dense fast part with almost no pauses, long pauses
(Speaker change), long sentences without punctuation and minutes of silence. Same settings
and seed give identical files (AK-33). Nothing of this is checked in (AK-37): the harness
generates the talk on demand and caches it.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import shutil
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from audio_translator.audio import SAMPLE_RATE, AudioClip, write_wav
from audio_translator.config import load_yaml, validation_issues
from audio_translator.engines.base import RecognizedWord
from audio_translator.engines.script import dump_script
from audio_translator.errors import ConfigError
from audio_translator.replay.corpus import PAIRS

GENERATOR_VERSION = 1
SectionKind = Literal["normal", "dense", "long_pauses", "long_sentences", "silence"]
SECTION_LABELS: dict[str, str] = {
    "normal": "normal",
    "dense": "dicht",
    "long_pauses": "lange Pausen",
    "long_sentences": "lange Sätze",
    "silence": "Stille",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SectionSpec(_Model):
    kind: SectionKind
    minutes: float = Field(gt=0)


class GeneratorSettings(_Model):
    seed: int
    sections: list[SectionSpec] = Field(min_length=1)

    @property
    def minutes(self) -> float:
        return sum(s.minutes for s in self.sections)

    def key(self) -> str:
        data = {"version": GENERATOR_VERSION, **self.model_dump(mode="json")}
        raw = json.dumps(data, sort_keys=True).encode()
        return hashlib.sha256(raw).hexdigest()[:16]


def load_settings(path: Path, field: str = "generated") -> GeneratorSettings:
    data = load_yaml(path, field)
    if not isinstance(data, dict):
        raise ConfigError(field, f"{path}: expected a mapping with 'seed' and 'sections'")
    try:
        return GeneratorSettings.model_validate(data)
    except ValidationError as exc:
        raise ConfigError.many(
            [(f"{field} ({path.name}): {f}", r) for f, r in validation_issues(exc)]
        ) from None


@dataclass(frozen=True)
class _Pace:
    s_per_char: float
    word_base_s: float
    gap_s: float
    clause_gap_s: float
    sentence_gap_s: float


# English is spoken a little slower: its German translation has more characters (as PROJ-1).
_PACE: dict[tuple[str, str], _Pace] = {
    ("normal", "de"): _Pace(0.07, 0.1, 0.1, 0.3, 0.7),
    ("normal", "en"): _Pace(0.085, 0.1, 0.1, 0.3, 0.7),
    ("dense", "de"): _Pace(0.045, 0.08, 0.04, 0.06, 0.12),
    ("dense", "en"): _Pace(0.055, 0.08, 0.04, 0.06, 0.12),
}
_LONG_SENTENCE_PARTS = (3, 4)
_SPEAKER_BLOCK_S = 40.0
_SPEAKER_CHANGE_S = (20.0, 40.0)


@dataclass
class Sentence:
    """One line of the talk: what the Speaker says and its natural translation."""

    spoken: str
    translation: str


def _strip_end(text: str) -> str:
    return text.rstrip(".?!,;:")


def _lower_first(text: str) -> str:
    if text.startswith("I "):
        return text
    return text[:1].lower() + text[1:]


class _Talk:
    def __init__(self, settings: GeneratorSettings, source: str, target: str) -> None:
        self.rng = random.Random(settings.seed)
        self.source = source
        self.target = target
        self.words: list[RecognizedWord] = []
        self.lines: list[Sentence] = []
        self.sections: list[tuple[str, float, float]] = []
        self._last = -1

    def _pick(self) -> Sentence:
        i = self.rng.randrange(len(PAIRS))
        if i == self._last:
            i = (i + 1) % len(PAIRS)
        self._last = i
        de, en = PAIRS[i]
        return Sentence(de, en) if self.source == "de" else Sentence(en, de)

    def _long(self) -> Sentence:
        parts = [self._pick() for _ in range(self.rng.choice(_LONG_SENTENCE_PARTS))]
        joiner = " und " if self.source == "de" else " and "
        spoken = joiner.join(
            (_strip_end(p.spoken) if k == 0 else _lower_first(_strip_end(p.spoken))).replace(
                ",", ""
            )
            for k, p in enumerate(parts)
        )
        tjoin = ", und " if self.target == "de" else ", and "
        translation = tjoin.join(
            _strip_end(p.translation) if k == 0 else _lower_first(_strip_end(p.translation))
            for k, p in enumerate(parts)
        )
        return Sentence(spoken + ".", translation + ".")

    def _place(self, sentence: Sentence, t: float, pace: _Pace, end_s: float) -> float | None:
        """Time the words of one sentence from ``t``; None if it does not fit before end."""
        placed: list[RecognizedWord] = []
        tokens = sentence.spoken.split()
        for k, token in enumerate(tokens):
            letters = sum(ch.isalnum() for ch in token)
            duration = pace.word_base_s + pace.s_per_char * letters
            placed.append(RecognizedWord(token, round(t, 3), round(t + duration, 3)))
            t += duration
            if k == len(tokens) - 1:
                t += pace.sentence_gap_s
            elif token.endswith((",", ";", ":")):
                t += pace.clause_gap_s
            else:
                t += pace.gap_s
        if placed[-1].end_s > end_s - 0.5:
            return None
        self.words.extend(placed)
        self.lines.append(sentence)
        return t

    def section(self, number: int, spec: SectionSpec, start_s: float) -> float:
        end_s = start_s + spec.minutes * 60.0
        t = start_s + 0.5
        kind = spec.kind
        if kind == "silence":
            pass
        elif kind in ("normal", "dense"):
            pace = _PACE[(kind, self.source)]
            while (nxt := self._place(self._pick(), t, pace, end_s)) is not None:
                t = nxt
        elif kind == "long_sentences":
            pace = _PACE[("normal", self.source)]
            while (nxt := self._place(self._long(), t, pace, end_s)) is not None:
                t = nxt
        else:  # long_pauses: blocks of speech, then a long pause (Speaker change)
            pace = _PACE[("normal", self.source)]
            block_start = t
            while (nxt := self._place(self._pick(), t, pace, end_s)) is not None:
                t = nxt
                if t - block_start >= _SPEAKER_BLOCK_S:
                    t += self.rng.uniform(*_SPEAKER_CHANGE_S)
                    block_start = t
        self.sections.append((f"{number}. {SECTION_LABELS[kind]}", start_s, end_s))
        return end_s


# --- audio ------------------------------------------------------------------------------


def _wave(base_hz: float) -> array[int]:
    n = SAMPLE_RATE  # one second, repeated
    return array(
        "h",
        (
            int(
                0.3
                * 32767
                * (
                    0.6 * math.sin(2 * math.pi * base_hz * i / n)
                    + 0.3 * math.sin(2 * math.pi * 2 * base_hz * i / n)
                    + 0.1 * math.sin(2 * math.pi * 3 * base_hz * i / n)
                )
            )
            for i in range(n)
        ),
    )


def render_talk(words: list[RecognizedWord], total_s: float) -> AudioClip:
    """Buzzing tone per word, silence in between; fast enough for 90 minutes."""
    total = round(total_s * SAMPLE_RATE)
    samples = array("h", bytes(2 * total))
    waves: dict[int, array[int]] = {}
    fade = round(0.008 * SAMPLE_RATE)
    for k, word in enumerate(words):
        base = 120 + 15 * (k % 5)
        wave = waves.get(base)
        if wave is None:
            wave = waves[base] = _wave(base)
        a = round(word.start_s * SAMPLE_RATE)
        b = min(round(word.end_s * SAMPLE_RATE), total)
        n = b - a
        if n <= 0:
            continue
        piece = (wave * (n // len(wave) + 1))[:n]
        f = min(fade, n // 2)
        for i in range(f):
            piece[i] = piece[i] * i // f
            piece[n - 1 - i] = piece[n - 1 - i] * i // f
        samples[a:b] = piece
    return AudioClip(samples)


# --- files ------------------------------------------------------------------------------


@dataclass(frozen=True)
class GeneratedTalk:
    folder: Path
    duration_s: float
    sections: list[tuple[str, float, float]]

    @property
    def audio(self) -> Path:
        return self.folder / "audio.wav"

    @property
    def script(self) -> Path:
        return self.folder / "script.yaml"

    @property
    def transcript(self) -> Path:
        return self.folder / "reference-transcript.txt"

    def translation(self, language: str) -> Path:
        return self.folder / f"reference-{language}.txt"


def generate(settings: GeneratorSettings, source: str, target: str, folder: Path) -> GeneratedTalk:
    """Write audio, script, references and the section list into ``folder``."""
    talk = _Talk(settings, source, target)
    t = 0.0
    for number, spec in enumerate(settings.sections, start=1):
        t = talk.section(number, spec, t)
    total_s = round(t, 3)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "script.yaml").write_text(dump_script(talk.words, source), encoding="utf-8")
    (folder / "reference-transcript.txt").write_text(
        "".join(s.spoken + "\n" for s in talk.lines), encoding="utf-8"
    )
    (folder / f"reference-{target}.txt").write_text(
        "".join(s.translation + "\n" for s in talk.lines), encoding="utf-8"
    )
    sections = [{"name": n, "start_s": a, "end_s": b} for n, a, b in talk.sections]
    (folder / "sections.yaml").write_text(
        yaml.safe_dump(sections, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    write_wav(folder / "audio.wav", render_talk(talk.words, total_s))
    info = {
        "generator_version": GENERATOR_VERSION,
        "settings_key": settings.key(),
        "source_language": source,
        "target_language": target,
        "duration_s": total_s,
        "settings": settings.model_dump(mode="json"),
    }
    (folder / "generated.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    return GeneratedTalk(folder, total_s, talk.sections)


def _read_existing(folder: Path, key: str) -> GeneratedTalk | None:
    try:
        info = json.loads((folder / "generated.json").read_text("utf-8"))
        raw = yaml.safe_load((folder / "sections.yaml").read_text("utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        return None
    if info.get("settings_key") != key or not isinstance(raw, list):
        return None
    sections = [(str(s["name"]), float(s["start_s"]), float(s["end_s"])) for s in raw]
    return GeneratedTalk(folder, float(info["duration_s"]), sections)


def ensure_generated(
    settings: GeneratorSettings, source: str, target: str, cache_dir: Path
) -> GeneratedTalk:
    """Return the cached talk for these settings, generating it first if needed."""
    key = settings.key()
    folder = cache_dir / f"{key}-{source}-{target}"
    existing = _read_existing(folder, key)
    if existing is not None:
        return existing
    tmp = cache_dir / f".{folder.name}.tmp-{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    generate(settings, source, target, tmp)
    shutil.rmtree(folder, ignore_errors=True)
    os.replace(tmp, folder)
    result = _read_existing(folder, key)
    assert result is not None
    return result


def read_sections(folder: Path) -> list[tuple[str, float, float]]:
    try:
        raw = yaml.safe_load((folder / "sections.yaml").read_text("utf-8"))
    except (OSError, yaml.YAMLError):
        return []
    if not isinstance(raw, list):
        return []
    return [(str(s["name"]), float(s["start_s"]), float(s["end_s"])) for s in raw]
