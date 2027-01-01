"""Test sets with real recordings for replay runs (PROJ-6, AK-35, AK-36).

``audio-translator replay prepare fleurs``: about 50 German sentences with English references
from FLEURS (Google, CC BY 4.0), a fixed selection at a pinned revision: the first 50
sentences (by file name in the archive) that also have an English reference. They are
joined into one recording with 2 s pauses (one line per sentence in the references).

``audio-translator replay prepare euclid``: the talk "Euclid - das neue Weltraumteleskop"
(37C3, media.ccc.de) and the English track of the interpreters, converted with ffmpeg.

Nothing of this is ever committed: the files go to ``data/datasets/`` (or ``--dir``).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import wave
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

import numpy as np

from audio_translator.audio import SAMPLE_RATE, AudioClip, read_wav, write_wav
from audio_translator.replay.runconfig import default_data_dir

EXIT_OK = 0
EXIT_FAILED = 1

FLEURS_REVISION = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
FLEURS_BASE = f"https://huggingface.co/datasets/google/fleurs/resolve/{FLEURS_REVISION}/data"
FLEURS_COUNT = 50
FLEURS_PAUSE_S = 2.0
FLEURS_DIR = "fleurs-de-en"

EUCLID_GUID = "a9f690f3-e01a-4644-aa15-4276da6879ff"
EUCLID_API = f"https://api.media.ccc.de/public/events/{EUCLID_GUID}"
EUCLID_PAGE = "https://media.ccc.de/v/37c3-12182-euclid_das_neue_weltraumteleskop"
EUCLID_DIR = "euclid-37c3"

USER_AGENT = "audio-translator-replay/0.1"
Opener = Callable[[str], IO[bytes]]


class DatasetError(Exception):
    """The test set cannot be prepared; the message says why and what to do."""


def _open_url(url: str) -> IO[bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(request, timeout=60)  # type: ignore[no-any-return]


def datasets_dir(override: Path | None = None) -> Path:
    return (override or default_data_dir() / "datasets").resolve()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def decode_wav(data: bytes) -> AudioClip:
    """A WAV file (PCM 8-32 bit or 32-bit float, any rate) as 16 kHz mono 16 bit."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise DatasetError("not a WAV file")
    pos = 12
    fmt: tuple[int, int, int, int] | None = None
    while pos + 8 <= len(data):
        cid = data[pos : pos + 4]
        size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        body = data[pos + 8 : pos + 8 + size]
        if cid == b"fmt ":
            tag, channels, rate = struct.unpack("<HHI", body[:8])
            bits = struct.unpack("<H", body[14:16])[0]
            if tag == 0xFFFE and len(body) >= 26:
                tag = struct.unpack("<H", body[24:26])[0]
            fmt = (tag, channels, rate, bits)
        elif cid == b"data" and fmt is not None:
            tag, channels, rate, bits = fmt
            if tag == 3 and bits == 32:
                samples = np.frombuffer(body[: len(body) - len(body) % 4], dtype="<f4")
                pcm = np.clip(np.round(samples * 32767), -32768, 32767).astype("<i2")
                buf = io.BytesIO()
                with wave.open(buf, "wb") as w:
                    w.setnchannels(channels)
                    w.setsampwidth(2)
                    w.setframerate(rate)
                    w.writeframes(pcm.tobytes())
                data = buf.getvalue()
            break
        pos += 8 + size + (size % 2)
    with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
        tmp.write(data)
        tmp.flush()
        return read_wav(Path(tmp.name))


# --- FLEURS ---------------------------------------------------------------------------------


@dataclass
class Sentence:
    id: str
    file: str
    text: str


def read_tsv(stream: IO[bytes]) -> list[Sentence]:
    text = io.TextIOWrapper(stream, encoding="utf-8")
    out = []
    for row in csv.reader(text, delimiter="\t", quoting=csv.QUOTE_NONE):
        if len(row) >= 3:
            out.append(Sentence(row[0], row[1], row[2]))
    return out


def _tar_members(stream: IO[bytes]) -> Iterator[tuple[str, bytes]]:
    with tarfile.open(fileobj=stream, mode="r|gz") as tar:
        for member in tar:
            if member.isfile():
                fh = tar.extractfile(member)
                if fh is not None:
                    yield Path(member.name).name, fh.read()


