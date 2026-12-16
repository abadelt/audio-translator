"""PROJ-1 config validation: AK-3, EC-4, EC-10, EC-12."""

from __future__ import annotations

import os
import wave
from pathlib import Path
from typing import Any

import pytest
from helpers import base_config, make_input, prepare

from audio_translator.audio import read_wav
from audio_translator.errors import ConfigError


@pytest.fixture
def setup(tmp_path: Path) -> tuple[dict[str, Any], Path]:
    wav, script, _ = make_input(tmp_path / "in", "Guten Morgen, liebe Kollegen.")
    records = tmp_path / "records"
    return base_config(wav, script, records), records


def expect_error(cfg: dict[str, Any], tmp: Path, field: str, words: str) -> None:
    with pytest.raises(ConfigError) as info:
        prepare(cfg, tmp)
    fields = [f for f, _ in info.value.issues]
    assert field in fields, info.value.issues
    reason = dict(info.value.issues)[field]
    assert words.lower() in reason.lower(), reason


CASES: list[tuple[str, Any, str, str]] = [
    ("unknown language", ("session", "target_language", "fr"), "session.target_language", "'de'"),
    ("same languages", ("session", "target_language", "de"), "session.target_language", "differ"),
    (
        "unknown engine",
        ("engines", "translation", {"engine": "deepl"}),
        "engines.translation.engine",
        "unknown engine",
    ),
    ("missing input file", ("input", "path", "/nope/missing.wav"), "input.path", "not found"),
    (
        "negative timeout",
        ("timeouts", "stage_timeout_s", -1),
        "timeouts.stage_timeout_s",
        "greater than 0",
    ),
    (
        "unknown device",
        ("input", None, {"type": "device", "device": "Phantom Mixer 9000"}),
        "input.device",
        "unknown audio",
    ),
]


@pytest.mark.parametrize(("name", "change", "field", "words"), CASES, ids=[c[0] for c in CASES])
def test_ak3_invalid_config_does_not_start(
    setup: tuple[dict[str, Any], Path],
    tmp_path: Path,
    name: str,
    change: tuple[str, str | None, Any],
    field: str,
    words: str,
) -> None:
    cfg, records = setup
    section, key, value = change
    if key is None:
        cfg[section] = value
    else:
        cfg[section][key] = value
    expect_error(cfg, tmp_path, field, words)
    assert not records.exists()


def test_ak3_missing_script(setup: tuple[dict[str, Any], Path], tmp_path: Path) -> None:
    cfg, records = setup
    del cfg["engines"]["recognition"]["script"]
    expect_error(cfg, tmp_path, "engines.recognition.script", "required")
    cfg["engines"]["recognition"]["script"] = str(tmp_path / "nope.yaml")
    expect_error(cfg, tmp_path, "engines.recognition.script", "not found")
    assert not records.exists()


def test_ak3_missing_timeout(setup: tuple[dict[str, Any], Path], tmp_path: Path) -> None:
    cfg, records = setup
    cfg["timeouts"] = {}
    expect_error(cfg, tmp_path, "timeouts.stage_timeout_s", "missing")
    del cfg["timeouts"]
    expect_error(cfg, tmp_path, "timeouts", "missing")
    assert not records.exists()


def test_ec4_overlapping_or_unordered_script_is_invalid(
    setup: tuple[dict[str, Any], Path], tmp_path: Path
) -> None:
    cfg, records = setup
    script = tmp_path / "bad.yaml"
    script.write_text("words:\n  - [1.0, 1.5, eins]\n  - [1.4, 2.0, zwei]\n", "utf-8")
    cfg["engines"]["recognition"]["script"] = str(script)
    expect_error(cfg, tmp_path, "engines.recognition.script", "overlap")
    script.write_text("words:\n  - [2.0, 2.5, eins]\n  - [1.0, 1.5, zwei]\n", "utf-8")
    expect_error(cfg, tmp_path, "engines.recognition.script", "not ascending")
    assert not records.exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write everywhere")
def test_ec10_records_dir_not_writable(setup: tuple[dict[str, Any], Path], tmp_path: Path) -> None:
    cfg, records = setup
    records.mkdir()
    records.chmod(0o500)
    try:
        expect_error(cfg, tmp_path, "records.dir", "writable")
        assert list(records.iterdir()) == []
    finally:
        records.chmod(0o700)


def test_ec12_other_wav_format_is_converted(tmp_path: Path) -> None:
    path = tmp_path / "stereo.wav"
    rate = 44_100
    frames = bytearray()
    for _ in range(rate):  # 1 s, 24 bit stereo, constant level
        sample = (1000 << 8).to_bytes(3, "little", signed=True)
        frames += sample + sample
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(3)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    clip = read_wav(path)
    assert abs(clip.duration_s - 1.0) < 0.001
    assert set(clip.samples[10:-10]) == {1000}


def test_ec12_unreadable_format_is_invalid_config(
    setup: tuple[dict[str, Any], Path], tmp_path: Path
) -> None:
    cfg, records = setup
    fake_mp3 = tmp_path / "talk.mp3"
    fake_mp3.write_bytes(b"ID3\x03\x00\x00\x00 not a wav file")
    cfg["input"]["path"] = str(fake_mp3)
    expect_error(cfg, tmp_path, "input.path", "unsupported audio format")
    assert not records.exists()
