"""Against the real Mistral service at the EU address (PROJ-6, AK-40).

Marked ``cloud``: not part of the standard run; needs MISTRAL_API_KEY and costs a few cents.
    MISTRAL_API_KEY=... uv run pytest -m cloud
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from audio_translator.engines.base import EngineContext
from audio_translator.engines.check import check_engines
from audio_translator.engines.mistral.recognition import make_mistral_recognition
from audio_translator.engines.mistral.synthesis import make_mistral_synthesis
from audio_translator.engines.mistral.translation import make_mistral_translation
from audio_translator.logs import SessionLog

pytestmark = pytest.mark.cloud
REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def real_service(monkeypatch: pytest.MonkeyPatch) -> None:
    if not os.environ.get("MISTRAL_API_KEY"):
        pytest.skip("MISTRAL_API_KEY not set")
    monkeypatch.delenv("AT_MISTRAL_ENDPOINT", raising=False)


def ctx(stage: str) -> EngineContext:
    return EngineContext(
        stage=stage, base_dir=REPO, seed=1, source_language="de", target_language="en",
        stage_timeout_s=4.0, now=time.monotonic, log=SessionLog(),
    )  # fmt: skip


async def test_start_check_of_all_services() -> None:
    stages = {
        "recognition": make_mistral_recognition({}, ctx("recognition")),
        "translation": make_mistral_translation({}, ctx("translation")),
        "synthesis": make_mistral_synthesis({}, ctx("synthesis")),
    }
    result = await check_engines(stages)
    for engine in stages.values():
        await engine.aclose()  # type: ignore[attr-defined]
    assert result.ok, result.as_list()


async def test_translation_and_speech() -> None:
    tr = make_mistral_translation({}, ctx("translation"))
    text = await tr.translate("Was ist eigentlich dunkle Materie?", "de", "en")
    await tr.aclose()
    assert "dark matter" in text.lower()
    tts = make_mistral_synthesis({}, ctx("synthesis"))
    clip = await tts.synthesize(text, "en")
    await tts.aclose()
    assert clip.duration_s > 0.5
