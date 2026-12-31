"""PROJ-5: the controller of the web app (real time, fake engines, no LiveKit)."""

from __future__ import annotations

import asyncio
import csv
import json
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import base_config, make_input

from audio_translator.control.configs import list_configs
from audio_translator.control.controller import ControlError, Controller
from audio_translator.control.health import StageHealth, lag_level, lag_stats
from audio_translator.control.settings import load_settings
from audio_translator.levels import LevelMeter
from audio_translator.replay.stats import percentile

TEXT = "Guten Morgen, liebe Kolleginnen und Kollegen. Heute sprechen wir über das Projekt."


def write(folder: Path, name: str, data: dict[str, Any] | str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    text = data if isinstance(data, str) else yaml.safe_dump(data, allow_unicode=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    wav, script, duration = make_input(tmp_path / "in", TEXT)
    configs = tmp_path / "configs"
    cfg = base_config(wav, script, tmp_path / "records")
    write(configs, "demo.yaml", cfg)
    devices = write(
        tmp_path,
        "devices.yaml",
        {
            "devices": [
                {"name": "Desk mic", "file": str(wav)},
                {"name": "Silent input", "signal": "silence"},
                {"name": "Loud input", "signal": "tone", "level_dbfs": 0},
            ]
        },
    )
    monkeypatch.setenv("AT_SIMULATED_DEVICES", str(devices))
    settings = load_settings(
        {
            "AT_CONFIG_DIR": str(configs),
            "AT_ADDRESS": "localhost",
            "OPERATOR_PASSWORD": "pw-123456",
            "SESSION_SECRET": "secret-123456",
        }
    )
    return {
        "settings": settings,
        "configs": configs,
        "cfg": cfg,
        "wav": wav,
        "devices": devices,
        "duration": duration,
        "records": tmp_path / "records",
    }


def phase(c: Controller) -> str:
    """The phase now (mypy would keep the value narrowed from an earlier check)."""
    return c.phase


def run(coro: Callable[[], Awaitable[None]]) -> None:
    asyncio.run(asyncio.wait_for(coro(), 60))


async def wait_for(check: Callable[[], bool], timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while not check():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.05)


# --- config list -------------------------------------------------------------------------


def test_ak15_ak16_list_with_reasons_and_without_other_yaml(env: dict[str, Any]) -> None:
    configs: Path = env["configs"]
    write(configs, "livekit.yaml", {"port": 7880, "rtc": {"tcp_port": 7881}})
    bad = dict(env["cfg"])
    bad["session"] = {"source_language": "de", "target_language": "de"}
    write(configs, "broken.yaml", bad)
    write(configs, "not-yaml.yaml", "session: [unclosed")
    listing = list_configs(env["settings"])
    ids = [e.id for e in listing.entries]
    assert "livekit.yaml" not in ids
    assert ids == ["broken.yaml", "demo.yaml", "not-yaml.yaml"]
    demo = listing.find("demo.yaml")
    assert demo is not None and demo.valid
    row = demo.as_dict()
    assert (row["name"], row["source_language"], row["target_language"]) == ("demo", "de", "en")
    assert row["input"]["kind"] == "file"
    broken = listing.find("broken.yaml")
    assert broken is not None and not broken.valid
    assert broken.issues[0][0] == "session.target_language"
    assert not listing.find("not-yaml.yaml").valid  # type: ignore[union-attr]


def test_ak17_ak18_folder_read_anew_and_empty(env: dict[str, Any], tmp_path: Path) -> None:
    configs: Path = env["configs"]
    write(configs, "second.yml", env["cfg"])
    assert [e.id for e in list_configs(env["settings"]).entries] == ["demo.yaml", "second.yml"]
    empty = load_settings({"AT_CONFIG_DIR": str(tmp_path / "nothing"), "AT_ADDRESS": "localhost"})
    listing = list_configs(empty)
    assert listing.entries == []
    assert listing.problem and str(tmp_path / "nothing") in listing.problem
    assert "config/README.md" in listing.problem


def test_ec8_address_port_wifi_in_the_config_are_pointed_out(env: dict[str, Any]) -> None:
    cfg = dict(env["cfg"])
    cfg["listeners"] = {"enabled": True, "address": "10.0.0.9", "port": 9999}
    write(env["configs"], "venue.yaml", cfg)
    entry = list_configs(env["settings"]).find("venue.yaml")
    assert entry is not None and entry.valid and entry.delivery
    assert len(entry.notes) == 2


# --- inputs and level ------------------------------------------------------------------


def test_ak19_ak20_inputs_and_not_connected_device(env: dict[str, Any]) -> None:
    cfg = dict(env["cfg"])
    cfg["input"] = {"type": "device", "device": "USB Mixer"}
    path = write(env["configs"], "mixer.yaml", cfg)
    before = path.read_text("utf-8")

    async def main() -> None:
        c = Controller(env["settings"])
        c.select("mixer.yaml")
        inputs = c.inputs()
        assert inputs["devices"] == ["Desk mic", "Silent input", "Loud input"]
        assert inputs["selected"] == "config"
        assert inputs["config_input"] == {
            "kind": "device",
            "label": "USB Mixer",
            "connected": False,
        }
        await c.start()
        assert phase(c) == "idle" and c.start_error is not None
        assert "not connected" in c.start_error.message
        assert not env["records"].exists()
        c.select_input("Desk mic")
        await c.start()
        assert phase(c) == "running", c.start_error
        assert c.current is not None
        info = json.loads((c.current.session.records.path / "session.json").read_text())
        assert info["input"] == "Desk mic" and info["input_override"] == "Desk mic"
        c.stop()
        await c.wait()
        await c.preview.stop()

    run(main)
    assert path.read_text("utf-8") == before  # AK-19: the file is not changed


def test_ak21_ak22_ak23_level_preview(env: dict[str, Any]) -> None:
    cfg = dict(env["cfg"])
    cfg["input"] = {"type": "device", "device": "Desk mic"}
    write(env["configs"], "mic.yaml", cfg)

    async def main() -> None:
        c = Controller(env["settings"])
        c.select("demo.yaml")
        assert c.level() == {"source": "file", "file": env["wav"].name}  # AK-23
        c.select("mic.yaml")
        c.level()
        peaks = []
        for _ in range(20):
            await asyncio.sleep(0.1)
            level = c.level()
            peaks.append(level["dbfs"] if level["dbfs"] is not None else -90)
        assert level["source"] == "preview" and level["connected"]
        assert max(peaks) > -60
        assert not level["too_loud"]
        c.select_input("Loud input")
        c.level()
        await asyncio.sleep(0.3)
        assert c.level()["too_loud"] is True  # AK-22
        # EC-5: unplugged → named as missing instead of a frozen meter
        devices: Path = env["devices"]
        devices.write_text(
            yaml.safe_dump({"devices": [{"name": "Desk mic", "file": str(env["wav"])}]})
        )
        await asyncio.sleep(1.2)
        level = c.level()
        assert level["connected"] is False and "not connected" in level["problem"]
        await c.preview.stop()
        # nothing stored (AK-21)
        assert not env["records"].exists()

    run(main)


def test_ak22_level_meter_no_signal_and_too_loud() -> None:
    now = [0.0]
    meter = LevelMeter(now=lambda: now[0])
    from array import array

    quiet = array("h", [10] * 320)
    for _ in range(int(4.9 / 0.02)):
        now[0] += 0.02
        meter.feed(quiet)
    assert meter.snapshot()["no_signal"] is False
    now[0] += 0.2
    meter.feed(quiet)
    assert meter.snapshot()["no_signal"] is True
    meter.feed(array("h", [32767] * 320))
    snap = meter.snapshot()
    assert snap["too_loud"] is True and snap["no_signal"] is False
    now[0] += 1.9
    assert meter.snapshot()["too_loud"] is True
    now[0] += 0.2
    assert meter.snapshot()["too_loud"] is False


# --- start, stop, summary ---------------------------------------------------------------


def test_ak2_ak24_ak28_two_sessions_one_after_the_other(env: dict[str, Any]) -> None:
    async def main() -> None:
        c = Controller(env["settings"])
        c.select("demo.yaml")
        paths = []
        for _ in range(2):
            await c.start()
            assert phase(c) == "running", c.start_error
            snap = c.snapshot()["session"]
            assert snap["config"] == "demo" and snap["languages"] == ["de", "en"]
            assert snap["delivery"]["state"] == "Off"  # EC-7
            await wait_for(lambda: c.phase == "ended", env["duration"] + 15)
            summary = c.summary
            assert summary is not None
            assert summary["status"] == "completed" and summary["kind"] == "The input ended"
            assert summary["segments"] >= 2 and summary["spoken"] == summary["segments"]
            assert summary["lag_median_s"] is not None and summary["lag_p95_s"] is not None
            paths.append(summary["records"])
            # AK-28: Lag in the summary as in lag.csv
            with open(Path(summary["records"]) / "lag.csv", encoding="utf-8") as fh:
                lags = [float(r["lag_start_s"]) for r in csv.DictReader(fh) if r["status"] == "ok"]
            assert summary["lag_median_s"] == round(percentile(lags, 50), 3)
        assert paths[0] != paths[1]
        # EC-7 and AK-44: without delivery the Listener pages keep "not started"
        assert c.listener_state() == ("waiting", None)

    run(main)


def test_ak26_ak28_stop_and_summary(env: dict[str, Any]) -> None:
    async def main() -> None:
        c = Controller(env["settings"])
        c.select("demo.yaml")
        await c.start()
        await asyncio.sleep(1.0)
        c.stop()
        assert phase(c) == "stopping"
        await c.wait()
        assert phase(c) == "ended"
        assert c.summary is not None and c.summary["kind"] == "Stopped by the Operator"
        assert Path(c.summary["records"], "session.json").is_file()
        info = json.loads(Path(c.summary["records"], "session.json").read_text())
        assert info["status"] == "stopped"
        with pytest.raises(ControlError):
            c.stop()

    run(main)


def test_ec1_two_starts_at_once_make_one_session(env: dict[str, Any]) -> None:
    async def main() -> None:
        c = Controller(env["settings"])
        c.select("demo.yaml")
        await asyncio.gather(c.start(), c.start(), c.start())
        assert phase(c) == "running"
        c.stop()
        await c.wait()

    run(main)
    assert len(list(env["records"].iterdir())) == 1


def test_ec10_stop_while_starting(env: dict[str, Any]) -> None:
    async def main() -> None:
        c = Controller(env["settings"])
        c.select("demo.yaml")
        start = asyncio.create_task(c.start())
        await asyncio.sleep(0)
        assert phase(c) == "starting"
        c.stop()
        await start
        await c.wait()
        assert phase(c) == "ended" and c.summary is not None
        assert c.summary["status"] == "stopped"

    run(main)


def test_ak25_failed_start_leaves_nothing_and_allows_a_retry(env: dict[str, Any]) -> None:
    cfg = dict(env["cfg"])
    cfg["session"] = {**cfg["session"], "clock": "simulated"}
    write(env["configs"], "fast.yaml", cfg)
    cfg2 = dict(env["cfg"])
    cfg2["engines"] = {**cfg2["engines"], "translation": {"engine": "nope"}}
    write(env["configs"], "engine.yaml", cfg2)

    async def main() -> None:
        c = Controller(env["settings"])
        c.select("fast.yaml")
        t0 = time.monotonic()
        await c.start()
        assert time.monotonic() - t0 < 10
        assert phase(c) == "idle" and c.start_error and "real time" in c.start_error.message
        c.select("engine.yaml")
        await c.start()
        assert c.start_error and c.start_error.issues
        assert not env["records"].exists()
        c.select("demo.yaml")
        await c.start()
        assert phase(c) == "running"
        c.stop()
        await c.wait()

    run(main)


def test_ak25_livekit_not_reachable(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = dict(env["cfg"])
    cfg["listeners"] = {"enabled": True}
    write(env["configs"], "delivery.yaml", cfg)
    monkeypatch.setenv("LIVEKIT_URL", "ws://127.0.0.1:9")
    monkeypatch.setenv("LIVEKIT_API_KEY", "devkey")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "secret")

    async def main() -> None:
        c = Controller(env["settings"])
        c.select("delivery.yaml")
        t0 = time.monotonic()
        await c.start()
        assert time.monotonic() - t0 < 10
        assert c.start_error is not None
        assert "not reachable" in c.start_error.message and "docs/venue.md" in c.start_error.message

    run(main)
    assert not env["records"].exists()


def test_ak29_input_lost_and_restart_with_another_input(env: dict[str, Any]) -> None:
    cfg = dict(env["cfg"])
    cfg["input"] = {"type": "device", "device": "Desk mic"}
    write(env["configs"], "mic.yaml", cfg)
    devices: Path = env["devices"]
    original = devices.read_text()

    async def main() -> None:
        c = Controller(env["settings"])
        c.select("mic.yaml")
        await c.start()
        assert phase(c) == "running", c.start_error
        await asyncio.sleep(1.0)
        devices.write_text(
            yaml.safe_dump({"devices": [{"name": "Silent input", "signal": "silence"}]})
        )
        await wait_for(lambda: c.phase == "ended", 10)
        assert c.summary is not None and c.summary["status"] == "error"
        assert c.summary["input_lost"] and "Desk mic" in c.summary["error"]
        c.select_input("Silent input")
        await c.start()
        assert phase(c) == "running"
        devices.write_text(original)
        c.stop()
        await c.wait()
        assert c.summary["status"] == "stopped"

    run(main)


def test_ak30_language_before_start_and_during(env: dict[str, Any]) -> None:
    async def main() -> None:
        c = Controller(env["settings"])
        with pytest.raises(ControlError):
            c.set_language("en")  # no config chosen
        c.select("demo.yaml")
        c.set_language("en")
        assert c.snapshot()["selection"]["language"] == "en"
        await c.start()
        await asyncio.sleep(0.5)
        state = c.snapshot()["session"]
        assert state["current_language"] == "en" and state["channel"]["mode"] == "original"
        # EC-16: no original by hand while the original plays anyway
        with pytest.raises(ControlError):
            c.play_original()
        c.set_language("de")
        await asyncio.sleep(0.3)
        assert c.snapshot()["session"]["channel"]["mode"] == "live"
        c.play_original()
        await asyncio.sleep(0.3)
        ch = c.snapshot()["session"]["channel"]
        assert ch["mode"] == "passthrough" and ch["operator_hold"]
        assert ch["period"]["reason"] == "Operator" and not ch["period"]["returning"]
        c.resume_translation()
        ch = c.snapshot()["session"]["channel"]
        assert ch["period"]["returning"] and ch["period"]["needed"] == 2  # AK-55
        with pytest.raises(ControlError):
            c.set_language("fr")
        c.stop()
        await c.wait()
        assert c.selection.language == "de"  # the next Session starts with the config's

    run(main)


def test_ak3_the_session_runs_without_any_view(env: dict[str, Any]) -> None:
    """Nothing in the controller depends on a browser: the Session ends on its own."""

    async def main() -> None:
        c = Controller(env["settings"])
        c.select("demo.yaml")
        await c.start()
        await wait_for(lambda: c.phase == "ended", env["duration"] + 15)
        assert c.summary is not None and c.summary["status"] == "completed"

    run(main)


# --- health ----------------------------------------------------------------------------


def test_ak37_stage_states() -> None:
    now = [0.0]
    h = StageHealth(now=lambda: now[0])
    assert h.state()["state"] == "OK"
    h.record(None)
    h.record("timeout after 4 s")
    assert h.state() == {"state": "Failed", "reason": "timeout after 4 s", "calls": 2}
    now[0] = 10
    h.record(None)
    assert h.state()["state"] == "Degraded" and h.state()["reason"] == "timeout after 4 s"
    now[0] = 61
    assert h.state() == {"state": "OK", "reason": None, "calls": 3}


def test_ak39_ak40_ec12_lag_statistics() -> None:
    empty = lag_stats([], 10.0)
    assert empty["last_s"] is None and empty["median_s"] is None and empty["history"] == []
    lags = [(float(t), 1.0 + t / 100) for t in range(0, 400, 10)]
    stats = lag_stats(lags, 400.0)
    window = [round(v, 3) for t, v in lags if t >= 100]
    assert stats["median_s"] == round(percentile(window, 50), 3)
    assert stats["p95_s"] == round(percentile(window, 95), 3)
    assert len(stats["history"]) == len(window)
    assert [lag_level(x) for x in (3.0, 3.01, 5.0, 5.01)] == [
        "normal",
        "warning",
        "warning",
        "critical",
    ]


# --- edge cases without an own test so far ------------------------------------------------


def test_ec4_ec11_ak38_config_change_silence_and_operator_period(env: dict[str, Any]) -> None:
    cfg = dict(env["cfg"])
    cfg["input"] = {"type": "device", "device": "Silent input"}
    path = write(env["configs"], "quiet.yaml", cfg)

    async def main() -> None:
        c = Controller(env["settings"])
        c.select("quiet.yaml")
        await c.start()
        assert phase(c) == "running", c.start_error
        path.unlink()  # EC-4: the running Session does not care
        await asyncio.sleep(5.6)
        state = c.snapshot()["session"]
        assert phase(c) == "running" and state["config"] == "quiet"
        # EC-11: a long pause shows "No signal" at the input, the stages stay OK
        assert state["input"]["no_signal"] is True
        assert all(s["state"] == "OK" for s in state["stages"].values())
        # AK-38: the Passthrough tile gets the stage, the reason and the duration so far
        c.play_original()
        await asyncio.sleep(0.6)
        period = c.snapshot()["session"]["channel"]["period"]
        assert period["stage"] == "operator" and period["reason"] == "Operator"
        assert period["duration_s"] > 0
        c.stop()
        await c.wait()
        assert c.summary is not None and c.summary["status"] == "stopped"

    run(main)


def test_ec6_audio_support_missing(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    import audio_translator.devices as devices

    monkeypatch.delenv("AT_SIMULATED_DEVICES")
    monkeypatch.setattr(devices, "load_sounddevice", lambda: None)
    c = Controller(env["settings"])
    c.select("demo.yaml")
    inputs = c.inputs()
    assert inputs["problem"] and "Audio support is not installed" in inputs["problem"]


def test_ec9_a_new_app_starts_nothing_by_itself(env: dict[str, Any]) -> None:
    c = Controller(env["settings"])
    assert phase(c) == "idle"
    assert c.snapshot()["session"] is None
    assert c.listener_state() == ("waiting", None)


def test_ak30_language_while_the_second_session_starts(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """While a later Session starts, the click is for the starting Session, not the old one."""
    import audio_translator.control.controller as controller_module
    from audio_translator.session import prepare_session as real_prepare

    def slow_prepare(*args: Any, **kwargs: Any) -> Any:
        time.sleep(0.8)
        return real_prepare(*args, **kwargs)

    monkeypatch.setattr(controller_module, "prepare_session", slow_prepare)

    async def main() -> None:
        c = Controller(env["settings"])
        c.select("demo.yaml")
        await c.start()
        assert phase(c) == "running", c.start_error
        first = c.current
        c.stop()
        await c.wait()
        assert phase(c) == "ended"
        starting = asyncio.create_task(c.start())
        await wait_for(lambda: c.phase == "starting", 2)
        await asyncio.sleep(0.2)
        c.set_language("en")  # no "Unknown language: en"
        assert c.snapshot()["selection"]["language"] == "en"
        assert first is not None and first.session.source_language == "de"
        await starting
        assert phase(c) == "running", c.start_error
        assert c.current is not first
        state = c.snapshot()["session"]
        assert state["current_language"] == "en"
        await asyncio.sleep(0.3)
        assert c.snapshot()["session"]["channel"]["mode"] == "original"
        c.stop()
        await c.wait()

    run(main)
