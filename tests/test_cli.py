"""PROJ-1 command line: AK-1, AK-3, AK-4, AK-35, EC-9 as real processes."""

from __future__ import annotations

import csv
import json
import os
import signal
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import Any

from helpers import REPO, base_config, lag_rows, make_input, write_config

TALK = (
    "Guten Morgen, liebe Kolleginnen und Kollegen. Heute sprechen wir über das neue Projekt. "
    "Zuerst zeige ich den Plan | dann die Ergebnisse. Ein Punkt ist klar: wir brauchen Zeit."
)


def cli(*args: str) -> list[str]:
    return [sys.executable, "-m", "audio_translator", "session", *args]


def run(*args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cli(*args), capture_output=True, text=True, timeout=timeout, cwd=REPO, check=False
    )


def setup(tmp: Path, text: str = TALK) -> tuple[dict[str, Any], Path]:
    wav, script, _ = make_input(tmp / "in", text)
    records = tmp / "records"
    return base_config(wav, script, records), records


def only_session(records: Path) -> Path:
    sessions = list(records.iterdir())
    assert len(sessions) == 1
    return sessions[0]


def test_ak1_real_time_session_from_the_command_line(tmp_path: Path) -> None:
    cfg, records = setup(tmp_path, "Guten Morgen, liebe Kollegen. Das ist gut.")
    started = time.monotonic()
    result = run("--config", str(write_config(tmp_path, cfg)))
    elapsed = time.monotonic() - started
    assert result.returncode == 0, result.stderr
    rec = only_session(records)
    info = json.loads((rec / "session.json").read_text())
    assert elapsed >= info["input_end_s"]
    assert info["status"] == "completed"
    assert len(lag_rows(rec)) == 3
    assert "completed: 3 Segments (3 spoken, 0 failed, 0 passthrough)" in result.stdout
    for line in result.stderr.splitlines():  # structured logs
        entry = json.loads(line)
        assert entry["session"] == rec.name and entry["channel"] == "en"


def test_ak3_invalid_config_exit_code_and_message(tmp_path: Path) -> None:
    cfg, records = setup(tmp_path)
    cfg["session"]["target_language"] = "de"
    result = run("--config", str(write_config(tmp_path, cfg)))
    assert result.returncode == 2
    assert "session.target_language: must differ from source_language" in result.stderr
    cfg["session"]["target_language"] = "en"
    cfg["engines"]["synthesis"] = {"engine": "piper"}
    cfg["engines"]["translation"]["wordlist"] = "missing.yaml"
    result = run("--config", str(write_config(tmp_path, cfg)))
    assert result.returncode == 2
    assert "engines.synthesis.engine: unknown engine 'piper'" in result.stderr
    assert "engines.translation.wordlist: file not found" in result.stderr
    assert not records.exists()


def test_ak3_missing_config_file(tmp_path: Path) -> None:
    result = run("--config", str(tmp_path / "nope.yaml"))
    assert result.returncode == 2
    assert "config: file not found" in result.stderr


def test_ak35_lost_device_exit_code(tmp_path: Path) -> None:
    cfg, records = setup(tmp_path)
    cfg["input"] = {
        "type": "simulated_device",
        "path": cfg["input"]["path"],
        "disconnect_after_s": 6,
    }
    result = run("--config", str(write_config(tmp_path, cfg)), "--fast")
    assert result.returncode == 3
    assert "audio input lost" in result.stderr and "disappeared" in result.stderr
    rec = only_session(records)
    assert len(lag_rows(rec)) >= 2


def start_and_wait_for_segments(tmp: Path, cfg: dict[str, Any], records: Path, n: int) -> Any:
    proc = subprocess.Popen(
        cli("--config", str(write_config(tmp, cfg))),
        cwd=REPO,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        time.sleep(0.05)
        if records.exists() and any(records.iterdir()):
            rec = only_session(records)
            if (rec / "lag.csv").exists() and len(lag_rows(rec)) >= n:
                return proc, rec
    proc.kill()
    raise AssertionError("no Segments spoken in time")


def test_ak4_ctrl_c_ends_within_2_seconds(tmp_path: Path) -> None:
    cfg, records = setup(tmp_path)
    proc, rec = start_and_wait_for_segments(tmp_path, cfg, records, 2)
    sent = time.monotonic()
    proc.send_signal(signal.SIGINT)
    proc.wait(timeout=10)
    assert time.monotonic() - sent <= 2.0
    assert proc.returncode == 0
    rows = lag_rows(rec)
    assert len(rows) >= 2 and all(r["status"] for r in rows)
    transcript = (rec / "transcript.txt").read_text().splitlines()[1:]
    assert len(rows) == len(transcript)  # every cut Segment has its Lag entry
    info = json.loads((rec / "session.json").read_text())
    assert info["status"] == "stopped"
    with wave.open(str(rec / "output-en.wav")) as w:
        assert w.getnframes() > 0


def test_ec9_double_ctrl_c_leaves_readable_files(tmp_path: Path) -> None:
    cfg, records = setup(tmp_path)
    proc, rec = start_and_wait_for_segments(tmp_path, cfg, records, 1)
    sent = time.monotonic()
    proc.send_signal(signal.SIGINT)
    proc.send_signal(signal.SIGINT)
    proc.wait(timeout=10)
    assert time.monotonic() - sent <= 2.0
    with (rec / "lag.csv").open(newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][0] == "segment" and all(len(r) == 10 for r in rows)
    json.loads((rec / "session.json").read_text())
    with wave.open(str(rec / "output-en.wav")) as w:
        w.readframes(w.getnframes())


def test_records_dir_from_environment(tmp_path: Path) -> None:
    cfg, _ = setup(tmp_path, "Guten Morgen.")
    del cfg["records"]
    env = {**os.environ, "AT_DATA_DIR": str(tmp_path / "data")}
    result = subprocess.run(
        cli("--config", str(write_config(tmp_path, cfg)), "--fast"),
        capture_output=True,
        text=True,
        cwd=REPO,
        env=env,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert len(list((tmp_path / "data" / "sessions").iterdir())) == 1
