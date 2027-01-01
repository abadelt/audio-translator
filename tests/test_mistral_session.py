"""Sessions with the Mistral engines against the simulated service, in real time (PROJ-6).

AK-1 to AK-3, AK-7, AK-8, AK-11, AK-21 to AK-23, AK-25 to AK-31, AK-46, EC-5, EC-13, and the
Operator start (AK-15 to AK-19, EC-10, EC-11). No key, no internet.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import time
from array import array
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from helpers import make_input, segment_texts

from audio_translator.audio import AudioClip, read_wav, write_wav
from audio_translator.config import load_config
from audio_translator.control.controller import Controller
from audio_translator.control.settings import load_settings
from audio_translator.costs import BUDGET_REASON
from audio_translator.engines.base import RecognizedWord
from audio_translator.engines.script import load_script
from audio_translator.mistral_sim import MistralSim
from audio_translator.session import Session, prepare_session

REPO = Path(__file__).resolve().parents[1]
WORDLIST = REPO / "samples" / "wordlist-de-en.yaml"
SPEECH_DE = REPO / "samples" / "mistral-de" / "speech-de.wav"
SPEECH_EN = REPO / "samples" / "mistral-en" / "speech-en.wav"
# Sentence spans in speech-de.wav (from its waveform; the recognition gives no word times)
SENTENCES_DE = [(0.0, 2.54), (4.06, 7.40), (8.92, 10.82)]

TALK = (
    "Guten Morgen, liebe Kolleginnen und Kollegen. Heute sprechen wir über das Projekt. "
    "Das Projekt hat drei Teile. Der erste Teil ist die Planung. Der zweite Teil ist die "
    "Umsetzung. Der dritte Teil ist die Prüfung. Wir beginnen mit der Planung. "
    "Die Planung dauert eine Woche. Danach kommt die Umsetzung. Vielen Dank."
)


def mistral_config(
    wav: Path, records: Path, *, source: str = "de", target: str = "en", **extra: Any
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "session": {"source_language": source, "target_language": target, "seed": 7},
        "input": {"type": "file", "path": str(wav)},
        "timeouts": {"stage_timeout_s": 4.0},
        "engines": {
            "vad": {"engine": "silero"},
            "recognition": {"engine": "mistral"},
            "translation": {"engine": "mistral"},
            "synthesis": {"engine": "mistral"},
        },
        "records": {"dir": str(records)},
    }
    for key, value in extra.items():
        if key == "engines":
            cfg["engines"].update(value)
        else:
            cfg[key] = value
    return cfg


def prepare(cfg: dict[str, Any], tmp: Path) -> Session:
    path = tmp / "session.yaml"
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    return prepare_session(load_config(path), simulated_clock=False)


async def run(session: Session, during: Callable[[Session], Any] | None = None) -> Any:
    stop = asyncio.Event()
    task = asyncio.create_task(session.run(stop))
    if during is not None:
        await during(session)
    return await asyncio.wait_for(task, 120)


def talk_input(sim: MistralSim, folder: Path) -> tuple[Path, Path, float]:
    """A longer German recording the simulated service knows (tones + faint noise)."""
    wav, script, duration = make_input(folder, TALK)
    clip = read_wav(wav)
    pcm = np.frombuffer(clip.samples.tobytes(), dtype=np.int16).astype(np.int32)
    rng = np.random.default_rng(11)
    pcm = np.clip(pcm + rng.integers(-3, 4, len(pcm)), -32768, 32767).astype(np.int16)
    write_wav(wav, AudioClip(array("h", pcm.tobytes())))
    sim.add_track("de", wav, script)
    return wav, script, duration


def scripted(wav: Path, script: Path, records: Path, **extra: Any) -> dict[str, Any]:
    """Mistral engines, but the VAD from the script (the tones are not speech)."""
    cfg = mistral_config(wav, records, **extra)
    cfg["engines"]["vad"] = {"engine": "fake", "script": str(script)}
    return cfg


def info(records: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((records / "session.json").read_text("utf-8"))
    return data


def all_text(records: Path) -> str:
    return "\n".join(
        p.read_text("utf-8", errors="replace") for p in records.iterdir() if p.suffix != ".wav"
    )


def transcript_words(records: Path) -> list[str]:
    return " ".join(segment_texts(records / "transcript.txt")).split()


# --- a whole Session (AK-1, AK-3, AK-7, AK-8, AK-11, AK-31, AK-46) ---------------------------


async def test_de_en_session_with_mistral(mistral_sim: MistralSim, tmp_path: Path) -> None:
    session = prepare(mistral_config(SPEECH_DE, tmp_path / "rec"), tmp_path)
    outcome = await run(session)
    rec = outcome.records_dir
    assert outcome.status == "completed", outcome.error
    assert outcome.failed == 0
    translations = segment_texts(rec / "translation.txt")
    joined = " ".join(translations)
    assert "Good morning and welcome to our presentation." in joined
    assert "What actually is dark matter?" in joined
    data = info(rec)
    # costs per stage and in total (AK-31), response times per stage (AK-37)
    costs = data["costs"]
    assert set(costs["stages_eur"]) == {"recognition", "translation", "synthesis"}
    assert costs["estimated_total_eur"] > 0
    assert costs["cap_eur"] == 10.0
    assert data["cloud"] is True and data["budget_cap_eur"] == 10.0
    assert set(data["stage_times"]) >= {"recognition", "translation", "synthesis"}
    raw = json.loads((rec / "stage-times.json").read_text())
    assert len(raw["translation"]) >= 3
    # AK-11: the key is nowhere
    assert "sim-key" not in all_text(rec)
    # AK-8: the VAD ran locally (the service only saw recognition, chat and speech requests)
    assert mistral_sim.stats.connections >= 1


async def test_segment_times_match_what_was_said(mistral_sim: MistralSim, tmp_path: Path) -> None:
    session = prepare(mistral_config(SPEECH_DE, tmp_path / "rec"), tmp_path)
    outcome = await run(session)
    times = segment_spans(outcome.records_dir)
    assert len(times) >= len(SENTENCES_DE)
    starts = [a for a, _b in times]
    ends = [b for _a, b in times]
    for t_start, t_end in SENTENCES_DE:  # a sentence may be cut at a comma as well
        assert min(abs(a - t_start) for a in starts) <= 0.3, (times, SENTENCES_DE)
        assert min(abs(b - t_end) for b in ends) <= 0.3, (times, SENTENCES_DE)
    for a, b in times:  # and no Segment reaches into a pause
        assert any(t_start - 0.3 <= a and b <= t_end + 0.3 for t_start, t_end in SENTENCES_DE)


def segment_spans(records: Path, status: str | None = None) -> list[tuple[float, float]]:
    import csv

    with (records / "lag.csv").open(encoding="utf-8", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if status is None or r["status"] == status]
    return [(float(r["speaker_start_s"]), float(r["speaker_end_s"])) for r in rows]


async def test_en_de_session_with_mistral(mistral_sim: MistralSim, tmp_path: Path) -> None:
    cfg = mistral_config(SPEECH_EN, tmp_path / "rec", source="en", target="de")
    outcome = await run(prepare(cfg, tmp_path))
    assert outcome.status == "completed", outcome.error
    assert outcome.ok >= 1 and outcome.failed == 0
    assert segment_texts(outcome.records_dir / "transcript.txt")
    assert segment_texts(outcome.records_dir / "translation.txt")
    output = next(outcome.records_dir.glob("output*.wav"))
    assert read_wav(output).duration_s > 1.0


async def test_mixed_mistral_and_fake_engines(mistral_sim: MistralSim, tmp_path: Path) -> None:
    """AK-2: only the named stage is replaced."""
    cfg = mistral_config(
        SPEECH_DE,
        tmp_path / "rec",
        engines={
            "translation": {"engine": "fake", "wordlist": str(WORDLIST)},
            "synthesis": {"engine": "fake", "chars_per_second": 14},
        },
    )
    outcome = await run(prepare(cfg, tmp_path))
    assert outcome.status == "completed", outcome.error
    assert outcome.ok >= 3
    assert mistral_sim.stats.chat_requests == 0 and mistral_sim.stats.speech_requests == 0
    assert set(info(outcome.records_dir)["costs"]["stages_eur"]) == {"recognition"}


# --- outages (AK-21, AK-22, AK-23, EC-5, EC-13) ---------------------------------------------


async def test_recognition_reconnects_without_losing_or_doubling_words(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    wav, script, _duration = talk_input(mistral_sim, tmp_path / "in")
    reference = await run(prepare(scripted(wav, script, tmp_path / "a"), tmp_path))
    expected = transcript_words(reference.records_dir)
    assert len(expected) > 30

    async def drop_twice(_s: Session) -> None:
        await asyncio.sleep(5.0)
        mistral_sim.set_fault("realtime", "drop")
        await asyncio.sleep(6.0)
        mistral_sim.set_fault("realtime", "drop")

    connections = mistral_sim.stats.connections
    outcome = await run(prepare(scripted(wav, script, tmp_path / "b"), tmp_path), drop_twice)
    assert outcome.status == "completed", outcome.error
    assert mistral_sim.stats.connections - connections >= 3
    assert transcript_words(outcome.records_dir) == expected


async def test_service_ends_the_connection_after_a_maximum_duration(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    wav, script, _duration = talk_input(mistral_sim, tmp_path / "in")
    mistral_sim.max_duration_s = 7.0
    outcome = await run(prepare(scripted(wav, script, tmp_path / "rec"), tmp_path))
    mistral_sim.max_duration_s = None
    assert outcome.status == "completed", outcome.error
    words = transcript_words(outcome.records_dir)
    assert len(words) == len(set(zip(words, range(len(words)), strict=True)))
    assert words[:3] == ["Guten", "Morgen,", "liebe"]
    assert words[-2:] == ["Vielen", "Dank."]
    # no word twice in a row (a word repeated after a reconnect)
    assert all(a != b for a, b in itertools.pairwise(words))


async def test_internet_outage_passthrough_and_return(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    """AK-21, AK-22 (shortened: 4 s instead of 60 s)."""
    wav, script, _duration = talk_input(mistral_sim, tmp_path / "in")
    seen: list[dict[str, Any]] = []

    async def outage(s: Session) -> None:
        await asyncio.sleep(6.0)
        await mistral_sim.go_offline(4.0)
        for _ in range(40):
            await asyncio.sleep(0.1)
            seen.append(s.channel_status())

    outcome = await run(prepare(scripted(wav, script, tmp_path / "rec"), tmp_path), outage)
    assert outcome.status == "completed", outcome.error
    assert outcome.passthrough_periods >= 1
    reasons = {r["reason"] for st in seen if st.get("period") for r in st["period"]["reasons"]}
    assert reasons & {"no connection", "timeout", "recognition: no connection"} or any(
        "connection" in r or "timeout" in r for r in reasons
    ), reasons
    markers = (outcome.records_dir / "translation.txt").read_text("utf-8")
    assert "[Passthrough" in markers
    # back at the translation at the end: the last Segments are translated
    lags = segment_spans(outcome.records_dir, "ok")
    assert lags, "no translated Segment"
    assert lags[-1][0] > 12.0


def period_reasons(records: Path) -> set[str]:
    periods = info(records)["passthrough_periods"]
    return {
        reason
        for channel in periods.values()
        for p in channel
        for reason in [p["reason"], *(r["reason"] for r in p["more_reasons"])]
    }


async def test_recognition_falls_silent_passthrough_and_return(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    """Mac review 1 (AK-21, AK-24): the connection stays open but gives no more text while
    the speaker speaks: Passthrough "no text from recognition", rebuilt, back by itself."""
    wav, script, _duration = talk_input(mistral_sim, tmp_path / "in")

    async def mute(_s: Session) -> None:
        await asyncio.sleep(5.0)
        mistral_sim.set_fault("realtime", "mute")
        await asyncio.sleep(7.0)
        mistral_sim.set_fault("realtime", "ok")  # the muted connection itself stays mute

    connections = mistral_sim.stats.connections
    outcome = await run(prepare(scripted(wav, script, tmp_path / "rec"), tmp_path), mute)
    assert outcome.status == "completed", outcome.error
    assert outcome.passthrough_periods >= 1
    assert "no text from recognition" in period_reasons(outcome.records_dir)
    assert mistral_sim.stats.connections - connections >= 2  # rebuilt
    log = (outcome.records_dir / "session.log").read_text("utf-8")
    assert "translation back" in log
    lags = segment_spans(outcome.records_dir, "ok")
    assert lags[-1][0] > 16.0, lags  # translated again after the return


async def test_silence_without_speech_is_not_a_silent_recognition(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    """EC-1: no speech (VAD), no text: that is no failure, even on a mute connection."""
    wav = tmp_path / "silence.wav"
    write_wav(wav, AudioClip(array("h", bytes(2 * 16000 * 10))))
    mistral_sim.set_fault("realtime", "mute")
    outcome = await run(prepare(mistral_config(wav, tmp_path / "rec"), tmp_path))
    assert outcome.status == "completed", outcome.error
    assert outcome.passthrough_periods == 0
    log = (outcome.records_dir / "session.log").read_text("utf-8")
    assert "gives no text" not in log


async def test_dead_connection_is_found_and_rebuilt(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    """Mac review 2 (AK-22): the internet goes behind the router; the open connection is not
    closed, it just stays silent. The heartbeat finds it even in a pause without speech
    (no-text check off here), it is rebuilt once the network is back, and the translation
    comes back."""
    words = [(0.3, 0.8, "Guten"), (0.9, 1.5, "Morgen."), (2.0, 2.6, "Wir")]
    words.append((2.7, 3.4, "beginnen."))
    after = (
        "Das Projekt hat drei Teile. Der erste Teil ist die Planung. "
        "Der zweite Teil ist die Umsetzung. Vielen Dank."
    )
    t = 14.0
    for w in after.split():
        words.append((t, t + 0.5, w))
        t += 0.6 if not w.endswith(".") else 1.4
    wav, script, _ = make_input(tmp_path / "in", words, duration_s=t + 1.0)
    mistral_sim.add_track("de", wav, script)
    cfg = scripted(wav, script, tmp_path / "rec")
    cfg["engines"]["recognition"] = {"engine": "mistral", "heartbeat_s": 1.0,
                                     "no_text_after_s": 60}  # fmt: skip

    async def outage(_s: Session) -> None:
        await asyncio.sleep(5.0)  # in the pause: no Segment under way
        mistral_sim.set_fault("all", "dead", delay_s=4.0)

    connections = mistral_sim.stats.connections
    outcome = await run(prepare(cfg, tmp_path), outage)
    assert outcome.status == "completed", outcome.error
    log = (outcome.records_dir / "session.log").read_text("utf-8")
    assert "connection dead" in log
    assert mistral_sim.stats.connections - connections >= 2
    texts = " ".join(segment_texts(outcome.records_dir / "transcript.txt"))
    assert "Projekt" in texts and "Teile." in texts
    lags = segment_spans(outcome.records_dir, "ok")
    assert lags and lags[-1][0] >= 13.5, lags  # the words after the outage are translated


async def test_dead_connection_during_speech_returns(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    """Mac review 2 as measured: all open connections fall silent while a translation is
    under way, new ones work again after a while: Passthrough, then back by itself."""
    wav, script, _duration = talk_input(mistral_sim, tmp_path / "in")

    async def outage(_s: Session) -> None:
        await asyncio.sleep(6.0)
        mistral_sim.set_fault("all", "dead", delay_s=5.0)

    outcome = await run(prepare(scripted(wav, script, tmp_path / "rec"), tmp_path), outage)
    assert outcome.status == "completed", outcome.error
    assert outcome.passthrough_periods >= 1
    log = (outcome.records_dir / "session.log").read_text("utf-8")
    assert "translation back" in log
    lags = segment_spans(outcome.records_dir, "ok")
    assert lags[-1][0] > 16.0, lags


async def test_simulated_service_waits_through_a_long_pause(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    """Mac review 3: a reconnect just before a long pause gets only silence; the simulated
    service waits for sound instead of switching to 'unknown recording' (wrong words)."""
    words = [(0.3, 0.8, "Guten"), (0.9, 1.5, "Morgen."), (2.0, 2.6, "Wir"), (2.7, 3.4, "beginnen.")]
    t = 19.0  # 15 s of digital silence, like the pause in the long test talk
    for w in ["Das", "Projekt", "hat", "drei", "Teile.", "Vielen", "Dank."]:
        words.append((t, t + 0.5, w))
        t += 0.6 if not w.endswith(".") else 1.4
    wav, script, _ = make_input(tmp_path / "in", words, duration_s=t + 1.0)
    mistral_sim.add_track("de", wav, script)

    async def drop(_s: Session) -> None:
        await asyncio.sleep(10.0)  # deep in the pause: only silence is sent again
        mistral_sim.set_fault("realtime", "drop")

    outcome = await run(prepare(scripted(wav, script, tmp_path / "rec"), tmp_path), drop)
    assert outcome.status == "completed", outcome.error
    assert transcript_words(outcome.records_dir) == [w for _a, _b, w in words]


async def test_speech_breaks_off_in_the_middle(mistral_sim: MistralSim, tmp_path: Path) -> None:
    """EC-5: the part already played stays, the Segment fails, then Passthrough."""
    mistral_sim.set_fault("speech", "stall", count=1)
    cfg = mistral_config(SPEECH_DE, tmp_path / "rec", timeouts={"stage_timeout_s": 1.5})
    outcome = await run(prepare(cfg, tmp_path))
    assert outcome.status == "completed", outcome.error
    assert outcome.failed == 1
    assert outcome.passthrough_periods >= 1
    log = (outcome.records_dir / "session.log").read_text("utf-8")
    assert "stalled" in log or "speech" in log


async def test_content_filter_fails_one_segment(mistral_sim: MistralSim, tmp_path: Path) -> None:
    """EC-13: 'blocked by content filter', not a key problem; the Session goes on."""
    mistral_sim.set_fault("speech", "filter", count=1)
    outcome = await run(prepare(mistral_config(SPEECH_DE, tmp_path / "rec"), tmp_path))
    assert outcome.status == "completed", outcome.error
    assert outcome.failed == 1
    log = (outcome.records_dir / "session.log").read_text("utf-8")
    assert "blocked by content filter" in log
    assert "invalid API key" not in log


# --- budget cap (AK-27 to AK-31) ------------------------------------------------------------


async def test_budget_cap_passthrough_and_continue(mistral_sim: MistralSim, tmp_path: Path) -> None:
    wav, script, _duration = talk_input(mistral_sim, tmp_path / "in")
    cfg = scripted(wav, script, tmp_path / "rec", budget={"cap_eur": 0.0005})
    states: list[dict[str, Any]] = []
    sent_at_cap: dict[str, int] = {}

    async def operator(s: Session) -> None:
        assert s.costs is not None
        for _ in range(200):
            await asyncio.sleep(0.05)
            if not s.costs.allow():
                break
        assert not s.costs.allow(), "cap not reached"
        for _ in range(200):  # Segments already waiting are played first
            if s.channel_status().get("period"):
                break
            await asyncio.sleep(0.05)
        states.append(s.channel_status())
        sent_at_cap.update(
            chat=mistral_sim.stats.chat_requests, speech=mistral_sim.stats.speech_requests
        )
        await asyncio.sleep(2.0)
        # no paid requests while the cap holds
        assert mistral_sim.stats.chat_requests <= sent_at_cap["chat"] + 1
        assert s.costs.total_eur <= s.costs.cap_eur + 0.10
        cap = s.costs.cap_eur
        assert s.costs.extend(cap)
        assert not s.costs.extend(cap)  # EC-10
        assert s.costs.cap_eur == pytest.approx(cap + 0.0005)

    outcome = await run(prepare(cfg, tmp_path), operator)
    assert outcome.status == "completed", outcome.error
    period = states[0]["period"]
    assert any(r["reason"] == BUDGET_REASON for r in period["reasons"])
    assert period["returning"] is False  # no automatic return
    data = info(outcome.records_dir)["costs"]
    assert len(data["cap_extensions"]) >= 1
    assert data["reached_at_s"] is not None or data["cap_extensions"]


# --- Operator: start check, original audio, stop during the check ---------------------------


def phase(c: Controller) -> str:
    """The phase now (mypy would keep the value narrowed from an earlier check)."""
    return c.phase


def settings_for(tmp_path: Path, cfg: dict[str, Any]) -> Any:
    configs = tmp_path / "configs"
    configs.mkdir()
    (configs / "mistral.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), "utf-8")
    return load_settings(
        {
            "AT_CONFIG_DIR": str(configs),
            "AT_ADDRESS": "localhost",
            "OPERATOR_PASSWORD": "pw-123456",
            "SESSION_SECRET": "secret-123456",
        }
    )


async def wait_until(check: Callable[[], bool], timeout: float = 15.0) -> None:
    end = time.monotonic() + timeout
    while not check():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        await asyncio.sleep(0.05)


async def test_operator_start_check_setup_problem(mistral_sim: MistralSim, tmp_path: Path) -> None:
    records = tmp_path / "rec"
    c = Controller(settings_for(tmp_path, mistral_config(SPEECH_DE, records)))
    c.select("mistral.yaml")
    snap = c.snapshot()
    assert snap["selected"]["cloud"] is True  # AK-13: the view names the cloud processing
    mistral_sim.set_fault("all", "bad_key")
    await c.start()
    assert c.phase == "idle"
    err = c.snapshot()["start_error"]
    assert err["problems"] and not err["offline"]
    assert {p["cause"] for p in err["problems"]} == {"invalid API key"}
    assert all(p["remedy"] for p in err["problems"])
    assert not records.exists()  # AK-16: no Records
    assert "sim-key" not in json.dumps(c.snapshot())
    await c.preview.stop()


async def test_operator_offline_then_original_then_back(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    wav, script, _duration = talk_input(mistral_sim, tmp_path / "in")
    records = tmp_path / "rec"
    c = Controller(settings_for(tmp_path, scripted(wav, script, records)))
    c.select("mistral.yaml")
    await mistral_sim.go_offline(None)
    await c.start()
    err = c.snapshot()["start_error"]
    assert phase(c) == "idle" and err["offline"] is True  # AK-17: Try again / original
    assert not records.exists()
    await c.start(original=True)  # AK-18
    assert phase(c) == "running", c.start_error
    started = time.monotonic()
    await wait_until(lambda: c.snapshot()["session"]["channel"]["mode"] == "passthrough", 2)
    assert time.monotonic() - started < 0.5  # from the start, before the first Segment
    channel = c.snapshot()["session"]["channel"]
    assert channel["period"]["reason"]
    await asyncio.sleep(1.5)
    await mistral_sim.go_online()
    # AK-19: back to the translation by itself
    await wait_until(lambda: c.snapshot()["session"]["channel"]["mode"] == "live", 20)
    costs = c.snapshot()["session"]["costs"]
    assert costs is not None and costs["cap_eur"] == 10.0  # AK-25
    c.stop()
    await c.wait()
    await c.preview.stop()


async def test_operator_stop_during_the_check_leaves_nothing(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    """EC-11."""
    records = tmp_path / "rec"
    c = Controller(settings_for(tmp_path, mistral_config(SPEECH_DE, records)))
    c.select("mistral.yaml")
    mistral_sim.set_fault("all", "hang")
    task = asyncio.create_task(c.start())
    await wait_until(lambda: c.checking, 5)
    stopped = time.monotonic()
    c.stop()
    await task
    # Abnahme B-2: Stop ends the check at once, not after its 10 s
    assert time.monotonic() - stopped < 1.0
    assert c.phase in ("idle", "ended")
    assert c.start_error is None
    assert c.current is None
    assert not records.exists()
    # a new Session can start right away
    mistral_sim.clear_faults()
    await c.start()
    phase: str = c.phase  # changed by start (mypy narrows the attribute)
    assert phase == "running", c.start_error
    c.stop()
    await c.wait()
    await c.preview.stop()


async def test_operator_hanging_mistral_offers_start_with_original(
    mistral_sim: MistralSim, tmp_path: Path
) -> None:
    """Abnahme B-1: a service that does not answer counts as unreachable (AK-17, AK-18)."""
    records = tmp_path / "rec"
    c = Controller(settings_for(tmp_path, mistral_config(SPEECH_DE, records)))
    c.select("mistral.yaml")
    mistral_sim.set_fault("all", "hang")
    started = time.monotonic()
    await c.start()
    assert time.monotonic() - started < 11.5
    error = c.start_error
    assert error is not None and error.offline
    assert all("Error" not in p["cause"] for p in error.problems)
    assert not records.exists()
    await c.start(original=True)
    assert c.phase == "running", c.start_error
    c.stop()
    await c.wait()
    await c.preview.stop()


async def test_operator_extends_the_budget_once(mistral_sim: MistralSim, tmp_path: Path) -> None:
    wav, script, _duration = talk_input(mistral_sim, tmp_path / "in")
    cfg = scripted(wav, script, tmp_path / "rec", budget={"cap_eur": 0.0005})
    c = Controller(settings_for(tmp_path, cfg))
    c.select("mistral.yaml")
    await c.start()
    assert c.phase == "running", c.start_error
    await wait_until(lambda: c.snapshot()["session"]["costs"]["level"] == "reached", 20)
    seen = c.snapshot()["session"]["costs"]["cap_eur"]
    c.extend_budget(seen)
    from audio_translator.control.controller import ControlError

    with pytest.raises(ControlError):
        c.extend_budget(seen)  # second view or double click (EC-10)
    assert c.snapshot()["session"]["costs"]["extensions"] == 1
    c.stop()
    await c.wait()
    summary = c.snapshot()["summary"]
    assert summary["costs"]["cap_extensions"]  # AK-31
    await c.preview.stop()


# --- long Session (AK-24) -------------------------------------------------------------------


def passthrough_spans(records: Path, end: float) -> list[tuple[float, float]]:
    """Periods with the original audio (they count as "not silent")."""
    data = info(records)
    return [
        (float(p["start_s"]), float(p["end_s"]) if p["end_s"] is not None else end)
        for channel in data["passthrough_periods"].values()
        for p in channel
    ]


def unanswered_speech_s(
    words: list[RecognizedWord], covered: list[tuple[float, float]], end_s: float
) -> list[float]:
    """For each stretch without translation or original: how long was spoken in it."""
    spans = sorted(covered)
    holes: list[tuple[float, float]] = []
    at = 0.0
    for a, b in spans:
        if a > at:
            holes.append((at, a))
        at = max(at, b)
    if at < end_s:
        holes.append((at, end_s))
    return [sum(max(0.0, min(w.end_s, b) - max(w.start_s, a)) for w in words) for a, b in holes]


def test_only_spoken_time_counts_as_a_silent_channel() -> None:
    words = [RecognizedWord("a", t, t + 0.5) for t in range(0, 300)]  # speaking 0-300 s
    words = [w for w in words if not 100 <= w.start_s < 280]  # 180 s pause
    # translated until 100 s and from 280 s: the pause is no silent channel
    assert max(unanswered_speech_s(words, [(0, 100), (280, 300)], 300)) == 0
    # 2 minutes of speech after the pause without anything: silent channel
    words += [RecognizedWord("b", t, t + 1.0) for t in range(300, 420)]
    assert max(unanswered_speech_s(words, [(0, 100)], 420)) >= 120
    # ... unless the original ran then
    assert max(unanswered_speech_s(words, [(0, 100), (280, 420)], 420)) == 0


@pytest.mark.slow
async def test_soak_90_minutes_with_faults(mistral_sim: MistralSim, tmp_path: Path) -> None:
    """90 minutes (AT_SOAK_MINUTES) in real time against the simulated service with single
    errors and dropped connections: no crash, no silent channel, no growing memory."""
    import os
    import subprocess

    from audio_translator.replay.harness import resident_mb

    minutes = float(os.environ.get("AT_SOAK_MINUTES", "90"))
    talk = tmp_path / "talk"
    await asyncio.to_thread(
        subprocess.run,
        ["uv", "run", "--frozen", "audio-translator", "replay", "generate",
         str(REPO / "replay/long-talk/generator.yaml"), "--direction", "de-en", "--out", str(talk)],
        check=True,
    )  # fmt: skip
    wav, script = talk / "audio.wav", talk / "script.yaml"
    mistral_sim.add_track("de", wav, script)
    cfg = scripted(wav, script, tmp_path / "rec", budget={"cap_eur": 100})
    cfg["engines"]["translation"] = {"engine": "mistral"}
    memory: list[tuple[float, float]] = []

    async def faults() -> None:
        start = time.monotonic()
        n = 0
        while time.monotonic() - start < minutes * 60:
            await asyncio.sleep(30)
            n += 1
            memory.append((time.monotonic() - start, resident_mb()))
            if n % 10 == 0:
                mistral_sim.set_fault("realtime", "drop")
            elif n % 13 == 0:  # open connection without text (Mac review 1)
                mistral_sim.set_fault("realtime", "mute")
                await asyncio.sleep(15)
                mistral_sim.set_fault("realtime", "ok")
            elif n % 17 == 0:  # internet gone behind the router for 20 s (Mac review 2)
                mistral_sim.set_fault("all", "dead", delay_s=20)
            elif n % 7 == 0:
                mistral_sim.set_fault("chat", "error", count=1)
            elif n % 11 == 0:
                mistral_sim.set_fault("speech", "error", count=1)

    stop = asyncio.Event()
    session = prepare(cfg, tmp_path)
    task = asyncio.create_task(session.run(stop))
    await faults()
    stop.set()
    outcome = await asyncio.wait_for(task, 120)
    assert outcome.status in ("completed", "stopped"), outcome.error
    assert outcome.ok > 0.8 * outcome.segments
    # no silent channel: speech that got neither a translation nor the original (the talk
    # itself has a 3-minute pause, which is no silent channel)
    end = session.input_end_s
    covered = segment_spans(outcome.records_dir, "ok")
    covered += passthrough_spans(outcome.records_dir, end)
    silent = unanswered_speech_s(load_script(script), covered, end)
    assert max(silent, default=0.0) < 60, ("silent channel", silent)
    after = [mb for t, mb in memory if t >= 600]
    if len(after) >= 6:
        third = len(after) // 3
        first = sum(after[:third]) / third
        last = sum(after[-third:]) / third
        assert last <= first * 1.25, memory
