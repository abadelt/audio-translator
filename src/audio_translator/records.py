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
        self.write_info()
        self.ok = 0
        self.failed = 0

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

    def close(self) -> None:
        for fh in self._files:
            with contextlib.suppress(OSError):
                fh.close()
