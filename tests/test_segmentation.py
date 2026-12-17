"""PROJ-1 Segmentation: AK-7 to AK-11, EC-6 (pure logic, frame by frame)."""

from __future__ import annotations

from audio_translator.engines.base import RecognizedWord, SpeechSpan
from audio_translator.segmentation import Cut, Segmenter

FRAME = 0.02


def segment(
    words: list[tuple[float, float, str]],
    *,
    pause_s: float = 0.4,
    max_s: float = 5.0,
    min_s: float = 0.5,
    tail_s: float = 1.0,
) -> list[Cut]:
    """Feed words like the fake recognition does (final at their end) with a script VAD."""
    seg = Segmenter(pause_s, max_s, min_s)
    rw = [RecognizedWord(t, s, e) for s, e, t in words]
    end = (rw[-1].end_s if rw else 0) + tail_s
    cuts: list[Cut] = []
    nxt = 0
    for k in range(round(end / FRAME)):
        a, b = k * FRAME, (k + 1) * FRAME
        overlap = [w for w in rw if w.start_s < b and w.end_s > a]
        span = (
            SpeechSpan(max(overlap[0].start_s, a), min(overlap[-1].end_s, b)) if overlap else None
        )
        final = []
        while nxt < len(rw) and rw[nxt].end_s <= b + 1e-9:
            final.append(rw[nxt])
            nxt += 1
        cuts += seg.on_frame(b, span, final)
    cuts += seg.finish([])
    return cuts


def texts(cuts: list[Cut]) -> list[str]:
    return [" ".join(w.text for w in c.words) for c in cuts]


def test_ak7_cuts_at_every_punctuation_mark() -> None:
    words = []
    t = 0.0
    for text in ["Eins,", "zwei.", "drei;", "vier:", "fünf?", "sechs!", "sieben"]:
        words.append((t, t + 0.6, text))
        t += 0.8  # 200 ms gap: no pause cut
    cuts = segment(words)
    assert texts(cuts) == ["Eins,", "zwei.", "drei;", "vier:", "fünf?", "sechs!", "sieben"]
    assert [c.reason for c in cuts[:6]] == ["punctuation"] * 6


def test_ak8_pause_of_400_ms_cuts_without_punctuation() -> None:
    words = [(0.0, 0.6, "eins"), (0.6 + 0.4, 1.6, "zwei"), (1.6 + 0.39, 2.6, "drei")]
    cuts = segment(words)
    assert texts(cuts) == ["eins", "zwei drei"]
    assert cuts[0].reason == "pause"
    assert cuts[0].end_s == 0.6


def test_ak8_pause_is_not_cut_while_next_word_is_still_spoken() -> None:
    # gap 0.2 s, next word long (2 s): no pause although 400 ms pass without a new final word
    cuts = segment([(0.0, 0.6, "eins"), (0.8, 2.8, "zweiiiiiii"), (2.9, 3.5, "drei")])
    assert texts(cuts) == ["eins zweiiiiiii drei"]


def test_ak9_forced_cut_after_5_seconds_at_next_word_boundary() -> None:
    words = []
    t = 0.0
    while t < 7.0:
        words.append((round(t, 3), round(t + 0.3, 3), "wort"))
        t += 0.35  # 50 ms gaps: uninterrupted speech
    cuts = segment(words)
    first = cuts[0]
    assert first.reason == "max_length"
    assert 5.0 <= first.end_s - first.start_s < 5.0 + 0.35
    assert sum(len(c.words) for c in cuts) == len(words)


def test_ak10_short_piece_is_merged_with_the_following_segment() -> None:
    cuts = segment([(0.0, 0.3, "Ja."), (1.0, 1.5, "Das"), (1.6, 2.2, "stimmt.")])
    assert texts(cuts) == ["Ja. Das stimmt."]


def test_ak10_short_piece_after_pause_is_merged_too() -> None:
    cuts = segment([(0.0, 0.3, "ja"), (1.0, 1.5, "das"), (1.6, 2.2, "stimmt.")])
    assert texts(cuts) == ["ja das stimmt."]


def test_ak11_changed_values_apply() -> None:
    words = [(0.0, 0.6, "eins"), (1.1, 1.7, "zwei"), (2.5, 3.1, "drei")]  # gaps 0.5 and 0.8
    assert texts(segment(words, pause_s=0.7)) == ["eins zwei", "drei"]
    long = [(i * 0.35, i * 0.35 + 0.3, "wort") for i in range(20)]
    cuts = segment(long, max_s=3.0)
    assert 3.0 <= cuts[0].end_s - cuts[0].start_s < 3.35
    assert texts(segment([(0.0, 0.8, "eins,"), (1.0, 2.0, "zwei.")], min_s=1.0)) == ["eins, zwei."]


def test_ec6_word_longer_than_5_seconds_is_never_split() -> None:
    cuts = segment([(0.0, 0.5, "ganz"), (0.6, 6.8, "laaaaaaaang"), (6.9, 7.4, "danach")])
    assert texts(cuts)[0] == "ganz laaaaaaaang"
    assert cuts[0].reason == "max_length"
    assert cuts[0].end_s == 6.8


def test_end_of_input_closes_the_started_segment() -> None:
    seg = Segmenter(0.4, 5.0, 0.5)
    w = RecognizedWord("halb", 0.0, 0.2)
    assert seg.on_frame(0.2, SpeechSpan(0.0, 0.2), [w]) == []
    cuts = seg.finish([])
    assert texts(cuts) == ["halb"]
    assert cuts[0].reason == "end_of_input"
