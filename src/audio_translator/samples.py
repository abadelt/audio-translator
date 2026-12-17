"""Create synthetic sample input: a script with word timings and matching audio.

The audio is generated here (a buzzing tone per word, silence in between), so there are no
license questions. Regenerate the files in ``samples/`` with::

    uv run python -m audio_translator.samples samples
"""

from __future__ import annotations

import argparse
import math
from array import array
from pathlib import Path

from audio_translator.audio import SAMPLE_RATE, AudioClip, write_wav
from audio_translator.engines.base import RecognizedWord
from audio_translator.engines.script import dump_script

PAUSE_MARK = "|"
LONG_PAUSE_MARK = "||"

GERMAN = (
    "Guten Morgen, liebe Kolleginnen und Kollegen. "
    "Heute sprechen wir über das neue Projekt. "
    "Zuerst zeige ich den Plan | dann die Ergebnisse. "
    "Ja. Das ist wichtig. "
    "Wir haben in den letzten Wochen viel gelernt und wir wollen jetzt mit dem Team "
    "gemeinsam den nächsten Schritt machen. || "
    "Ein Punkt ist klar: wir brauchen Zeit; das Team auch. "
    "Gibt es Fragen? Sehr gut! Vielen Dank für Ihre Aufmerksamkeit."
)

ENGLISH = (
    # GERMAN translated word by word with samples/wordlist-de-en.yaml
    "good morning, dear colleagues and colleagues. "
    "today speak we about the new project. "
    "first show I the plan | then the results. "
    "yes. the is important. "
    "we have in the last weeks much learned and we want now with the team "
    "together the next step make. || "
    "one point is clear: we need time; the team too. "
    "are there questions? very good! many thanks for your attention."
)


def timed_words(
    text: str,
    *,
    start_s: float = 0.5,
    s_per_char: float = 0.07,
    word_base_s: float = 0.1,
    gap_s: float = 0.1,
    clause_gap_s: float = 0.3,
    sentence_gap_s: float = 0.7,
    pause_s: float = 0.6,
    long_pause_s: float = 2.0,
) -> list[RecognizedWord]:
    """Give every word a time span; punctuation, ``|`` and ``||`` add pauses."""
    words: list[RecognizedWord] = []
    t = start_s
    for token in text.split():
        if token == PAUSE_MARK:
            t += pause_s - gap_s
            continue
        if token == LONG_PAUSE_MARK:
            t += long_pause_s
            continue
        letters = sum(ch.isalnum() for ch in token)
        duration = word_base_s + s_per_char * letters
        words.append(RecognizedWord(token, round(t, 3), round(t + duration, 3)))
        t += duration
        if token.endswith((".", "?", "!")):
            t += sentence_gap_s
        elif token.endswith((",", ";", ":")):
            t += clause_gap_s
        else:
            t += gap_s
    return words


def render_words(words: list[RecognizedWord], total_s: float) -> AudioClip:
    """Buzzing tone during each word, silence in between."""
    total = round(total_s * SAMPLE_RATE)
    samples = array("h", bytes(2 * total))
    fade = round(0.008 * SAMPLE_RATE)
    for k, word in enumerate(words):
        a = round(word.start_s * SAMPLE_RATE)
        b = min(round(word.end_s * SAMPLE_RATE), total)
        base = 120.0 + 15.0 * (k % 5)
        for i in range(a, b):
            n = i - a
            env = min(1.0, n / fade, (b - 1 - i) / fade) if fade else 1.0
            t = n / SAMPLE_RATE
            value = (
                0.6 * math.sin(2 * math.pi * base * t)
                + 0.3 * math.sin(2 * math.pi * 2 * base * t)
                + 0.1 * math.sin(2 * math.pi * 3 * base * t)
            )
            samples[i] = int(0.3 * 32767 * max(env, 0.05) * value)
    return AudioClip(samples)


def write_sample(
    folder: Path, text: str, language: str, s_per_char: float, tail_s: float = 1.0
) -> float:
    folder.mkdir(parents=True, exist_ok=True)
    words = timed_words(text, s_per_char=s_per_char)
    total_s = round(words[-1].end_s + tail_s, 2)
    (folder / "script.yaml").write_text(dump_script(words, language), encoding="utf-8")
    write_wav(folder / "audio.wav", render_words(words, total_s))
    return total_s


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="samples folder")
    args = parser.parse_args()
    # English is spoken a bit slower: its German translation is longer (more characters)
    samples = (("demo-de", GERMAN, "de", 0.07), ("demo-en", ENGLISH, "en", 0.085))
    for name, text, language, s_per_char in samples:
        seconds = write_sample(args.target / name, text, language, s_per_char)
        print(f"{name}: {seconds:.1f} s")


if __name__ == "__main__":
    main()
