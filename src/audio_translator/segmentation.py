"""Segmentation: cut the recognized words into Segments (clauses)."""

from __future__ import annotations

from audio_translator.engines.base import CutReason, RecognizedWord, SpeechSpan

PUNCTUATION = (".", ",", ";", ":", "?", "!")
_CLOSING = "\"')]\u00bb\u00ab\u201c\u201d\u2018\u2019\u201a\u201e"


def ends_with_punctuation(text: str) -> bool:
    return text.rstrip(_CLOSING).endswith(PUNCTUATION)


class Cut:
    """A finished Segment as seen by the Segmenter (no audio, no index yet)."""

    def __init__(self, words: list[RecognizedWord], reason: CutReason) -> None:
        self.words = words
        self.reason: CutReason = reason

    @property
    def start_s(self) -> float:
        return self.words[0].start_s

    @property
    def end_s(self) -> float:
        return self.words[-1].end_s


class Segmenter:
    """Cuts at punctuation (AK-7), at pauses (AK-8), forced after ``max_s`` at the next word
    boundary (AK-9); pieces shorter than ``min_s`` are merged with the following one (AK-10).
    """

    WAIT_FOR_RECOGNITION_S = 1.0
    """At a pause, wait at most this much longer for words the recognition still owes."""

    def __init__(self, pause_s: float, max_s: float, min_s: float) -> None:
        self.pause_s = pause_s
        self.max_s = max_s
        self.min_s = min_s
        self._words: list[RecognizedWord] = []
        self._last_speech_end = 0.0

    @property
    def pending(self) -> list[RecognizedWord]:
        return list(self._words)

    def _try_cut(self, reason: CutReason) -> Cut | None:
        if not self._words:
            return None
        if reason not in ("end_of_input", "language_switch"):
            duration = self._words[-1].end_s - self._words[0].start_s
            if duration < self.min_s:
                return None  # too short: merge with what follows
        cut = Cut(self._words, reason)
        self._words = []
        return cut

    def on_frame(
        self,
        frame_end_s: float,
        speech: SpeechSpan | None,
        words: list[RecognizedWord],
        recognized_until_s: float | None = None,
    ) -> list[Cut]:
        """Process one input frame: its VAD result and the words that became final.

        ``recognized_until_s``: the recognition has delivered every word up to here (PROJ-6).
        A pause cut waits until it covers the speech before the pause, at most
        ``WAIT_FOR_RECOGNITION_S``, so a sentence whose last words are still on their way is
        not cut in two. None (all fake engines): words are never late.
        """
        cuts: list[Cut] = []
        for word in words:
            self._words.append(word)
            reason: CutReason | None = None
            if ends_with_punctuation(word.text):
                reason = "punctuation"
            elif word.end_s - self._words[0].start_s >= self.max_s:
                reason = "max_length"
            if reason is not None and (cut := self._try_cut(reason)) is not None:
                cuts.append(cut)
        if self._words:
            silence_since = max(self._last_speech_end, self._words[-1].end_s)
            silence_until = speech.start_s if speech is not None else frame_end_s
            silence = silence_until - silence_since
            waiting = (
                recognized_until_s is not None
                and recognized_until_s < self._last_speech_end - 1e-6
                and silence < self.pause_s + self.WAIT_FOR_RECOGNITION_S
            )
            if silence >= self.pause_s - 1e-9 and not waiting:
                cut = self._try_cut("pause")
                if cut is not None:
                    cuts.append(cut)
        if speech is not None:
            self._last_speech_end = max(self._last_speech_end, speech.end_s)
        return cuts

    def flush(self) -> list[Cut]:
        """Close the started Segment now: the Source Language was switched (PROJ-5, AK-31)."""
        cut = self._try_cut("language_switch")
        return [cut] if cut is not None else []

    def finish(self, words: list[RecognizedWord]) -> list[Cut]:
        """End of input: take the last words and close the started Segment (EC-2)."""
        cuts = []
        for word in words:
            self._words.append(word)
            if ends_with_punctuation(word.text) and (cut := self._try_cut("punctuation")):
                cuts.append(cut)
        if (cut := self._try_cut("end_of_input")) is not None:
            cuts.append(cut)
        return cuts
