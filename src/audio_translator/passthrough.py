"""Passthrough of a Language Channel: notice tones, original audio at reduced level, periods.

While a Language Channel is in Passthrough, Listeners hear the Speaker's original audio,
attenuated, instead of the translation (see GLOSSARY.md and PROJ-3).
"""

from __future__ import annotations

import math
from array import array
from dataclasses import dataclass, field
from typing import Any, Literal

from audio_translator.audio import SAMPLE_RATE, AudioClip

NoticeKind = Literal["interrupted", "back"]

NOTE_S = 0.18
GAP_S = 0.04
FADE_S = 0.015
NOTICE_VOLUME = 0.3
NOTICE_NOTES: dict[NoticeKind, tuple[float, float]] = {
    "interrupted": (1000.0, 750.0),  # falling: translation interrupted
    "back": (750.0, 1000.0),  # rising: translation back
}
INT16_MIN, INT16_MAX = -32768, 32767


def notice_tone(kind: NoticeKind) -> AudioClip:
    """Two short sine notes (falling or rising), clearly different from speech; 0.4 s."""
    samples: array[int] = array("h")
    note = round(NOTE_S * SAMPLE_RATE)
    fade = round(FADE_S * SAMPLE_RATE)
    amplitude = NOTICE_VOLUME * INT16_MAX
    for k, freq in enumerate(NOTICE_NOTES[kind]):
        if k:
            samples.extend(array("h", bytes(2 * round(GAP_S * SAMPLE_RATE))))
        for i in range(note):
            envelope = min(1.0, i / fade, (note - 1 - i) / fade)
            samples.append(
                round(amplitude * envelope * math.sin(2 * math.pi * freq * i / SAMPLE_RATE))
            )
    return AudioClip(samples)


def gain_from_db(db: float) -> float:
    return float(10 ** (db / 20))


def attenuate(samples: array[int], gain: float) -> array[int]:
    """Scale the original audio; ``gain`` ≤ 1, so it never gets louder (EC-6)."""
    return array("h", (round(s * gain) for s in samples))


def mix_into(base: array[int], overlay: array[int], offset: int) -> None:
    """Add ``overlay`` into ``base`` starting at ``offset`` (may be negative), clipped."""
    start = max(offset, 0)
    end = min(len(base), offset + len(overlay))
    for i in range(start, end):
        base[i] = max(INT16_MIN, min(INT16_MAX, base[i] + overlay[i - offset]))


@dataclass
class PassthroughPeriod:
    """One period in which a Language Channel played the original instead of a translation."""

    channel: str
    start_s: float
    stage: str
    reason: str
    segment: int | None = None
    """The Segment whose failure started the period (None for an event)."""
    automatic_return: bool = True
    end_s: float | None = None
    more_reasons: list[tuple[str, str]] = field(default_factory=list)
    resume_from_s: float = 0.0
    """Only Segments starting at or after this count for the return (PROJ-5, AK-55)."""

    @property
    def duration_s(self) -> float:
        return 0.0 if self.end_s is None else max(self.end_s - self.start_s, 0.0)

    def reasons(self) -> list[tuple[str, str]]:
        return [(self.stage, self.reason), *self.more_reasons]

    def add_reason(self, stage: str, reason: str) -> bool:
        """Record another reason for this period (once); True if it was new."""
        if (stage, reason) in self.reasons():
            return False
        self.more_reasons.append((stage, reason))
        return True

    def marker(self) -> str:
        """Marker line for the translation file (AK-19)."""
        end = f"{self.end_s:.1f}" if self.end_s is not None else ""
        why = "; ".join(f"{stage}: {reason}" for stage, reason in self.reasons())
        return f"[Passthrough {self.start_s:.1f}\N{EN DASH}{end} s: {why}]"

    def as_record(self) -> dict[str, Any]:
        return {
            "start_s": round(self.start_s, 3),
            "end_s": None if self.end_s is None else round(self.end_s, 3),
            "duration_s": None if self.end_s is None else round(self.duration_s, 3),
            "stage": self.stage,
            "reason": self.reason,
            "segment": self.segment,
            "automatic_return": self.automatic_return,
            "more_reasons": [{"stage": s, "reason": r} for s, r in self.more_reasons],
        }
