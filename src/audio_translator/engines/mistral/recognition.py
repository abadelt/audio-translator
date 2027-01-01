"""Mistral live recognition (PROJ-6): Voxtral Realtime over one WebSocket connection.

* The audio is sent in real time in pieces of ``chunk_ms`` (``input_audio.append``).
* Text arrives in pieces (``transcription.text.delta``); a word is final when the next piece
  starts with a space, after ``transcription.flush_done`` or after a short silence.
* Mistral gives no word times (AK-7): a word ends roughly ``latency_s`` before it arrives.
  That estimate is laid onto the speech runs of the VAD (:class:`SpeechTimeline`), so the
  first word after a pause starts where the speech starts and the last word before a pause
  ends where the speech ends.
* When the VAD sees a pause, ``input_audio.flush_now`` asks for the last words at once; the
  Segmentation waits for them before it cuts (``settled_until_s``).
* A dropped or ended connection is rebuilt; the audio since the last final word is sent
  again and a repeated first word is dropped, so no word is lost or translated twice (AK-23).
* A connection that is open but dead (internet gone behind the router, nothing is closed) is
  found by a heartbeat (WebSocket ping), even when no Segment is under way (AK-22).
* A connection that is open but gives no text while the VAD hears speech counts as failed
  after the stage timeout ("no text from recognition"): it is rebuilt, and the stage fails
  until text comes again (AK-21). Silence or applause without speech does not count (EC-1).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import aiohttp
from pydantic import BaseModel, ConfigDict, Field

from audio_translator.audio import SAMPLE_RATE, AudioFrame
from audio_translator.costs import PRICE_RECOGNITION_EUR_PER_MIN, CostMeter
from audio_translator.engines.base import EngineContext, RecognizedWord, SpeechSpan
from audio_translator.engines.cascade import record_stage_time
from audio_translator.engines.mistral.common import (
    CONNECT_TIMEOUT_S,
    HttpClient,
    MistralError,
    api_key,
    budget_reached,
    check_endpoint,
    classify,
    connection_error,
    missing_key,
    problem,
    ws_url,
)
from audio_translator.logs import SessionLog
from audio_translator.segmentation import ends_with_punctuation

STAGE = "recognition"
PATH = "/v1/audio/transcriptions/realtime"
DEFAULT_MODEL = "voxtral-mini-transcribe-realtime-3-1"
BYTES_PER_S = 2 * SAMPLE_RATE
NO_TEXT = "no text from recognition"


class MistralRecognitionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(default=DEFAULT_MODEL, min_length=1)
    target_streaming_delay_ms: int = Field(default=240, ge=0, le=5000)
    """Delay Mistral may use for better text (measured: 240 ms → a word after ~0.7 s)."""
    latency_s: float = Field(default=0.5, ge=0, le=5)
    """Estimated time from the end of a word until its text arrives (for word times)."""
    chunk_ms: float = Field(default=100, gt=0, le=1000)
    flush_after_ms: float = Field(default=160, ge=20)
    """Silence (VAD) after which the last words are requested at once (``flush_now``)."""
    word_idle_s: float = Field(default=0.8, gt=0)
    """A word without a following piece of text is final after this long."""
    reconnect_grace_s: float = Field(default=2.0, ge=0)
    """The stage counts as failing only when the connection is down this long."""
    resend_max_s: float = Field(default=5.0, ge=0, le=30)
    """After a reconnect, at most this much audio is sent again (from the last final word)."""
    finish_wait_s: float = Field(default=3.0, ge=0)
    heartbeat_s: float = Field(default=5.0, ge=0)
    """Ping interval on a quiet connection; no answer within half of it: connection dead
    (0: off)."""
    no_text_after_s: float | None = Field(default=None, gt=0)
    """Speech (VAD) without any text for this long: the recognition counts as failed
    (default: the stage timeout of the Session)."""
    no_text_min_speech_s: float = Field(default=1.5, ge=0)
    """... but only after at least this much speech (a cough gives no text)."""
    price_eur_per_minute: float = Field(default=PRICE_RECOGNITION_EUR_PER_MIN, ge=0)


@dataclass
class _Run:
    start: float
    end: float


class SpeechTimeline:
    """Speech runs seen by the VAD (input time axis), to place words without times (AK-7)."""

    MERGE_GAP_S = 0.05

    def __init__(self) -> None:
        self.runs: deque[_Run] = deque()

    def add(self, start: float, end: float) -> None:
        if self.runs and start <= self.runs[-1].end + self.MERGE_GAP_S:
            self.runs[-1].end = max(self.runs[-1].end, end)
            return
        self.runs.append(_Run(start, end))

    def prune(self, before: float) -> None:
        while len(self.runs) > 1 and self.runs[0].end < before:
            self.runs.popleft()

    def last_end(self) -> float | None:
        return self.runs[-1].end if self.runs else None

    def place(self, est_start: float, est_end: float, prev_end: float) -> tuple[float, float]:
        """Start and end of a word: the estimate laid onto the speech runs."""
        free = [r for r in self.runs if r.end > prev_end + 0.01]
        if not free:
            start = max(prev_end, est_start)
            return start, max(est_end, start + 0.05)
        run = free[0]
        for r in free:
            if r.start <= est_end:
                run = r
        if est_end > run.end:
            end = run.end  # the estimate lies in the pause after this run
        elif est_end < run.start:
            end = min(run.start + 0.3, run.end)
        else:
            end = est_end
        # the first word of a run starts with it
        start = run.start if prev_end < run.start - 0.01 else min(max(est_start, prev_end), end)
        start = max(start, prev_end)
        end = max(end, start)
        return start, end


@dataclass
class _Partial:
    text: str
    first_at: float
    last_at: float
    sent_s: float


def _norm(text: str) -> str:
    return text.strip(".,;:!?\"'()…-\u2013").casefold()


class MistralRecognition:
    def __init__(self, cfg: MistralRecognitionConfig, ctx: EngineContext) -> None:
        self.cfg = cfg
        self._language = ctx.source_language
        self._now: Callable[[], float] = ctx.now
        self._log: SessionLog = ctx.log
        self._costs: CostMeter | None = ctx.costs
        if self._costs is not None:
            self._costs.register(STAGE)
        self._http = HttpClient()
        self._chunk_bytes = max(2, round(cfg.chunk_ms / 1000 * SAMPLE_RATE)) * 2
        self.timeline = SpeechTimeline()
        self._history: deque[tuple[float, bytes]] = deque()
        """(start, samples) of recent frames, to send again after a reconnect."""
        self._history_keep_s = cfg.resend_max_s + 2.0
        self._pending = bytearray()
        self._pending_end = 0.0
        self._outbox: deque[tuple[str, Any]] = deque()
        self._wake: asyncio.Event | None = None
        """Created in the running event loop on the first frame."""
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._ready_conn = False
        self._supervisor: asyncio.Task[None] | None = None
        self._closed = False
        self._down_since: float | None = None
        self._reason = "no connection"
        self._sent_s = 0.0
        self._input_end_s = 0.0
        self._partial: _Partial | None = None
        self._ready: list[RecognizedWord] = []
        self._last_end = -1.0
        """End of the last final word (-1: none yet, so the first word starts with its run)."""
        self._last_text = ""
        self._dedupe = False
        self._settled = 0.0
        self._flush_pos: float | None = None
        self._speech_since_flush = False
        self._done: asyncio.Event | None = None
        self.connections = 0
        """Connections opened so far (tests: reconnects)."""
        self._no_text_after_s = cfg.no_text_after_s or ctx.stage_timeout_s
        self._unanswered_since: float | None = None
        """Wall time of the first speech sent on this connection since the last text."""
        self._unanswered_s = 0.0
        """Speech (seconds) sent since the last text."""
        self._mute = False
        """Speech got no text in time: failing until text comes again."""
        self._closing: set[asyncio.Task[Any]] = set()

    # --- contract ---------------------------------------------------------------------------

    @property
    def settled_until_s(self) -> float:
        if not self._ready_conn:
            return math.inf  # nothing will come: never hold a cut back
        return self._settled

    def observe_speech(self, frame: AudioFrame, speech: SpeechSpan | None) -> None:
        if speech is not None:
            self.timeline.add(speech.start_s, speech.end_s)
            self._speech_since_flush = True
            if self._ready_conn:
                if self._unanswered_since is None:
                    self._unanswered_since = self._now()
                self._unanswered_s += max(speech.end_s - speech.start_s, 0.0)
            return
        last = self.timeline.last_end()
        if last is None or not self._speech_since_flush or not self._ready_conn:
            return
        if frame.end_s - last >= self.cfg.flush_after_ms / 1000 - 1e-9:
            self._speech_since_flush = False
            self._flush_pos = last
            self._queue_pending()
            self._outbox.append(("flush", last))
            self._kick()

    async def feed(self, frame: AudioFrame) -> list[RecognizedWord]:
        self._start()
        self._input_end_s = frame.end_s
        data = frame.samples.tobytes()
        self._history.append((frame.start_s, data))
        while self._history and self._history[0][0] < frame.start_s - self._history_keep_s:
            self._history.popleft()
        if self._costs is not None and not self._costs.allow():
            self._reason = "budget cap reached"
            if self._ws is not None:
                await self._drop_connection()
            words = self._drain()
            if words:
                return words
            raise budget_reached()
        if self._ready_conn:
            self._pending.extend(data)
            self._pending_end = frame.end_s
            if len(self._pending) >= self._chunk_bytes:
                self._queue_pending()
                self._kick()
        self._idle_finalize()
        words = self._drain()
        if words:
            return words
        self._check_text()
        if self._mute:
            raise MistralError(NO_TEXT, kind="unreachable", retryable=True)
        if self._down_since is not None and (
            self._now() - self._down_since > self.cfg.reconnect_grace_s
        ):
            raise MistralError(self._reason, kind="unreachable")
        return words

    async def finish(self, end_s: float) -> list[RecognizedWord]:
        """End of input: the last words (waits for ``transcription.done``)."""
        self._input_end_s = end_s
        if self._ready_conn and self._done is not None:
            self._queue_pending()
            self._outbox.append(("end", None))
            self._kick()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._done.wait(), self.cfg.finish_wait_s)
        if self._partial is not None:
            self._finalize()
        words = self._drain()
        await self.aclose()
        return words

    def _check_text(self) -> None:
        """Speech went out but no text came back in time: the connection is dropped and
        rebuilt, and the stage fails until text comes again (AK-21)."""
        since = self._unanswered_since
        if since is None or not self._ready_conn:
            return
        if self._unanswered_s < self.cfg.no_text_min_speech_s:
            return
        if self._now() - since < self._no_text_after_s:
            return
        self._log.warning(
            "mistral recognition gives no text",
            reason=NO_TEXT,
            speech_s=round(self._unanswered_s, 2),
            waited_s=round(self._now() - since, 2),
        )
        self._mute = True
        self._reset_unanswered()
        self._reason = NO_TEXT
        ws = self._ws
        if ws is not None:  # in the background: a dead connection may take a while to close
            task = asyncio.create_task(ws.close(), name="mistral-recognition-close")
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    def _reset_unanswered(self) -> None:
        self._unanswered_since = None
        self._unanswered_s = 0.0

    # --- connection -------------------------------------------------------------------------

    def _start(self) -> None:
        if self._supervisor is None and not self._closed:
            self._wake = asyncio.Event()
            self._done = asyncio.Event()
            self._down_since = self._now()
            self._supervisor = asyncio.create_task(self._supervise(), name="mistral-recognition")

    def _kick(self) -> None:
        if self._wake is not None:
            self._wake.set()

    def _queue_pending(self) -> None:
        if self._pending:
            self._outbox.append(("audio", (self._pending_end, bytes(self._pending))))
            self._pending = bytearray()

    def _url(self) -> str:
        return ws_url(PATH) + "?" + urlencode({"model": self.cfg.model})

    async def _connect(self) -> aiohttp.ClientWebSocketResponse:
        key = api_key()
        if key is None:
            raise missing_key()
        try:
            # aiohttp has no read timeout for the handshake: a service that accepts the
            # connection but never answers must count as "unreachable" (AK-17).
            ws = await asyncio.wait_for(
                self._http.session().ws_connect(
                    self._url(),
                    headers=self._http.headers(key),
                    heartbeat=self.cfg.heartbeat_s or None,
                    autoping=True,
                    max_msg_size=0,
                    timeout=aiohttp.ClientWSTimeout(ws_receive=None, ws_close=2.0),
                ),
                CONNECT_TIMEOUT_S,
            )
        except aiohttp.WSServerHandshakeError as exc:
            if exc.status == 403:
                raise MistralError(
                    "model not available",
                    kind="setup",
                    status=403,
                    detail=f"model '{self.cfg.model}' or no access with this key",
                ) from None
            raise classify(exc.status, exc.message) from None
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            raise connection_error(exc) from None
        try:
            first = await asyncio.wait_for(ws.receive(), CONNECT_TIMEOUT_S)
            event = self._parse(first)
            if event is None or event.get("type") != "session.created":
                raise self._event_error(event) if event else connection_error(OSError())
            await ws.send_str(
                json.dumps(
                    {
                        "type": "session.update",
                        "session": {
                            "audio_format": {"encoding": "pcm_s16le", "sample_rate": SAMPLE_RATE},
                            "language": self._language,
                            "target_streaming_delay_ms": self.cfg.target_streaming_delay_ms,
                        },
                    }
                )
            )
        except (aiohttp.ClientError, OSError, TimeoutError) as exc:
            # No first answer in time or the connection broke: not reachable (AK-17).
            with contextlib.suppress(Exception):
                await ws.close()
            raise connection_error(exc) from None
        except BaseException:
            with contextlib.suppress(Exception):
                await ws.close()
            raise
        return ws

    def _parse(self, msg: aiohttp.WSMessage) -> dict[str, Any] | None:
        if msg.type != aiohttp.WSMsgType.TEXT:
            return None
        try:
            data = json.loads(msg.data)
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    def _event_error(self, event: dict[str, Any]) -> MistralError:
        err = event.get("error")
        message = ""
        code: Any = None
        if isinstance(err, dict):
            message = str(err.get("message") or "")
            code = err.get("code")
        status = code if isinstance(code, int) and 400 <= code < 600 else 500
        return classify(status, {"message": message, "code": str(code or "")})

    async def _supervise(self) -> None:
        backoff = 0.5
        while not self._closed:
            if self._costs is not None and not self._costs.allow():
                self._mark_down("budget cap reached")
                await asyncio.sleep(0.5)
                continue
            try:
                ws = await self._connect()
            except MistralError as exc:
                self._mark_down(exc.cause)
                if exc.kind == "setup":
                    self._log.warning("mistral recognition not available", reason=exc.cause)
                await asyncio.sleep(backoff if exc.kind != "setup" else 5.0)
                backoff = min(backoff * 2, 5.0)
                continue
            self.connections += 1
            opened = self._now()
            self._ws = ws
            try:
                await self._serve(ws)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._log.warning(
                    "mistral recognition connection failed", reason=f"{type(exc).__name__}: {exc}"
                )
            finally:
                self._ws = None
                if isinstance(ws.exception(), aiohttp.ServerTimeoutError) and not self._mute:
                    # no answer to the heartbeat: the connection is dead (AK-22)
                    self._log.warning("mistral recognition connection dead (no answer to ping)")
                    self._reason = "no connection"
                with contextlib.suppress(Exception):
                    await ws.close()
                if not self._closed:
                    self._mark_down(self._reason if self._reason else "connection lost")
            lasted = self._now() - opened
            if self._closed:
                return
            if lasted > 5.0:
                backoff = 0.5
                continue  # e.g. the service ended the connection after its maximum duration
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 5.0)

    def _mark_down(self, reason: str) -> None:
        if self._ready_conn:
            self._log.warning("mistral recognition disconnected", reason=reason)
        self._ready_conn = False
        self._reason = reason
        if self._down_since is None:
            self._down_since = self._now()
        self._partial = None  # sent again from the last final word after the reconnect
        self._pending = bytearray()
        self._outbox.clear()
        self._flush_pos = None

    async def _serve(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        was_down = self._down_since is not None and self.connections > 1
        self._reason = NO_TEXT if self._mute else "connection lost"
        self._reset_unanswered()
        self._outbox.clear()
        self._pending = bytearray()
        # audio since the last final word, at most resend_max_s, goes again (AK-23)
        resend_from = max(self._last_end, self._input_end_s - self.cfg.resend_max_s)
        resend = bytearray()
        resend_end = resend_from
        for start, data in self._history:
            end = start + len(data) / BYTES_PER_S
            if end <= resend_from:
                continue
            skip = max(0, round((resend_from - start) * SAMPLE_RATE)) * 2
            resend.extend(data[skip:])
            resend_end = end
        if resend:
            self._outbox.append(("audio", (resend_end, bytes(resend))))
        self._dedupe = bool(resend) and self._last_text != ""
        self._ready_conn = True
        self._down_since = None
        self._settled = max(self._last_end, 0.0)
        if was_down:
            self._log.info(
                "mistral recognition reconnected", resent_s=round(len(resend) / BYTES_PER_S, 2)
            )
        sender = asyncio.create_task(self._send_loop(ws), name="mistral-recognition-send")
        try:
            async for msg in ws:
                if msg.type in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.ERROR,
                ):
                    break
                event = self._parse(msg)
                if event is not None:
                    self._on_event(event)
                if sender.done():
                    break
        finally:
            sender.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await sender
        if sender.done() and not sender.cancelled() and sender.exception() is not None:
            self._reason = "no connection"

    async def _send_loop(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        assert self._wake is not None
        while True:
            while self._outbox:
                kind, value = self._outbox.popleft()
                if kind == "audio":
                    end, data = value
                    await self._send_audio(ws, data)
                    self._sent_s = max(self._sent_s, end)
                elif kind == "flush":
                    await ws.send_str('{"type":"input_audio.flush_now"}')
                elif kind == "end":
                    await ws.send_str('{"type":"input_audio.end"}')
            self._wake.clear()
            await self._wake.wait()

    async def _send_audio(self, ws: aiohttp.ClientWebSocketResponse, data: bytes) -> None:
        import base64

        for i in range(0, len(data), self._chunk_bytes * 10):
            piece = data[i : i + self._chunk_bytes * 10]
            await ws.send_str(
                json.dumps(
                    {"type": "input_audio.append", "audio": base64.b64encode(piece).decode()}
                )
            )
            if self._costs is not None:
                seconds = len(piece) / BYTES_PER_S
                self._costs.add(
                    STAGE, seconds / 60 * self.cfg.price_eur_per_minute, audio_s=seconds
                )

    async def _drop_connection(self) -> None:
        ws = self._ws
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()

    # --- text to words ----------------------------------------------------------------------

    def _on_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "transcription.text.delta":
            self._on_delta(str(event.get("text") or ""))
        elif kind == "transcription.flush_done":
            if self._partial is not None:
                # the last word before the pause ends where the speech before it ended
                self._finalize(end_hint=self._flush_pos)
            if self._flush_pos is not None:
                self._settled = max(self._settled, self._flush_pos)
                self._flush_pos = None
        elif kind == "transcription.done":
            if self._partial is not None:
                self._finalize()
            if self._done is not None:
                self._done.set()
        elif kind == "error":
            error = self._event_error(event)
            self._reason = error.cause
            self._log.warning("mistral recognition error", reason=str(error))

    def _on_delta(self, text: str) -> None:
        if not text:
            return
        self._reset_unanswered()
        if self._mute:
            self._mute = False
            self._log.info("mistral recognition gives text again")
        now = self._now()
        if text[0].isspace() and self._partial is not None:
            self._finalize()
        piece = text.strip() if self._partial is None else text.rstrip()
        if not piece.strip():
            return
        if self._partial is None:
            self._partial = _Partial(piece.strip(), now, now, self._sent_s)
        else:
            self._partial.text += piece
            self._partial.last_at = now
            self._partial.sent_s = self._sent_s

    def _idle_finalize(self) -> None:
        p = self._partial
        if p is None:
            return
        idle = 0.3 if ends_with_punctuation(p.text) else self.cfg.word_idle_s
        if self._now() - p.last_at >= idle:
            self._finalize()

    def _finalize(self, end_hint: float | None = None) -> None:
        p = self._partial
        self._partial = None
        if p is None or not p.text.strip():
            return
        text = " ".join(p.text.split())
        if self._dedupe:
            self._dedupe = False
            if _norm(text) == _norm(self._last_text):
                return  # the resent audio repeated the last word (AK-23)
        est_end = min(p.last_at - self.cfg.latency_s, p.sent_s - 0.05)
        if end_hint is not None:
            est_end = max(est_end, end_hint - 0.02)
        est_start = min(p.first_at - self.cfg.latency_s - 0.15, est_end)
        start, end = self.timeline.place(est_start, est_end, self._last_end)
        parts = text.split()
        step = (end - start) / len(parts)
        for i, word in enumerate(parts):  # a piece with several words: times shared out
            self._ready.append(RecognizedWord(word, start + i * step, start + (i + 1) * step))
        self._last_end = end
        self._last_text = text
        record_stage_time(STAGE, max(p.last_at - end, 0.0))
        self.timeline.prune(end - 30.0)

    def _drain(self) -> list[RecognizedWord]:
        words, self._ready = self._ready, []
        return words

    # --- start check and end ----------------------------------------------------------------

    async def check(self) -> None:
        """Open the connection once (AK-15): key and model at the EU address."""
        try:
            ws = await self._connect()
        except MistralError as exc:
            extra = f"Model '{self.cfg.model}'." if exc.cause == "model not available" else ""
            raise problem(STAGE, exc, extra) from None
        with contextlib.suppress(Exception):
            await ws.close()

    async def aclose(self) -> None:
        self._closed = True
        self._ready_conn = False
        task, self._supervisor = self._supervisor, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        await self._drop_connection()
        for pending in list(self._closing):
            pending.cancel()
        await self._http.aclose()


def make_mistral_recognition(options: dict[str, Any], ctx: EngineContext) -> MistralRecognition:
    cfg = MistralRecognitionConfig.model_validate(options)
    check_endpoint()
    return MistralRecognition(cfg, ctx)
