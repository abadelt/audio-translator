"""Helpers for building sample inputs and running Sessions in tests."""

from __future__ import annotations

import asyncio
import csv
import json
import wave
from array import array
from pathlib import Path
from typing import Any

import yaml

from audio_translator.audio import SAMPLE_RATE, AudioClip, write_wav
from audio_translator.clock import VirtualTimeEventLoop
from audio_translator.config import LoadedConfig, load_config
from audio_translator.engines.base import RecognizedWord
from audio_translator.engines.script import dump_script
from audio_translator.samples import render_words, timed_words
from audio_translator.session import Session, SessionOutcome, prepare_session

REPO = Path(__file__).resolve().parents[1]
WORDLIST = REPO / "samples" / "wordlist-de-en.yaml"

Words = list[tuple[float, float, str]]


def make_input(
    folder: Path, words: Words | str, duration_s: float | None = None, name: str = "input"
) -> tuple[Path, Path, float]:
    """Write a WAV file and its script. ``words`` is a list of (start, end, text) or a text."""
    folder.mkdir(parents=True, exist_ok=True)
    if isinstance(words, str):
        rw = timed_words(words)
    else:
        rw = [RecognizedWord(t, s, e) for s, e, t in words]
    if duration_s is None:
        duration_s = (rw[-1].end_s if rw else 0.0) + 1.0
    wav = folder / f"{name}.wav"
    script = folder / f"{name}.script.yaml"
    write_wav(wav, render_words(rw, duration_s))
    script.write_text(dump_script(rw, "de"), encoding="utf-8")
    return wav, script, duration_s


def base_config(
    wav: Path, script: Path, records: Path, *, source: str = "de", target: str = "en"
) -> dict[str, Any]:
    return {
        "session": {"source_language": source, "target_language": target, "seed": 7},
        "input": {"type": "file", "path": str(wav)},
        "timeouts": {"stage_timeout_s": 4.0},
        "engines": {
            "recognition": {"engine": "fake", "script": str(script)},
            "translation": {"engine": "fake", "wordlist": str(WORDLIST)},
            "synthesis": {"engine": "fake", "chars_per_second": 14},
        },
        "records": {"dir": str(records)},
    }


def write_config(folder: Path, config: dict[str, Any], name: str = "session.yaml") -> Path:
    path = folder / name
    path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    return path


def prepare(config: dict[str, Any] | Path, tmp: Path, simulated: bool = True) -> Session:
    path = config if isinstance(config, Path) else write_config(tmp, config)
    loaded: LoadedConfig = load_config(path)
    return prepare_session(loaded, simulated_clock=simulated)


async def _run(session: Session, stop_at: float | None) -> SessionOutcome:
    stop = asyncio.Event()
    if stop_at is not None:
        asyncio.get_running_loop().call_later(stop_at, stop.set)
    return await session.run(stop)


def run_session(
    session: Session, *, simulated: bool = True, stop_at: float | None = None
) -> SessionOutcome:
    factory = VirtualTimeEventLoop if simulated else asyncio.new_event_loop
    with asyncio.Runner(loop_factory=factory) as runner:
        return runner.run(_run(session, stop_at))


def run_config(
    config: dict[str, Any] | Path,
    tmp: Path,
    *,
    simulated: bool = True,
    stop_at: float | None = None,
) -> SessionOutcome:
    return run_session(prepare(config, tmp, simulated), simulated=simulated, stop_at=stop_at)


def lag_rows(records_dir: Path) -> list[dict[str, str]]:
    with (records_dir / "lag.csv").open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def text_lines(path: Path) -> list[str]:
    """Segment lines (no header, no Passthrough markers)."""
    return [
        line
        for line in path.read_text("utf-8").splitlines()
        if not line.startswith(("#", "[Passthrough"))
    ]


def marker_lines(path: Path) -> list[str]:
    return [line for line in path.read_text("utf-8").splitlines() if line.startswith("[")]


def segment_texts(path: Path) -> list[str]:
    """Text of each line of transcript.txt / translation.txt without number and time span."""
    return [line.split("] ", 1)[1] if "] " in line else "" for line in text_lines(path)]


def log_entries(records_dir: Path) -> list[dict[str, Any]]:
    lines = (records_dir / "session.log").read_text("utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def read_output(path: Path) -> AudioClip:
    with wave.open(str(path), "rb") as reader:
        assert reader.getframerate() == SAMPLE_RATE
        assert reader.getnchannels() == 1
        data = reader.readframes(reader.getnframes())
    samples = array("h")
    samples.frombytes(data)
    return AudioClip(samples)
