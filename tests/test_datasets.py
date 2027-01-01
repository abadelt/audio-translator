"""Preparing the test sets FLEURS and Euclid (PROJ-6, AK-35, AK-36).

The standard run serves the downloads from memory; the real downloads are marked ``slow``.
"""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path
from typing import IO

import numpy as np
import pytest

from audio_translator.audio import SAMPLE_RATE, AudioClip, write_wav
from audio_translator.replay import datasets
from audio_translator.replay.datasets import (
    EUCLID_API,
    FLEURS_BASE,
    FLEURS_COUNT,
    DatasetError,
    check_euclid,
    check_fleurs,
    prepare_euclid,
    prepare_fleurs,
)

REPO = Path(__file__).resolve().parents[1]


def wav_bytes(seconds: float, freq: float, tmp: Path) -> bytes:
    from array import array

    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    pcm = (np.sin(2 * np.pi * freq * t) * 8000).astype("<i2")
    path = tmp / f"tone-{freq}.wav"
    write_wav(path, AudioClip(array("h", pcm.tobytes())))
    return path.read_bytes()


def fleurs_files(tmp: Path, count: int = 60) -> dict[str, bytes]:
    de_rows, en_rows = [], []
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tar:
        for i in range(count):
            sid = str(1000 + i)
            name = f"{9000 + i}.wav"
            de_rows.append(f"{sid}\t{name}\tSatz Nummer {i}.\tsatz nummer {i}\t\t0\tFEMALE")
            if i != 3:  # one German sentence without an English reference is left out
                en_rows.append(f"{sid}\ten-{i}.wav\tSentence number {i}.\t\t\t0\tMALE")
            data = wav_bytes(0.5, 200 + i, tmp)
            member = tarfile.TarInfo(f"test/{name}")
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    return {
        f"{FLEURS_BASE}/de_de/test.tsv": ("\n".join(de_rows) + "\n").encode(),
        f"{FLEURS_BASE}/en_us/test.tsv": ("\n".join(en_rows) + "\n").encode(),
        f"{FLEURS_BASE}/de_de/audio/test.tar.gz": tar_buf.getvalue(),
    }


def opener_for(files: dict[str, bytes], seen: list[str] | None = None):  # type: ignore[no-untyped-def]
    def opener(url: str) -> IO[bytes]:
        if seen is not None:
            seen.append(url)
        if url not in files:
            raise OSError(f"404 {url}")
        return io.BytesIO(files[url])

    return opener


def test_fleurs_fixed_selection_with_references(tmp_path: Path) -> None:
    files = fleurs_files(tmp_path)
    seen: list[str] = []
    folder = prepare_fleurs(tmp_path / "a", opener_for(files, seen), say=lambda _m: None)
    assert all(
        url.startswith("https://huggingface.co/datasets/google/fleurs/resolve/") for url in seen
    )
    transcript = (folder / "transcript.txt").read_text().splitlines()
    reference = (folder / "reference-en.txt").read_text().splitlines()
    assert len(transcript) == len(reference) == FLEURS_COUNT == 50
    assert transcript[3] == "Satz Nummer 4."  # sentence 3 has no English reference
    assert reference[3] == "Sentence number 4."
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["revision"] == datasets.FLEURS_REVISION
    assert len(manifest["sentences"]) == 50
    assert (folder / "testset.yaml").is_file()
    assert check_fleurs(tmp_path / "a")
    # the same selection again (repeatable)
    again = prepare_fleurs(tmp_path / "b", opener_for(files), say=lambda _m: None)
    assert (again / "transcript.txt").read_text() == (folder / "transcript.txt").read_text()
    assert (again / "manifest.json").read_text() == (folder / "manifest.json").read_text()


def test_fleurs_check_finds_missing_and_changed_files(tmp_path: Path) -> None:
    prepare_fleurs(tmp_path, opener_for(fleurs_files(tmp_path)), say=lambda _m: None)
    folder = tmp_path / datasets.FLEURS_DIR
    with (folder / "audio.wav").open("ab") as fh:
        fh.write(b"\0\0")
    (folder / "reference-en.txt").unlink()
    with pytest.raises(DatasetError) as info:
        check_fleurs(tmp_path)
    assert "reference-en.txt missing" in str(info.value)


def test_fleurs_too_few_sentences(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="only"):
        prepare_fleurs(tmp_path, opener_for(fleurs_files(tmp_path, count=20)), say=lambda _m: None)


def euclid_files(tmp: Path) -> dict[str, bytes]:
    de_url = "https://cdn.media.ccc.de/congress/2023/mp3/37c3-12182-deu-Euclid.mp3"
    en_url = "https://cdn.media.ccc.de/congress/2023/mp3/37c3-12182-eng-Euclid.mp3"
    event = {
        "title": "Euclid - das neue Weltraumteleskop",
        "duration": 2400,
        "recordings": [
            {"language": "deu", "folder": "h264-hd", "recording_url": "https://x/video.mp4"},
            {"language": "deu", "folder": "mp3", "recording_url": de_url},
            {"language": "eng", "folder": "mp3-translated", "recording_url": en_url},
        ],
    }
    return {
        EUCLID_API: json.dumps(event).encode(),
        de_url: wav_bytes(2.0, 300, tmp),  # stand-in recordings (WAV needs no ffmpeg)
        en_url: wav_bytes(2.0, 400, tmp),
    }


def test_euclid_talk_and_interpreter_track(tmp_path: Path) -> None:
    folder = prepare_euclid(tmp_path, opener_for(euclid_files(tmp_path)), say=lambda _m: None)
    assert (folder / "audio-de.wav").is_file()
    assert (folder / "interpreters-en.wav").is_file()
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["page"].startswith("https://media.ccc.de/v/37c3-12182")
    assert "37c3-12182-eng" in manifest["english_interpreters"]
    assert check_euclid(tmp_path)
    (folder / "interpreters-en.wav").unlink()
    with pytest.raises(DatasetError, match=r"interpreters-en\.wav missing"):
        check_euclid(tmp_path)


def test_repository_has_only_link_source_and_license() -> None:
    readme = (REPO / "replay" / "datasets" / "README.md").read_text("utf-8")
    assert "huggingface.co/datasets/google/fleurs" in readme
    assert "media.ccc.de" in readme
    assert "CC BY 4.0" in readme
    tracked = [p for p in (REPO / "replay" / "datasets").rglob("*") if p.is_file()]
    assert not [p for p in tracked if p.suffix in (".wav", ".mp3", ".opus", ".flac")]


@pytest.mark.slow
def test_real_fleurs_download(tmp_path: Path) -> None:
    folder = prepare_fleurs(tmp_path)
    assert check_fleurs(tmp_path)
    assert len((folder / "transcript.txt").read_text().splitlines()) == FLEURS_COUNT


@pytest.mark.slow
def test_real_euclid_download(tmp_path: Path) -> None:
    prepare_euclid(tmp_path)
    assert check_euclid(tmp_path)
