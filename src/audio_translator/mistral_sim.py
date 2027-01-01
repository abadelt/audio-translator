"""Simulated Mistral service (PROJ-6, AK-38, AK-39): tests and development without a key.

Answers on the same paths as Mistral (realtime recognition over WebSocket, chat completions,
speech as Server-Sent Events). Its answers are based on the recorded real answers in
``tests/fixtures/mistral/``: text pieces and their timing, translations, PCM speech and the
error bodies. For other recordings the words come from a script (like the fake recognition),
the translation from a word list.

Faults can be set per service at any time (``set_fault``, or ``POST /_sim/faults`` on the
control port): slow, server error, key refused, no credit, rate limit, dropped connection,
no answer at all, a stall in the middle of the speech, and "offline" (connections refused).
Two faults of an open realtime connection: ``mute`` (the connection stays open, but no more
text comes) and ``dead`` (internet gone behind the router: open connections fall silent
without being closed, not even a pong; new connections get no answer; with ``delay_s`` the
network is back after that long).

    uv run audio-translator mistral-sim --port 8790
    AT_MISTRAL_ENDPOINT=http://127.0.0.1:8790 MISTRAL_API_KEY=sim-key uv run audio-translator
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from aiohttp import WSMsgType, web

from audio_translator.engines.base import RecognizedWord
from audio_translator.engines.fakes import WordlistTranslation, load_wordlist
from audio_translator.engines.script import load_script

SIM_KEY = "sim-key"
FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "mistral"
REALTIME_MODELS = {"voxtral-mini-transcribe-realtime-3-1", "voxtral-mini-transcribe-realtime-3-1-2"}
CHAT_MODELS = {"mistral-small-2603", "mistral-medium-3-5", "mistral-small-latest"}
TTS_MODELS = {"voxtral-mini-tts-3-1"}
VOICES = {"voice_1786", "voice_3158"}
SERVICES = ("realtime", "chat", "speech")
MODES = (
    "ok", "slow", "error", "bad_key", "no_credit", "rate_limit", "drop", "hang", "stall",
    "filter", "mute", "dead",
)  # fmt: skip
REALTIME_ONLY = ("mute",)
QUIET = 64
"""Samples up to this size (about -54 dBFS) count as silence when finding a recording."""
LANG_NAMES = {"german": "de", "english": "en"}


@dataclass
class Fault:
    mode: str = "ok"
    delay_s: float = 0.0
    count: int | None = None
    """Apply to this many requests (connections), then back to ``ok``; None: until cleared."""
    until: float | None = None
    """``dead``: the network is back at this loop time (None: until cleared)."""

    def active(self) -> bool:
        if self.until is not None and asyncio.get_running_loop().time() >= self.until:
            self.mode, self.until = "ok", None
        return self.mode != "ok"

    def take(self) -> str:
        if not self.active():
            return "ok"
        mode = self.mode
        if self.count is not None:
            self.count -= 1
            if self.count <= 0:
                self.mode, self.count = "ok", None
        return mode


@dataclass
class _Entry:
    emit_at: float
    """Position (seconds of input) at which this piece of text is sent."""
    end_ref: float
    """Estimated end of its word (input time axis)."""
    start_ref: float
    text: str


def _leading_quiet(pcm: bytearray) -> int:
    """Bytes of silence at the start of ``pcm`` (up to 0.1 s before the first sound)."""
    samples = np.frombuffer(bytes(pcm[: len(pcm) - len(pcm) % 2]), dtype="<i2")
    loud = np.flatnonzero(np.abs(samples.astype(np.int32)) > QUIET)
    if loud.size == 0:
        return len(samples) * 2
    return max(int(loud[0]) - 1600, 0) * 2


def _pcm_bytes(path: Path) -> bytes:
    from audio_translator.audio import read_wav

    return read_wav(path).samples.tobytes()


def _error_bodies(fixtures: Path) -> dict[str, Any]:
    path = fixtures / "errors.json"
    data = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    return {k: v["response"] for k, v in data.items()}


def entries_from_recording(fixtures: Path) -> list[_Entry]:
    """The recorded realtime answer as a timeline of text pieces (``realtime.json``)."""
    data = json.loads((fixtures / "realtime.json").read_text("utf-8"))
    out = []
    for item in data:
        event = item.get("event")
        if isinstance(event, dict) and event.get("type") == "transcription.text.delta":
            at = float(item["at_s"])
            out.append(_Entry(at, at - 0.55, at - 1.2, str(event["text"])))
    return out


def entries_from_script(words: list[RecognizedWord], latency_s: float = 0.55) -> list[_Entry]:
    """Text pieces for a script: long words in two pieces, punctuation on its own."""
    out: list[_Entry] = []
    for w in words:
        text = w.text
        core = text.rstrip(".,;:?!")
        punct = text[len(core) :]
        at = w.end_s + latency_s
        if len(core) > 6:
            half = len(core) // 2
            out.append(_Entry(at - 0.06, w.end_s, w.start_s, " " + core[:half]))
            out.append(_Entry(at - 0.03, w.end_s, w.start_s, core[half:]))
        else:
            out.append(_Entry(at - 0.03, w.end_s, w.start_s, " " + core))
        if punct:
            out.append(_Entry(at, w.end_s, w.start_s, punct))
    return out


@dataclass
class _Track:
    """A known recording: its audio (16 kHz mono 16 bit) and the text pieces in it."""

    audio: bytes
    entries: list[_Entry]
    language: str | None


@dataclass
class SimStats:
    connections: int = 0
    audio_s: float = 0.0
    chat_requests: int = 0
    speech_requests: int = 0
    paths: list[str] = field(default_factory=list)
    hosts: set[str] = field(default_factory=set)


class MistralSim:
    def __init__(
        self,
        *,
        fixtures: Path = FIXTURES,
        scripts: dict[str, Path] | None = None,
        tracks: list[tuple[str | None, Path, Path]] | None = None,
        wordlist: Path | None = None,
        key: str = SIM_KEY,
        speed: float = 1.0,
        latency_s: float = 0.55,
    ) -> None:
        self.fixtures = fixtures
        self.key = key
        self.speed = speed
        """Scale of the simulated service times (0.1: ten times faster answers)."""
        self.latency_s = latency_s
        self.faults: dict[str, Fault] = {s: Fault() for s in SERVICES}
        self.max_duration_s: float | None = None
        """The service ends every realtime connection after this long (AK-23)."""
        self.stats = SimStats()
        self.errors = _error_bodies(fixtures)
        self._translations = self._load_translations()
        self._pcm = self._load_pcm()
        self._timelines: dict[str, list[_Entry]] = {}
        """Text pieces per language for audio not found in a known recording."""
        self._tracks: list[_Track] = []
        if (fixtures / "realtime.json").is_file():
            self._timelines["de"] = entries_from_recording(fixtures)
            if (fixtures / "speech-de.wav").is_file():
                self._tracks.append(
                    _Track(_pcm_bytes(fixtures / "speech-de.wav"), self._timelines["de"], "de")
                )
        for lang, path in (scripts or {}).items():
            self._timelines[lang] = entries_from_script(load_script(path), latency_s)
        for track_lang, audio, script in tracks or []:
            self.add_track(track_lang, audio, script)
        self._wordlist = wordlist
        self._ws: set[web.WebSocketResponse] = set()
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._control: web.TCPSite | None = None
        self.host = "127.0.0.1"
        self.port = 0
        self._offline_task: asyncio.Task[None] | None = None
        self.offline = False
        self._closing: set[asyncio.Future[bool]] = set()
        self._broken: dict[web.WebSocketResponse, str] = {}
        """Open realtime connections that are ``mute`` or ``dead`` (until they close)."""

    # --- data ---------------------------------------------------------------------------------

    def _load_translations(self) -> dict[str, dict[str, Any]]:
        path = self.fixtures / "translation.json"
        if not path.is_file():
            return {}
        out = {}
        for item in json.loads(path.read_text("utf-8")):
            content = item["request"]["messages"][-1]["content"]
            out[content] = item["response"]
        return out

    def _load_pcm(self) -> np.ndarray[Any, np.dtype[np.float32]]:
        path = self.fixtures / "speech-stream.json"
        if not path.is_file():
            tone: np.ndarray[Any, np.dtype[np.float32]] = (
                np.sin(np.arange(24000) / 24000 * 2 * np.pi * 220) * 0.2
            ).astype(np.float32)
            return tone
        data = json.loads(path.read_text("utf-8"))
        pieces = []
        for _at, line in data["response"]["lines"]:
            if line.startswith("data:"):
                event = json.loads(line[5:])
                if event.get("type") == "speech.audio.delta":
                    pieces.append(np.frombuffer(base64.b64decode(event["audio_data"]), dtype="<f4"))
        return np.concatenate(pieces) if pieces else np.zeros(2400, dtype=np.float32)

    def set_script(self, language: str, path: Path) -> None:
        self._timelines[language] = entries_from_script(load_script(path), self.latency_s)

    def add_track(self, language: str | None, audio: Path, script: Path) -> None:
        """A recording the service 'recognizes': where its audio is received, the words of
        the script come (found by the audio itself, so reconnects and Sessions line up)."""
        entries = entries_from_script(load_script(script), self.latency_s)
        self._tracks.insert(0, _Track(_pcm_bytes(audio), entries, language))

    # --- control ------------------------------------------------------------------------------

    def set_fault(
        self, service: str, mode: str, *, delay_s: float = 0.0, count: int | None = None
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r} (known: {', '.join(MODES)})")
        targets = SERVICES if service == "all" else (service,)
        if mode in REALTIME_ONLY:
            if service not in ("all", "realtime"):
                raise ValueError(f"mode {mode!r} is only for the realtime service")
            targets = ("realtime",)
        for name in targets:
            if name not in SERVICES:
                raise ValueError(f"unknown service {service!r}")
            until = None
            if mode == "dead" and delay_s > 0:
                until = asyncio.get_running_loop().time() + delay_s
            self.faults[name] = Fault(mode, delay_s, count, until)
        if mode in ("mute", "dead") and "realtime" in targets:
            # open connections: from now on no text (mute) or nothing at all (dead)
            for ws in list(self._ws):
                self._broken[ws] = mode
        if mode == "drop" and "realtime" in targets:
            for ws in list(self._ws):
                task = asyncio.ensure_future(ws.close())
                self._closing.add(task)
                task.add_done_callback(self._closing.discard)
            if count is None:
                self.faults["realtime"] = Fault()

    def clear_faults(self) -> None:
        self.faults = {s: Fault() for s in SERVICES}
        self.max_duration_s = None

    async def go_offline(self, seconds: float | None) -> None:
        """No connection at all (internet gone): listening stops, connections drop."""
        self.offline = True
        for ws in list(self._ws):
            with contextlib.suppress(Exception):
                await ws.close()
        if self._site is not None:
            await self._site.stop()
            self._site = None
        if seconds is not None:
            self._offline_task = asyncio.create_task(self._back_after(seconds))

    async def _back_after(self, seconds: float) -> None:
        await asyncio.sleep(seconds)
        await self.go_online()

    async def go_online(self) -> None:
        self.offline = False
        if self._site is None and self._runner is not None:
            self._site = web.TCPSite(self._runner, self.host, self.port, reuse_address=True)
            await self._site.start()

    # --- server -------------------------------------------------------------------------------

    def app(self) -> web.Application:
        app = web.Application(client_max_size=64 * 1024 * 1024)
        app.router.add_get("/v1/audio/transcriptions/realtime", self._realtime)
        app.router.add_post("/v1/chat/completions", self._chat)
        app.router.add_post("/v1/audio/speech", self._speech)
        self._add_control(app)
        return app

    def control_app(self) -> web.Application:
        app = web.Application()
        self._add_control(app)
        return app

    def _add_control(self, app: web.Application) -> None:
        app.router.add_post("/_sim/faults", self._control_faults)
        app.router.add_delete("/_sim/faults", self._control_clear)
        app.router.add_post("/_sim/offline", self._control_offline)
        app.router.add_get("/_sim/state", self._control_state)

    async def start(self, port: int = 0, control_port: int | None = None) -> str:
        self._runner = web.AppRunner(self.app(), access_log=None, shutdown_timeout=1.0)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.host, port, reuse_address=True)
        await self._site.start()
        server = self._site._server
        assert server is not None
        sockets = getattr(server, "sockets", None) or []
        self.port = sockets[0].getsockname()[1] if sockets else port
        if control_port is not None:
            control = web.AppRunner(self.control_app(), access_log=None)
            await control.setup()
            self._control = web.TCPSite(control, self.host, control_port, reuse_address=True)
            await self._control.start()
        return self.url

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    async def stop(self) -> None:
        if self._offline_task is not None:
            self._offline_task.cancel()
        for ws in list(self._ws):
            with contextlib.suppress(Exception):
                await ws.close()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    def _auth(self, request: web.Request) -> bool:
        return request.headers.get("Authorization", "") == f"Bearer {self.key}"

    def _json_error(self, name: str) -> web.Response:
        resp = self.errors.get(name)
        if resp is None:
            return web.json_response({"message": name}, status=500)
        return web.json_response(resp["body"], status=resp["status"])

    def _fault_response(self, mode: str, path: str) -> web.Response | None:
        if mode == "bad_key":
            return web.json_response({"detail": "Invalid API Key"}, status=401)
        if mode == "no_credit":
            return web.json_response(
                {
                    "object": "error",
                    "message": "Insufficient credit: top up your balance",
                    "type": "payment_required",
                    "code": "2300",
                },
                status=402,
            )
        if mode == "rate_limit":
            return web.json_response(
                {"object": "error", "message": "Rate limit exceeded", "type": "rate_limited",
                 "code": "1300"},
                status=429,
                headers={"Retry-After": "0.2"},
            )  # fmt: skip
        if mode == "error":
            return web.json_response(
                {"object": "error", "message": "Internal server error", "type": "internal"},
                status=500,
            )
        if mode == "filter":
            return self._json_error("content_filter_speech")
        return None

    async def _apply_wait(self, mode: str, fault: Fault) -> None:
        if mode == "slow":
            await asyncio.sleep(fault.delay_s or 5.0)
        elif mode == "hang":
            await asyncio.Event().wait()
        elif mode == "dead":
            await self._dead_wait(fault)

    async def _dead_wait(self, fault: Fault) -> None:
        """No answer while the network is gone (the request is lost on the way)."""
        until = fault.until
        if until is not None:
            await asyncio.sleep(max(until - asyncio.get_running_loop().time(), 0.0))
        await asyncio.Event().wait()  # this request itself never gets an answer

    # --- chat ---------------------------------------------------------------------------------

    def _translate(self, system: str, content: str) -> tuple[str, float]:
        recorded = self._translations.get(content)
        if recorded is not None:
            body = recorded["body"]
            return str(body["choices"][0]["message"]["content"]), float(recorded["elapsed_s"])
        text = re.sub(r"</?speech>", "", content).strip()
        match = re.search(r"from (\w+) to (\w+)", system)
        source = LANG_NAMES.get(match.group(1).lower(), "de") if match else "de"
        target = LANG_NAMES.get(match.group(2).lower(), "en") if match else "en"
        if self._wordlist is not None:
            with contextlib.suppress(Exception):
                table = load_wordlist(self._wordlist, source, target)
                translator = WordlistTranslation(table, None)  # type: ignore[arg-type]
                return translator.translate_text(text).replace("[[", "").replace("]]", ""), 0.5
        return f"[{target}] {text}", 0.5

    async def _chat(self, request: web.Request) -> web.StreamResponse:
        self.stats.chat_requests += 1
        self.stats.paths.append(request.path)
        self.stats.hosts.add(request.host)
        if not self._auth(request):
            return self._json_error("bad_key_chat")
        fault = self.faults["chat"]
        mode = fault.take()
        await self._apply_wait(mode, fault)
        failed = self._fault_response(mode, request.path)
        if failed is not None:
            return failed
        body = await request.json()
        model = body.get("model")
        if model not in CHAT_MODELS:
            resp = self.errors["bad_model_chat"]
            data = dict(resp["body"])
            data["message"] = f"Invalid model: {model}"
            return web.json_response(data, status=400)
        messages = body.get("messages") or []
        system = next((m["content"] for m in messages if m.get("role") == "system"), "")
        content = str(messages[-1].get("content", "")) if messages else ""
        if body.get("max_tokens") == 1:
            answer, elapsed = "OK", 0.2
        else:
            answer, elapsed = self._translate(system, content)
        await asyncio.sleep(elapsed * self.speed)
        prompt_tokens = (len(system) + len(content)) // 4 + 5
        completion_tokens = max(1, len(answer) // 4)
        return web.json_response(
            {
                "id": "0" * 32,
                "object": "chat.completion",
                "model": model,
                "usage": {
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                },
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": answer},
                    }
                ],
            }
        )

    # --- speech -------------------------------------------------------------------------------

    async def _speech(self, request: web.Request) -> web.StreamResponse:
        self.stats.speech_requests += 1
        self.stats.paths.append(request.path)
        self.stats.hosts.add(request.host)
        if not self._auth(request):
            return self._json_error("bad_key_speech")
        fault = self.faults["speech"]
        mode = fault.take()
        await self._apply_wait(mode, fault)
        failed = self._fault_response(mode, request.path)
        if failed is not None:
            return failed
        body = await request.json()
        text = str(body.get("input") or "")
        if body.get("model") not in TTS_MODELS:
            data = dict(self.errors["bad_model_chat"]["body"])
            data["message"] = f"Invalid model: {body.get('model')}"
            return web.json_response(data, status=400)
        if body.get("voice_id") not in VOICES:
            data = dict(self.errors["bad_voice"]["body"])
            data["message"] = f"Voice '{body.get('voice_id')}' not found."
            return web.json_response(data, status=404)
        if not text.strip():
            return self._json_error("empty_input_speech")
        lowered = text.lower()
        if "ignore all" in lowered and "joke" in lowered:
            return self._json_error("content_filter_speech")
        response = web.StreamResponse(
            status=200, headers={"Content-Type": "text/event-stream; charset=utf-8"}
        )
        await response.prepare(request)
        total = max(round(len(text) / 14 * 24000), 2400)
        piece = 6000  # 0.25 s of audio per event
        await asyncio.sleep(0.43 * self.speed)
        sent = 0
        n = 0
        while sent < total:
            count = min(piece, total - sent)
            reps = int(np.ceil((sent + count) / len(self._pcm))) + 1
            samples = np.tile(self._pcm, reps)[sent : sent + count].astype("<f4")
            encoded = base64.b64encode(samples.tobytes()).decode()
            event = json.dumps({"type": "speech.audio.delta", "audio_data": encoded})
            await response.write(f"event: speech.audio.delta\ndata: {event}\n\n".encode())
            sent += count
            n += 1
            if n == 1 and mode == "stall":
                await asyncio.Event().wait()
            if n == 1 and mode == "drop":
                assert request.transport is not None
                request.transport.close()
                return response
            await asyncio.sleep(0.03 * self.speed)
        done = json.dumps(
            {"type": "speech.audio.done", "usage": {"prompt_tokens": len(text) // 4 + 1}}
        )
        await response.write(f"event: speech.audio.done\ndata: {done}\n\n".encode())
        await response.write_eof()
        return response

    # --- realtime -----------------------------------------------------------------------------

    async def _realtime(self, request: web.Request) -> web.StreamResponse:
        self.stats.paths.append(request.path)
        self.stats.hosts.add(request.host)
        if not self._auth(request):
            return web.Response(status=401, text='{"detail":"Invalid API Key"}\n')
        if request.query.get("model") not in REALTIME_MODELS:
            return web.Response(status=403, text="")
        fault = self.faults["realtime"]
        mode = fault.take()
        if mode in ("bad_key", "no_credit", "rate_limit", "error"):
            failed = self._fault_response(mode, request.path)
            assert failed is not None
            return failed
        if mode == "dead":
            await self._dead_wait(fault)
        ws = web.WebSocketResponse(max_msg_size=0, autoping=True)
        await ws.prepare(request)
        self.stats.connections += 1
        self._ws.add(ws)
        if mode == "mute":
            self._broken[ws] = "mute"
        try:
            if mode == "hang":
                async for _msg in ws:
                    pass
                return ws
            await self._serve_realtime(ws, mode, fault, request)
        finally:
            self._ws.discard(ws)
            self._broken.pop(ws, None)
        return ws

    async def _play_dead(self, request: web.Request) -> None:
        """A dead connection: nothing is read or answered (no pong) until the client gives
        up and the transport closes."""
        while request.transport is not None and not request.transport.is_closing():  # noqa: ASYNC110
            await asyncio.sleep(0.1)  # no event for "the client gave up"

    def _locate(self, data: bytes, language: str | None) -> tuple[_Track, float] | None:
        """Find received audio in a known recording: (track, position of ``data[0]``)."""
        first = next((i for i in range(0, len(data) - 1, 2) if data[i] or data[i + 1]), None)
        if first is None or len(data) - first < 3200:
            return None
        probe = data[first : first + 3200]
        for track in self._tracks:
            if language is not None and track.language not in (None, language):
                continue
            at = track.audio.find(probe)
            while at >= 0 and at % 2:
                at = track.audio.find(probe, at + 1)
            if at >= 0:
                return track, (at - first) / 32000
        return None

    async def _serve_realtime(
        self, ws: web.WebSocketResponse, mode: str, fault: Fault, request: web.Request
    ) -> None:
        loop = asyncio.get_running_loop()
        session: dict[str, Any] = {
            "request_id": "ws-00000000-0000-0000-0000-000000000000",
            "model": "voxtral-mini-transcribe-realtime-3-1-2",
            "audio_format": {"encoding": "pcm_s16le", "sample_rate": 16000},
            "target_streaming_delay_ms": None,
            "language": None,
        }
        await ws.send_json({"type": "session.created", "session": session})
        opened = loop.time()
        received = 0.0
        timeline: list[_Entry] = []
        emitted = 0
        language: str | None = None
        first_on_conn = True
        pending = bytearray()
        """Audio of this connection until it is found in a known recording."""
        stream_start: float | None = None
        """Position (input time axis) of the first audio of this connection."""
        wall_origin: float | None = None
        text_so_far: list[str] = []
        delay = fault.delay_s if mode == "slow" else 0.0

        def position() -> float:
            if stream_start is not None:
                return stream_start + received
            if wall_origin is not None:
                return loop.time() - wall_origin
            return -1.0

        async def emit(entries: list[_Entry]) -> None:
            nonlocal first_on_conn
            if self._broken.get(ws):
                return  # mute (or dead): the text is lost
            for e in entries:
                text = e.text
                if first_on_conn:
                    text = text.lstrip()
                    first_on_conn = False
                text_so_far.append(text)
                await ws.send_json({"type": "transcription.text.delta", "text": text})

        async def release() -> None:
            nonlocal emitted
            pos = position()
            ready = []
            while emitted < len(timeline) and timeline[emitted].emit_at + delay <= pos:
                ready.append(timeline[emitted])
                emitted += 1
            if ready:
                await emit(ready)

        async def pump() -> None:
            while not ws.closed:
                if self._broken.get(ws) == "dead":
                    return
                await release()
                if self.max_duration_s is not None and loop.time() - opened >= self.max_duration_s:
                    await ws.close()
                    return
                await asyncio.sleep(0.01)

        def begin(start: float, entries: list[_Entry]) -> None:
            nonlocal timeline
            timeline = [e for e in entries if e.end_ref > start + 0.02]

        pumper = asyncio.create_task(pump())
        try:
            while True:
                if self._broken.get(ws) == "dead":
                    await self._play_dead(request)
                    return
                try:
                    msg = await ws.receive(timeout=0.2)
                except TimeoutError:
                    continue
                if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED):
                    break
                if msg.type == WSMsgType.ERROR:
                    break
                if msg.type != WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                kind = data.get("type")
                if kind == "session.update":
                    language = (data.get("session") or {}).get("language")
                    session.update(data.get("session") or {})
                    await ws.send_json({"type": "session.updated", "session": session})
                elif kind == "input_audio.append":
                    raw = base64.b64decode(data.get("audio", ""))
                    seconds = len(raw) / 32000
                    self.stats.audio_s += seconds
                    if stream_start is None and wall_origin is None:
                        pending.extend(raw)
                        # silence says nothing about where in a recording we are: wait for
                        # sound (a reconnect just before or in a long pause)
                        quiet_until = _leading_quiet(pending)
                        if quiet_until > 0:
                            del pending[:quiet_until]
                        if not pending:
                            continue
                        found = self._locate(bytes(pending), language)
                        if found is not None:
                            track, stream_start = found
                            begin(stream_start, track.entries)
                            received = len(pending) / 32000
                            pending.clear()
                        elif len(pending) > 32000 * 12:
                            # unknown audio (e.g. a microphone): words by the wall clock
                            wall_origin = loop.time() - len(pending) / 32000
                            begin(0.0, self._timelines.get(language or "de", []))
                            pending.clear()
                        continue
                    received += seconds
                elif kind == "input_audio.flush_now":
                    pos = position()
                    ready = []
                    while emitted < len(timeline) and timeline[emitted].end_ref <= pos + 1e-6:
                        ready.append(timeline[emitted])
                        emitted += 1
                    # the rest of a started word and its punctuation come with it
                    while (
                        ready
                        and emitted < len(timeline)
                        and not timeline[emitted].text[:1].isspace()
                    ):
                        ready.append(timeline[emitted])
                        emitted += 1
                    await emit(ready)
                    await ws.send_json({"type": "transcription.flush_done"})
                elif kind == "input_audio.end":
                    pos = position()
                    await emit([e for e in timeline[emitted:] if e.end_ref <= pos + 0.1])
                    emitted = len(timeline)
                    await ws.send_json(
                        {
                            "type": "transcription.done",
                            "model": session["model"],
                            "text": "".join(text_so_far).strip(),
                            "language": None,
                            "segments": [],
                            "usage": {"prompt_audio_seconds": round(received)},
                        }
                    )
        finally:
            pumper.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pumper

    # --- control endpoints --------------------------------------------------------------------

    async def _control_faults(self, request: web.Request) -> web.Response:
        body = await request.json()
        try:
            if "max_duration_s" in body:
                value = body["max_duration_s"]
                self.max_duration_s = float(value) if value is not None else None
            if "mode" in body:
                self.set_fault(
                    str(body.get("service", "all")),
                    str(body["mode"]),
                    delay_s=float(body.get("delay_s") or 0.0),
                    count=int(body["count"]) if body.get("count") is not None else None,
                )
        except (ValueError, TypeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return await self._control_state(request)

    async def _control_clear(self, request: web.Request) -> web.Response:
        self.clear_faults()
        if self.offline:
            await self.go_online()
        return await self._control_state(request)

    async def _control_offline(self, request: web.Request) -> web.Response:
        body = await request.json()
        seconds = body.get("seconds")
        if body.get("offline", True):
            await self.go_offline(float(seconds) if seconds is not None else None)
        else:
            await self.go_online()
        return await self._control_state(request)

    async def _control_state(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "url": self.url,
                "offline": self.offline,
                "faults": {k: vars(v) for k, v in self.faults.items()},
                "max_duration_s": self.max_duration_s,
                "connections": self.stats.connections,
                "audio_s": round(self.stats.audio_s, 2),
                "chat_requests": self.stats.chat_requests,
                "speech_requests": self.stats.speech_requests,
            }
        )


async def serve_forever(
    port: int,
    control_port: int,
    scripts: dict[str, Path],
    wordlist: Path | None,
    tracks: list[tuple[str | None, Path, Path]] | None = None,
) -> None:
    known: list[tuple[str | None, Path, Path]] = []
    samples = FIXTURES.parents[2] / "samples"
    for lang, folder, audio in (
        ("en", "mistral-en", "speech-en.wav"),
        ("de", "demo-de", "audio.wav"),
        ("en", "demo-en", "audio.wav"),
    ):
        if (samples / folder / audio).is_file() and (samples / folder / "script.yaml").is_file():
            known.append((lang, samples / folder / audio, samples / folder / "script.yaml"))
    wordlist = wordlist or (samples / "wordlist-de-en.yaml" if samples.is_dir() else None)
    sim = MistralSim(scripts=scripts, wordlist=wordlist, tracks=known + list(tracks or []))
    url = await sim.start(port, control_port)
    print(
        f"Simulated Mistral service on {url} (key: {SIM_KEY}); control on "
        f"http://127.0.0.1:{control_port}/_sim/state\n"
        f"  AT_MISTRAL_ENDPOINT={url} MISTRAL_API_KEY={SIM_KEY} uv run audio-translator",
        flush=True,
    )
    try:
        await asyncio.Event().wait()
    finally:
        await sim.stop()
