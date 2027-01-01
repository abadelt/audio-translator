"""Records of a Session: transcript, translation, Lag record, session info (text files).

Every line is written and flushed immediately (AK-29); nothing is ever rewritten (AK-24).
"""

from __future__ import annotations

import contextlib
import csv
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from audio_translator.engines.base import Segment
from audio_translator.errors import ConfigError
from audio_translator.passthrough import PassthroughPeriod

LAG_COLUMNS = [
    "segment",
    "speaker_start_s",
    "speaker_end_s",
    "cut_reason",
    "output_start_s",
    "lag_start_s",
    "lag_end_s",
    "status",
    "failed_stage",
    "failed_reason",
]


def _fmt_time(seconds: float) -> str:
    minutes, sec = divmod(seconds, 60)
    return f"{int(minutes):02d}:{sec:06.3f}"


def _span(segment: Segment) -> str:
    return f"[{_fmt_time(segment.start_s)}-{_fmt_time(segment.end_s)}]"


def create_session_dir(base: Path, now: datetime | None = None) -> tuple[str, Path]:
    """Create a fresh, unique folder for one Session (AK-30)."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ConfigError("records.dir", f"cannot create {base}: {exc.strerror or exc}") from None
    if not os.access(base, os.W_OK | os.X_OK):
        raise ConfigError("records.dir", f"{base} is not writable")
    for n in range(1, 1000):
        session_id = stamp if n == 1 else f"{stamp}-{n}"
        path = base / session_id
        try:
            path.mkdir()
        except FileExistsError:
            continue
        except OSError as exc:
            raise ConfigError(
                "records.dir", f"cannot create {path}: {exc.strerror or exc}"
            ) from None
        return session_id, path
    raise ConfigError("records.dir", f"too many sessions started at {stamp}")


class SessionRecords:
    def __init__(
        self,
        session_id: str,
        path: Path,
        source_language: str,
        target_language: str,
        info: dict[str, Any],
    ) -> None:
        self.session_id = session_id
        self.path = path
        self.channel = target_language
        self.info: dict[str, Any] = {
            "session": session_id,
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "source_language": source_language,
            "target_language": target_language,
            "language_channel": target_language,
            **info,
            "status": "running",
        }
        self.transcript_path = path / "transcript.txt"
        self.translation_path = path / "translation.txt"
        self.lag_path = path / "lag.csv"
        self.info_path = path / "session.json"
        self.audio_path = path / f"output-{target_language}.wav"
        self._files: list[TextIO] = []
        self._transcript = self._open(self.transcript_path)
        self._translation = self._open(self.translation_path)
        self._lag_file = self._open(self.lag_path, newline="")
        self._lag = csv.writer(self._lag_file, lineterminator="\n")
        self._write_line(
            self._transcript,
            f"# Session {session_id} | transcript | Source Language {source_language}",
        )
        self._write_line(
            self._translation,
            f"# Session {session_id} | translation | Language Channel {target_language} "
            f"({source_language}->{target_language})",
        )
        self._lag.writerow(LAG_COLUMNS)
        self._lag_file.flush()
        self.ok = 0
        self.failed = 0
        self.passthrough = 0
        self.skipped = 0
        self.periods: list[PassthroughPeriod] = []
        self.switches: list[dict[str, Any]] = []
        """Source Language switches by the Operator (PROJ-5, AK-34)."""
        self.original: list[dict[str, float | None]] = []
        """Original audio because the Speaker speaks the Target Language (not Passthrough)."""
        self._held: list[str] = []
        """Translation lines of the open Passthrough period (written after its marker)."""
        self.write_info()

    def _open(self, path: Path, newline: str | None = None) -> TextIO:
        fh = path.open("a", encoding="utf-8", newline=newline)
        self._files.append(fh)
        return fh

    @staticmethod
    def _write_line(fh: TextIO, line: str) -> None:
        fh.write(line + "\n")
        fh.flush()

    def write_info(self, **updates: Any) -> None:
        self.info.update(updates)
        self.info.update(self._passthrough_info())
        tmp = self.info_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.info, indent=2, ensure_ascii=False) + "\n", "utf-8")
        os.replace(tmp, self.info_path)

    def write_transcript(self, segment: Segment) -> None:
        self._write_line(self._transcript, f"{segment.index:04d} {_span(segment)} {segment.text}")

    def write_spoken(self, segment: Segment, text: str | None, output_start_s: float) -> None:
        self._write_line(
            self._translation, f"{segment.index:04d} {_span(segment)} {text or ''}".rstrip()
        )
        self._lag.writerow(
            [
                segment.index,
                f"{segment.start_s:.3f}",
                f"{segment.end_s:.3f}",
                segment.cut_reason,
                f"{output_start_s:.3f}",
                f"{output_start_s - segment.start_s:.3f}",
                f"{output_start_s - segment.end_s:.3f}",
                "ok",
                "",
                "",
            ]
        )
        self._lag_file.flush()
        self.ok += 1

    def write_failed(self, segment: Segment, stage: str, reason: str) -> None:
        self._write_line(
            self._translation, f"{segment.index:04d} {_span(segment)} (failed: {stage}: {reason})"
        )
        self._lag.writerow(
            [
                segment.index,
                f"{segment.start_s:.3f}",
                f"{segment.end_s:.3f}",
                segment.cut_reason,
                "",
                "",
                "",
                "failed",
                stage,
                reason,
            ]
        )
        self._lag_file.flush()
        self.failed += 1

    def write_skipped(self, segment: Segment) -> None:
        """A Segment with nothing to say (only filler words, PROJ-6 EC-4): not a failure."""
        self._write_line(self._translation, f"{segment.index:04d} {_span(segment)} (skipped)")
        self._lag.writerow(
            [
                segment.index,
                f"{segment.start_s:.3f}",
                f"{segment.end_s:.3f}",
                segment.cut_reason,
                "",
                "",
                "",
                "skipped",
                "",
                "nothing to say",
            ]
        )
        self._lag_file.flush()
        self.skipped += 1

    def write_passthrough(self, segment: Segment, stage: str, reason: str) -> None:
        """A Segment of a Passthrough period: not spoken; stage and reason of the trigger."""
        line = f"{segment.index:04d} {_span(segment)} (passthrough)"
        if self.periods and self.periods[-1].end_s is None:
            self._held.append(line)
        else:
            self._write_line(self._translation, line)
        self._lag.writerow(
            [
                segment.index,
                f"{segment.start_s:.3f}",
                f"{segment.end_s:.3f}",
                segment.cut_reason,
                "",
                "",
                "",
                "passthrough",
                stage,
                reason,
            ]
        )
        self._lag_file.flush()
        self.passthrough += 1

    def start_period(self, period: PassthroughPeriod) -> None:
        self.periods.append(period)
        self.write_info()

    def update_period(self) -> None:
        self.write_info()

    def end_period(self, period: PassthroughPeriod, end_s: float) -> None:
        """Close the period: marker line, then the held lines of its Segments (AK-19)."""
        period.end_s = end_s
        self._write_line(self._translation, period.marker())
        for line in self._held:
            self._write_line(self._translation, line)
        self._held.clear()
        self.write_info()

    def source_switch(self, at_s: float, language: str, original: bool) -> None:
        """A Source Language switch: marker line and an entry in session.json (AK-34)."""
        what = "original audio" if original else "translation"
        self._write_line(self._translation, f"[Source Language {language} at {at_s:.1f} s: {what}]")
        self.switches.append({"at_s": round(at_s, 3), "language": language})
        self.write_info()

    def start_original(self, at_s: float) -> None:
        self.original.append({"start_s": round(at_s, 3), "end_s": None, "duration_s": None})
        self.write_info()

    def end_original(self, end_s: float) -> None:
        if self.original and self.original[-1]["end_s"] is None:
            entry = self.original[-1]
            start = entry["start_s"] or 0.0
            entry["end_s"] = round(max(end_s, start), 3)
            entry["duration_s"] = round(max(end_s - start, 0.0), 3)
            self.write_info()

    def _passthrough_info(self) -> dict[str, Any]:
        closed = [p for p in self.periods if p.end_s is not None]
        extra: dict[str, Any] = {}
        if self.switches:
            extra["source_language_switches"] = list(self.switches)
            extra["original_audio"] = {self.channel: list(self.original)}
        return {
            **extra,
            "passthrough": self.passthrough,
            "passthrough_periods": {self.channel: [p.as_record() for p in self.periods]},
            "passthrough_summary": {
                self.channel: {
                    "periods": len(self.periods),
                    "total_s": round(sum(p.duration_s for p in closed), 3),
                }
            },
        }

    def close(self) -> None:
        for fh in self._files:
            with contextlib.suppress(OSError):
                fh.close()