def prepare_fleurs(
    target: Path, opener: Opener = _open_url, say: Callable[[str], None] = print
) -> Path:
    folder = target / FLEURS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    say(f"FLEURS (Revision {FLEURS_REVISION[:10]}): lade die Satzlisten ...")
    with opener(f"{FLEURS_BASE}/de_de/test.tsv") as fh:
        german = read_tsv(fh)
    with opener(f"{FLEURS_BASE}/en_us/test.tsv") as fh:
        english = {s.id: s.text for s in read_tsv(fh)}
    by_file = {s.file: s for s in german if s.id in english}
    if not by_file:
        raise DatasetError("the FLEURS lists have no German sentence with an English reference")
    say(f"FLEURS: lade die deutschen Aufnahmen, bis {FLEURS_COUNT} Sätze beisammen sind ...")
    chosen: list[tuple[Sentence, AudioClip]] = []
    ids: set[str] = set()
    with opener(f"{FLEURS_BASE}/de_de/audio/test.tar.gz") as fh:
        for name, data in _tar_members(fh):
            sentence = by_file.get(name)
            if sentence is None or sentence.id in ids:
                continue
            chosen.append((sentence, decode_wav(data)))
            ids.add(sentence.id)
            if len(chosen) >= FLEURS_COUNT:
                break
    if len(chosen) < FLEURS_COUNT:
        raise DatasetError(f"only {len(chosen)} of {FLEURS_COUNT} sentences found in the archive")
    pause = np.zeros(round(FLEURS_PAUSE_S * SAMPLE_RATE), dtype="<i2").tobytes()
    joined = bytearray(pause[: len(pause) // 2])
    manifest: list[dict[str, Any]] = []
    for sentence, clip in chosen:
        start = len(joined) / 2 / SAMPLE_RATE
        joined.extend(clip.samples.tobytes())
        manifest.append(
            {
                "id": sentence.id,
                "file": sentence.file,
                "start_s": round(start, 3),
                "duration_s": round(clip.duration_s, 3),
            }
        )
        joined.extend(pause)
    from array import array

    samples: array[int] = array("h")
    samples.frombytes(bytes(joined))
    write_wav(folder / "audio.wav", AudioClip(samples))
    (folder / "transcript.txt").write_text(
        "".join(" ".join(s.text.split()) + "\n" for s, _ in chosen), "utf-8"
    )
    (folder / "reference-en.txt").write_text(
        "".join(" ".join(english[s.id].split()) + "\n" for s, _ in chosen), "utf-8"
    )
    (folder / "testset.yaml").write_text(
        "# Generated by: audio-translator replay prepare fleurs (do not commit)\n"
        "name: fleurs-de-en\n"
        "recordings:\n"
        "  - name: fleurs-de-en\n"
        "    source_language: de\n"
        "    target_language: en\n"
        "    audio: audio.wav\n"
        "    references:\n"
        "      transcript: transcript.txt\n"
        "      translations:\n"
        "        en: reference-en.txt\n",
        "utf-8",
    )
    info = {
        "source": "FLEURS (google/fleurs), de_de and en_us test split",
        "revision": FLEURS_REVISION,
        "license": "CC BY 4.0",
        "selection": f"first {FLEURS_COUNT} German sentences (by file name in the archive) "
        "with an English reference",
        "pause_s": FLEURS_PAUSE_S,
        "sentences": manifest,
        "audio_sha256": sha256(folder / "audio.wav"),
    }
    (folder / "manifest.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n")
    check_fleurs(target)
    return folder


def check_fleurs(target: Path) -> list[str]:
    """Complete? Raises DatasetError with every problem; returns notes."""
    folder = target / FLEURS_DIR
    problems: list[str] = []
    manifest: dict[str, Any] = {}
    try:
        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    except (OSError, ValueError):
        problems.append("manifest.json missing or broken")
    for name in ("audio.wav", "transcript.txt", "reference-en.txt", "testset.yaml"):
        if not (folder / name).is_file():
            problems.append(f"{name} missing")
    if not problems:
        sentences = manifest.get("sentences") or []
        if len(sentences) != FLEURS_COUNT:
            problems.append(f"{len(sentences)} sentences instead of {FLEURS_COUNT}")
        for name in ("transcript.txt", "reference-en.txt"):
            lines = [x for x in (folder / name).read_text("utf-8").splitlines() if x.strip()]
            if len(lines) != len(sentences):
                problems.append(f"{name}: {len(lines)} lines for {len(sentences)} sentences")
        if sha256(folder / "audio.wav") != manifest.get("audio_sha256"):
            problems.append("audio.wav differs from the manifest (changed or incomplete)")
    if problems:
        raise DatasetError("; ".join(problems))
    return [f"{FLEURS_COUNT} sentences, {read_wav(folder / 'audio.wav').duration_s:.0f} s audio"]


# --- Euclid talk (37C3) ---------------------------------------------------------------------


def _ffmpeg_to_wav(source: Path, target: Path) -> None:
    with source.open("rb") as fh:
        head = fh.read(12)
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        write_wav(target, decode_wav(source.read_bytes()))
        return
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise DatasetError(
            "ffmpeg is needed to convert the mp3 recordings (macOS: brew install ffmpeg)"
        )
    result = subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(source), "-ac", "1", "-ar", "16000",
         "-sample_fmt", "s16", str(target)],
        capture_output=True,
        text=True,
        check=False,
    )  # fmt: skip
    if result.returncode != 0:
        raise DatasetError(f"ffmpeg failed: {result.stderr.strip()[:300]}")


