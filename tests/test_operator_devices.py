"""PROJ-5: real recording devices plugged in or out while the web app runs (AK-20, AK-29, EC-5).

PortAudio reads its device list once, when it is initialized. ``FakeSoundDevice`` behaves the
same way: a device plugged in or out (``plugged``) shows up only after ``_terminate`` and
``_initialize``, and terminating closes every open stream, as PortAudio does.
"""

from __future__ import annotations

import asyncio
import threading
import time
from array import array
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from helpers import base_config, make_input

from audio_translator import devices, inputs, outputs
from audio_translator.control import preview
from audio_translator.control.controller import Controller
from audio_translator.control.settings import load_settings
from audio_translator.inputs import FRAME_SAMPLES

TEXT = "Guten Morgen, liebe Kolleginnen und Kollegen. Heute sprechen wir über das Projekt."


class FakeStream:
    def __init__(self, sd: FakeSoundDevice, kind: str, **kwargs: Any) -> None:
        self.sd = sd
        self.device = kwargs["device"]
        self.name = sd._visible[self.device]
        self.callback = kwargs.get("callback")
        self.finished_callback = kwargs.get("finished_callback")
        self.closed = False
        self._thread: threading.Thread | None = None
        sd.streams.append(self)

    def start(self) -> None:
        if self.name not in self.sd.plugged:
            raise RuntimeError("Error opening stream: device unavailable")
        self._thread = threading.Thread(target=self._feed, daemon=True)
        self._thread.start()

    def _feed(self) -> None:
        tone = array("h", [8000, -8000] * (FRAME_SAMPLES // 2)).tobytes()
        while not self.closed:
            if self.name not in self.sd.plugged:  # unplugged: PortAudio ends the stream
                if self.finished_callback is not None:
                    self.finished_callback()
                return
            if self.callback is not None:
                self.callback(tone, FRAME_SAMPLES, None, None)
            time.sleep(0.02)

    def write(self, data: bytes) -> None:
        pass

    def stop(self) -> None:
        pass

    def close(self, ignore_errors: bool = False) -> None:
        self.closed = True


class FakeSoundDevice:
    """A ``sounddevice`` module whose device list changes only when initialized anew."""

    def __init__(self, names: list[str]) -> None:
        self.plugged = list(names)
        self._visible = list(names)
        self.streams: list[FakeStream] = []
        self.default = SimpleNamespace(device=[-1, -1])
        self.initializations = 0
        self.closed_by_terminate = 0
        self.busy = False
        self.overlaps = 0

    def _terminate(self) -> None:
        if self.busy:
            self.overlaps += 1
        self.busy = True
        time.sleep(0.01)
        for stream in self.streams:
            if not stream.closed:
                self.closed_by_terminate += 1
                stream.closed = True
        self._visible = []

    def _initialize(self) -> None:
        time.sleep(0.01)
        self._visible = list(self.plugged)
        self.initializations += 1
        self.busy = False

    def query_devices(self) -> list[dict[str, Any]]:
        return [
            {"name": n, "max_input_channels": 1, "max_output_channels": 0} for n in self._visible
        ]

    def RawInputStream(self, **kwargs: Any) -> FakeStream:
        return FakeStream(self, "input", **kwargs)

    def RawOutputStream(self, **kwargs: Any) -> FakeStream:
        return FakeStream(self, "output", **kwargs)


@pytest.fixture
def sd(monkeypatch: pytest.MonkeyPatch) -> FakeSoundDevice:
    fake = FakeSoundDevice(["Built-in Microphone"])
    monkeypatch.delenv("AT_SIMULATED_DEVICES", raising=False)
    for module in (devices, inputs, outputs, preview):
        monkeypatch.setattr(module, "load_sounddevice", lambda: fake)
    return fake


@pytest.fixture
def controller(tmp_path: Path) -> Controller:
    wav, script, _ = make_input(tmp_path / "in", TEXT)
    configs = tmp_path / "configs"
    configs.mkdir()
    cfg = base_config(wav, script, tmp_path / "records")
    cfg["input"] = {"type": "device", "device": "USB Mixer"}
    (configs / "mixer.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    settings = load_settings(
        {
            "AT_CONFIG_DIR": str(configs),
            "AT_ADDRESS": "localhost",
            "OPERATOR_PASSWORD": "pw-123456",
            "SESSION_SECRET": "secret-123456",
        }
    )
    c = Controller(settings)
    c.select("mixer.yaml")
    return c


def run(coro: Any) -> None:
    asyncio.run(asyncio.wait_for(coro(), 60))


def phase(c: Controller) -> str:
    """The phase now (mypy would keep the value narrowed from an earlier check)."""
    return c.phase


async def wait_for(check: Any, timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while not check():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.05)


def test_the_fake_keeps_its_list_until_initialized_anew(sd: FakeSoundDevice) -> None:
    sd.plugged.append("USB Mixer")
    assert "USB Mixer" not in devices.list_input_devices().names
    assert not devices.device_connected("USB Mixer")
    assert devices.device_connected("USB Mixer", refresh=True)
    assert "USB Mixer" in devices.list_input_devices().names


def test_ec5_device_plugged_in_after_the_app_started(
    sd: FakeSoundDevice, controller: Controller
) -> None:
    listed = controller.inputs()  # "Reload devices"
    assert listed["devices"] == ["Built-in Microphone"]
    assert listed["config_input"]["connected"] is False
    sd.plugged.append("USB Mixer")
    listed = controller.inputs()
    assert listed["devices"] == ["Built-in Microphone", "USB Mixer"]
    assert listed["config_input"]["connected"] is True
    controller.select_input("USB Mixer")


def test_ec5_device_unplugged_after_the_app_started(
    sd: FakeSoundDevice, controller: Controller
) -> None:
    sd.plugged.append("USB Mixer")
    assert controller.inputs()["config_input"]["connected"] is True
    sd.plugged.remove("USB Mixer")
    listed = controller.inputs()
    assert listed["devices"] == ["Built-in Microphone"]
    assert listed["config_input"]["connected"] is False


def test_no_new_device_list_while_a_stream_is_open(sd: FakeSoundDevice) -> None:
    stream = devices.open_stream(sd, "input", device=0)
    sd.plugged.append("USB Mixer")
    assert devices.refresh_devices() is False
    assert "USB Mixer" not in devices.list_input_devices(refresh=True).names
    assert sd.closed_by_terminate == 0 and not stream.closed
    stream.close()
    assert devices.refresh_devices() is True
    assert "USB Mixer" in devices.list_input_devices().names


def test_never_initialized_anew_from_two_threads_at_once(sd: FakeSoundDevice) -> None:
    threads = [
        threading.Thread(target=lambda: devices.list_input_devices(refresh=True)) for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sd.initializations == 8 and sd.overlaps == 0


def test_ak20_check_before_the_start_uses_the_current_list(
    sd: FakeSoundDevice, controller: Controller
) -> None:
    async def main() -> None:
        await controller.start()
        assert phase(controller) == "idle"
        assert controller.start_error is not None
        assert "is not connected" in controller.start_error.message
        sd.plugged.append("USB Mixer")  # no "Reload devices" in between
        await controller.start()
        assert phase(controller) == "running", controller.start_error
        controller.stop()
        await controller.wait()

    run(main)


def test_level_of_a_missing_device_appears_when_it_is_plugged_in(
    sd: FakeSoundDevice, controller: Controller
) -> None:
    async def main() -> None:
        level = controller.level()
        assert level["source"] == "preview"
        await wait_for(lambda: controller.preview.problem is not None, 3)
        assert "not connected" in (controller.level()["problem"] or "")
        sd.plugged.append("USB Mixer")
        await wait_for(lambda: controller.level()["connected"] is True, 5)
        # the preview stream is closed before the start, so the start may read the list anew
        await controller.start()
        assert phase(controller) == "running", controller.start_error
        assert sd.closed_by_terminate == 0
        controller.stop()
        await controller.wait()

    run(main)


def test_ak29_unplugged_plugged_in_again_and_started_anew(
    sd: FakeSoundDevice, controller: Controller
) -> None:
    async def main() -> None:
        sd.plugged.append("USB Mixer")
        await controller.start()
        assert phase(controller) == "running", controller.start_error
        await asyncio.sleep(0.5)
        # while the Session's stream is open, nothing is initialized anew
        sd.plugged.append("Headset")
        assert "Headset" not in (await asyncio.to_thread(controller.inputs))["devices"]
        assert sd.closed_by_terminate == 0
        sd.plugged.remove("USB Mixer")
        await wait_for(lambda: controller.phase == "ended", 10)
        summary = controller.summary
        assert summary is not None and summary["input_lost"], summary
        listed = controller.inputs()
        assert "USB Mixer" not in listed["devices"] and "Headset" in listed["devices"]
        assert listed["config_input"]["connected"] is False
        sd.plugged.append("USB Mixer")
        assert controller.inputs()["config_input"]["connected"] is True
        await controller.start()  # same input, no restart of the app
        assert phase(controller) == "running", controller.start_error
        await asyncio.sleep(0.3)
        assert phase(controller) == "running"
        controller.stop()
        await controller.wait()
        assert controller.summary is not None and controller.summary["status"] == "stopped"
        assert sd.closed_by_terminate == 0

    run(main)


async def _preview_running_on_built_in_microphone(c: Controller) -> None:
    c.select_input("Built-in Microphone")
    assert c.level()["source"] == "preview"  # the page asks for the level all the time
    await wait_for(lambda: c.level()["connected"] is True, 5)


def test_reload_while_the_level_of_a_connected_device_runs_finds_a_new_device(
    sd: FakeSoundDevice, controller: Controller
) -> None:
    """Abnahme: "Reload devices" while the level preview keeps a stream open (AK-20, EC-5)."""

    async def main() -> None:
        await _preview_running_on_built_in_microphone(controller)
        sd.plugged.append("USB Mixer")  # the mixer is plugged in
        reload = asyncio.create_task(controller.reload_inputs())
        for _ in range(5):  # the page keeps asking for the level meanwhile
            controller.level()
            await asyncio.sleep(0.01)
        listed = await reload
        assert listed["devices"] == ["Built-in Microphone", "USB Mixer"]
        assert listed["config_input"]["connected"] is True
        assert sd.closed_by_terminate == 0
        # the next level request opens the preview again
        await wait_for(lambda: controller.level()["connected"] is True, 5)
        assert controller.level()["device"] == "Built-in Microphone"
        assert sd.closed_by_terminate == 0
        await controller.preview.stop()

    run(main)


def test_reload_while_the_level_runs_drops_an_unplugged_device(
    sd: FakeSoundDevice, controller: Controller
) -> None:
    async def main() -> None:
        sd.plugged.append("Headset")
        await asyncio.to_thread(controller.inputs)
        await _preview_running_on_built_in_microphone(controller)
        sd.plugged.remove("Headset")  # a device that is not selected is unplugged
        for _ in range(3):
            listed = await controller.reload_inputs()
            assert listed["devices"] == ["Built-in Microphone"]
            controller.level()
        assert sd.closed_by_terminate == 0
        await wait_for(lambda: controller.level()["connected"] is True, 5)
        await controller.preview.stop()

    run(main)


def test_reload_during_a_session_leaves_its_stream_open(
    sd: FakeSoundDevice, controller: Controller
) -> None:
    async def main() -> None:
        sd.plugged.append("USB Mixer")
        await controller.start()
        assert phase(controller) == "running", controller.start_error
        await asyncio.sleep(0.5)  # the Session's input stream is open
        sd.plugged.append("Headset")
        listed = await controller.reload_inputs()
        assert "Headset" not in listed["devices"]  # read anew after the Session
        assert sd.closed_by_terminate == 0 and phase(controller) == "running"
        controller.stop()
        await controller.wait()
        assert "Headset" in (await controller.reload_inputs())["devices"]
        assert sd.closed_by_terminate == 0

    run(main)
