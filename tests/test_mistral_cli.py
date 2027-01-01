"""The commands with Mistral engines (PROJ-6, AK-20, AK-32, AK-33, AK-37, AK-40, AK-11).

The simulated service runs in this test process; the commands run as their own processes.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from audio_translator.mistral_sim import SIM_KEY, MistralSim

REPO = Path(__file__).resolve().parents[1]
SPEECH_DE = REPO / "samples" / "mistral-de" / "speech-de.wav"


async def cli(*args: str, env: dict[str, str], timeout: float = 120) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        str(Path(sys.executable).parent / "audio-translator"), *args,
        env={**os.environ, **env},
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.DEVNULL,
    )  # fmt: skip
    out, err = await asyncio.wait_for(proc.communicate(), timeout)
    assert proc.returncode is not None
    return proc.returncode, out.decode(), err.decode()


def session_config(tmp: Path, records: Path) -> Path:
    cfg: dict[str, Any] = {
        "session": {"source_language": "de", "target_language": "en", "seed": 7},
        "input": {"type": "file", "path": str(SPEECH_DE)},
        "timeouts": {"stage_timeout_s": 4.0},
        "engines": {
            "vad": {"engine": "silero"},
            "recognition": {"engine": "mistral"},
            "translation": {"engine": "mistral"},
            "synthesis": {"engine": "mistral"},
        },
        "records": {"dir": str(records)},
    }
    path = tmp / "mistral.yaml"
    path.write_text(yaml.safe_dump(cfg), "utf-8")
    return path


@pytest.fixture
async def sim() -> Any:
    s = MistralSim()
    await s.start()
    yield s
    await s.stop()


def env_for(sim: MistralSim, key: str = SIM_KEY) -> dict[str, str]:
    return {"AT_MISTRAL_ENDPOINT": sim.url, "MISTRAL_API_KEY": key}


async def test_session_command_runs_and_never_shows_the_key(
    sim: MistralSim, tmp_path: Path
) -> None:
    config = session_config(tmp_path, tmp_path / "rec")
    code, out, err = await cli("session", "--config", str(config), env=env_for(sim))
    assert code == 0, err
    assert SIM_KEY not in out + err
    for path in (tmp_path / "rec").rglob("*"):
        if path.is_file() and path.suffix != ".wav":
            assert SIM_KEY not in path.read_text("utf-8", errors="replace"), path


@pytest.mark.parametrize("key", ["wrong-key", ""])
async def test_setup_problem_exit_5_without_records(
    sim: MistralSim, tmp_path: Path, key: str
) -> None:
    records = tmp_path / "rec"
    config = session_config(tmp_path, records)
    code, out, err = await cli("session", "--config", str(config), env=env_for(sim, key))
    assert code == 5, out + err
    assert "invalid API key" in err or "MISTRAL_API_KEY not set" in err
    assert "Mistral" in err
    assert not records.exists()
    if key:
        assert key not in out + err


async def test_unreachable_exit_6_or_start_with_original(sim: MistralSim, tmp_path: Path) -> None:
    records = tmp_path / "rec"
    config = session_config(tmp_path, records)
    await sim.go_offline(None)
    code, out, err = await cli("session", "--config", str(config), env=env_for(sim))
    assert code == 6, out + err
    assert "no connection" in err or "no answer in time" in err
    assert not records.exists()
    # with the option: starts in Passthrough and returns once the service answers
    task = asyncio.create_task(
        cli("session", "--config", str(config), "--original-if-offline", env=env_for(sim))
    )
    await asyncio.sleep(2.5)
    await sim.go_online()
    code, out, err = await task
    assert code == 0, err
    rec = next(records.iterdir())
    marks = (rec / "translation.txt").read_text("utf-8")
    assert "[Passthrough" in marks
    lines = [x for x in marks.splitlines() if x[:1].isdigit()]
    assert lines, "no translated Segment after the return"


async def test_hanging_service_is_unreachable(sim: MistralSim, tmp_path: Path) -> None:
    """Abnahme B-1: no answer within the check time counts as "no connection" (exit 6)."""
    records = tmp_path / "rec"
    config = session_config(tmp_path, records)
    sim.set_fault("all", "hang")
    code, out, err = await cli("session", "--config", str(config), env=env_for(sim))
    assert code == 6, out + err
    assert "Error" not in err
    assert "--original-if-offline" in err
    assert not records.exists()


async def test_fast_with_cloud_engines_is_refused(sim: MistralSim, tmp_path: Path) -> None:
    records = tmp_path / "rec"
    config = session_config(tmp_path, records)
    code, out, err = await cli("session", "--config", str(config), "--fast", env=env_for(sim))
    assert code == 2, out + err
    assert "real time only" in err
    assert sim.stats.chat_requests == 0
    assert not records.exists()


def run_config(tmp: Path, cap: float | None = None) -> Path:
    engines = {
        "session": {"seed": 42},
        "timeouts": {"stage_timeout_s": 4.0},
        "engines": {
            "vad": {"engine": "silero"},
            "recognition": {"engine": "mistral"},
            "translation": {"engine": "mistral"},
            "synthesis": {"engine": "mistral"},
        },
    }
    (tmp / "engines.yaml").write_text(yaml.safe_dump(engines), "utf-8")
    run: dict[str, Any] = {
        "name": "mistral-mini",
        "testset": {
            "name": "mini",
            "recordings": [
                {
                    "name": "speech-de",
                    "source_language": "de",
                    "target_language": "en",
                    "audio": str(SPEECH_DE),
                    "references": {
                        "transcript": str(REPO / "samples/mistral-de/reference-transcript.txt"),
                        "translations": {"en": str(REPO / "samples/mistral-de/reference-en.txt")},
                    },
                }
            ],
        },
        "engine_config": "engines.yaml",
        "runs_dir": str(tmp / "runs"),
    }
    if cap is not None:
        run["monthly_cap_eur"] = cap
    path = tmp / "run.yaml"
    path.write_text(yaml.safe_dump(run), "utf-8")
    return path


async def test_replay_run_asks_first_and_reports_costs(sim: MistralSim, tmp_path: Path) -> None:
    spending = tmp_path / "spending.json"
    env = {**env_for(sim), "AT_REPLAY_SPENDING": str(spending)}
    config = run_config(tmp_path)
    # not in a terminal and without --yes: shows the estimate, does not start
    code, out, err = await cli("replay", "run", str(config), env=env)
    assert code == 5, out + err
    assert "geschätzte Kosten" in out and "Laufzeit" in out and "in diesem Monat" in out
    assert not list((tmp_path / "runs").glob("*"))  # no run started
    code, out, err = await cli("replay", "run", str(config), "--yes", env=env)
    assert code in (0, 1), out + err
    run_dir = next((tmp_path / "runs").iterdir())
    report = (run_dir / "report.md").read_text("utf-8")
    assert "Kosten und Antwortzeiten (Cloud-Engines)" in report
    for stage in ("recognition", "translation", "synthesis"):
        assert stage in report
    results = json.loads((run_dir / "results.json").read_text("utf-8"))
    assert results["cloud"]["total_eur"] > 0
    # the ledger counts the run (AK-34)
    month = json.loads(spending.read_text())["months"]
    assert sum(m["eur"] for m in month.values()) > 0
    assert SIM_KEY not in report + json.dumps(results)


async def test_replay_run_above_the_monthly_cap(sim: MistralSim, tmp_path: Path) -> None:
    env = {**env_for(sim), "AT_REPLAY_SPENDING": str(tmp_path / "s.json")}
    code, _out, err = await cli(
        "replay", "run", str(run_config(tmp_path, cap=0.000001)), "--yes", env=env
    )
    assert code == 5
    assert "Monatsgrenze" in err
    assert not list((tmp_path / "runs").glob("*"))  # no run started


def test_cloud_tests_are_not_in_the_standard_run() -> None:
    text = (REPO / "pyproject.toml").read_text("utf-8")
    assert "not cloud" in text
    assert (REPO / "tests" / "test_mistral_cloud.py").is_file()
