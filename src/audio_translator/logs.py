"""Structured (JSON) logs with Session, Language Channel and Segment."""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LOGGER_NAME = "audio_translator.session"

# Secrets that never appear in a log line, whatever logged them (PROJ-6, AK-11)
SECRET_VARIABLES = ("MISTRAL_API_KEY",)
REDACTED = "***"


def redact(text: str) -> str:
    """Replace the value of every secret variable in text."""
    for name in SECRET_VARIABLES:
        value = os.environ.get(name, "")
        if len(value) >= 4 and value in text:
            text = text.replace(value, REDACTED)
    return text


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "msg": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            entry.update(fields)
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return redact(json.dumps(entry, ensure_ascii=False))


def configure_logging(level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level.upper())
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(JsonFormatter())
    logger.addHandler(stream)
    return logger


def add_file_handler(logger: logging.Logger, path: Path) -> logging.Handler:
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    return handler


class SessionLog:
    """Logger bound to a Session (and optionally a Language Channel)."""

    def __init__(
        self,
        logger: logging.Logger | None = None,
        *,
        session: str | None = None,
        channel: str | None = None,
        now: Callable[[], float] | None = None,
    ) -> None:
        self.logger = logger or logging.getLogger(LOGGER_NAME)
        self.session = session
        self.channel = channel
        self._now = now

    def bind(
        self,
        *,
        session: str | None = None,
        channel: str | None = None,
        now: Callable[[], float] | None = None,
    ) -> None:
        if session is not None:
            self.session = session
        if channel is not None:
            self.channel = channel
        if now is not None:
            self._now = now

    def _emit(self, level: int, msg: str, fields: dict[str, Any]) -> None:
        base: dict[str, Any] = {}
        if self.session is not None:
            base["session"] = self.session
        if self.channel is not None:
            base["channel"] = self.channel
        if self._now is not None:
            base["t"] = round(self._now(), 3)
        base.update({k: v for k, v in fields.items() if v is not None})
        self.logger.log(level, msg, extra={"fields": base})

    def debug(self, msg: str, **fields: Any) -> None:
        self._emit(logging.DEBUG, msg, fields)

    def info(self, msg: str, **fields: Any) -> None:
        self._emit(logging.INFO, msg, fields)

    def warning(self, msg: str, **fields: Any) -> None:
        self._emit(logging.WARNING, msg, fields)

    def error(self, msg: str, **fields: Any) -> None:
        self._emit(logging.ERROR, msg, fields)