def _pick(recordings: list[dict[str, Any]], language: str, folders: tuple[str, ...]) -> str:
    for folder in folders:
        for rec in recordings:
            if rec.get("language") == language and rec.get("folder") == folder:
                return str(rec["recording_url"])
    raise DatasetError(f"media.ccc.de lists no {language} audio recording ({', '.join(folders)})")


def _download(opener: Opener, url: str, target: Path, say: Callable[[str], None]) -> None:
    tmp = target.with_name(target.name + ".part")
    with opener(url) as src, tmp.open("wb") as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    os.replace(tmp, target)
    say(f"  {target.name}: {target.stat().st_size / 1e6:.1f} MB")


def prepare_euclid(
    target: Path, opener: Opener = _open_url, say: Callable[[str], None] = print
) -> Path:
    folder = target / EUCLID_DIR
    folder.mkdir(parents=True, exist_ok=True)
    say("Euclid-Vortrag (37C3): frage media.ccc.de nach den Aufnahmen ...")
    with opener(EUCLID_API) as fh:
        event = json.loads(fh.read().decode("utf-8"))
    recordings = event.get("recordings") or []
    german_url = _pick(recordings, "deu", ("mp3", "opus"))
    english_url = _pick(recordings, "eng", ("mp3-translated", "opus-translation"))
    raw = folder / "raw"
    raw.mkdir(exist_ok=True)
    german_raw = raw / Path(german_url).name
    english_raw = raw / Path(english_url).name
    say("Lade die deutsche Spur und die englische Spur der Dolmetscher ...")
    _download(opener, german_url, german_raw, say)
    _download(opener, english_url, english_raw, say)
    say("Wandle nach WAV (16 kHz, mono) ...")
    _ffmpeg_to_wav(german_raw, folder / "audio-de.wav")
    _ffmpeg_to_wav(english_raw, folder / "interpreters-en.wav")
    (folder / "testset.yaml").write_text(
        "# Generated by: audio-translator replay prepare euclid (do not commit)\n"
        "name: euclid-37c3\n"
        "recordings:\n"
        "  - name: euclid-37c3\n"
        "    source_language: de\n"
        "    target_language: en\n"
        "    audio: audio-de.wav\n",
        "utf-8",
    )
    info = {
        "title": event.get("title"),
        "page": EUCLID_PAGE,
        "api": EUCLID_API,
        "german": german_url,
        "english_interpreters": english_url,
        "duration_s": event.get("duration"),
        "license": "internal test only, no redistribution (see replay/datasets/README.md)",
        "files": {name: sha256(folder / name) for name in ("audio-de.wav", "interpreters-en.wav")},
    }
    (folder / "manifest.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n")
    check_euclid(target)
    return folder


def check_euclid(target: Path) -> list[str]:
    folder = target / EUCLID_DIR
    problems = []
    try:
        manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    except (OSError, ValueError):
        raise DatasetError("manifest.json missing or broken") from None
    for name, digest in (manifest.get("files") or {}).items():
        path = folder / name
        if not path.is_file():
            problems.append(f"{name} missing")
        elif sha256(path) != digest:
            problems.append(f"{name} differs from the manifest")
    if not (folder / "testset.yaml").is_file():
        problems.append("testset.yaml missing")
    if problems:
        raise DatasetError("; ".join(problems))
    with wave.open(str(folder / "audio-de.wav"), "rb") as w:
        minutes = w.getnframes() / w.getframerate() / 60
    return [f"talk {minutes:.1f} min, English interpreter track included"]


def main(name: str, folder: Path | None, *, check_only: bool = False) -> int:
    target = datasets_dir(folder)
    try:
        if check_only:
            notes = check_fleurs(target) if name == "fleurs" else check_euclid(target)
            where = target / (FLEURS_DIR if name == "fleurs" else EUCLID_DIR)
        else:
            prepare = prepare_fleurs if name == "fleurs" else prepare_euclid
            where = prepare(target)
            notes = check_fleurs(target) if name == "fleurs" else check_euclid(target)
    except DatasetError as exc:
        print(f"Testsatz {name}: nicht vollständig: {exc}", file=sys.stderr)
        return EXIT_FAILED
    except OSError as exc:
        print(f"Testsatz {name}: Download oder Schreiben fehlgeschlagen: {exc}", file=sys.stderr)
        return EXIT_FAILED
    print(f"Testsatz {name}: vollständig ({'; '.join(notes)}). Ordner: {where}")
    return EXIT_OK
