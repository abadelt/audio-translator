"""Translation quality: BLEU and chrF (always), COMET (optional).

BLEU and chrF are computed per recording on document level (the whole translation against
the whole reference), so where the pipeline cuts its Segments does not change the score
(AK-17). The total is the corpus over all recordings with a reference.

COMET needs sentence pairs: the translation is aligned to the reference sentences by word
matching, the source is the reference transcript (not the recognized text, AK-19).
"""

from __future__ import annotations

import difflib
import importlib
import itertools
from collections.abc import Callable, Sequence
from typing import Any, Protocol

import sacrebleu

COMET_MODEL = "Unbabel/wmt22-comet-da"


def normalize(text: str) -> str:
    return " ".join(text.split())


def bleu(hypotheses: Sequence[str], references: Sequence[str]) -> float:
    """Corpus BLEU, one document per recording."""
    hyps = [normalize(h) for h in hypotheses]
    refs = [normalize(r) for r in references]
    return round(float(sacrebleu.corpus_bleu(hyps, [refs]).score), 2)


def chrf(hypotheses: Sequence[str], references: Sequence[str]) -> float:
    hyps = [normalize(h) for h in hypotheses]
    refs = [normalize(r) for r in references]
    return round(float(sacrebleu.corpus_chrf(hyps, [refs]).score), 2)


def align_to_references(hypothesis: str, references: Sequence[str]) -> list[str]:
    """Split ``hypothesis`` into one piece per reference sentence (word alignment).

    Each reference sentence boundary is mapped to a position in the hypothesis through the
    longest matching word blocks; between blocks the position is interpolated.
    """
    hyp = hypothesis.split()
    ref_sentences = [r.split() for r in references]
    ref = [w for s in ref_sentences for w in s]
    if not ref_sentences:
        return []
    matcher = difflib.SequenceMatcher(
        None, [w.casefold() for w in hyp], [w.casefold() for w in ref], autojunk=False
    )
    anchors: list[tuple[int, int]] = [(0, 0)]  # (ref position, hyp position)
    for a, b, size in matcher.get_matching_blocks():
        if size:
            anchors.append((b, a))
            anchors.append((b + size, a + size))
    anchors.append((len(ref), len(hyp)))

    def to_hyp(pos: int) -> int:
        for (r0, h0), (r1, h1) in itertools.pairwise(anchors):
            if r0 <= pos <= r1:
                if r1 == r0:
                    return h0
                return round(h0 + (pos - r0) * (h1 - h0) / (r1 - r0))
        return len(hyp)

    pieces: list[str] = []
    start_ref = 0
    start_hyp = 0
    for sentence in ref_sentences:
        end_ref = start_ref + len(sentence)
        end_hyp = max(start_hyp, min(to_hyp(end_ref), len(hyp)))
        pieces.append(" ".join(hyp[start_hyp:end_hyp]))
        start_ref, start_hyp = end_ref, end_hyp
    if start_hyp < len(hyp):
        pieces[-1] = normalize(pieces[-1] + " " + " ".join(hyp[start_hyp:]))
    return pieces


class CometScorer(Protocol):
    def score(self, triples: Sequence[tuple[str, str, str]]) -> list[float]:
        """Score (source, translation, reference) triples; one score per triple."""
        ...


class _CometModel:
    def __init__(self, model: Any) -> None:
        self._model = model

    def score(self, triples: Sequence[tuple[str, str, str]]) -> list[float]:
        data = [{"src": s, "mt": m, "ref": r} for s, m, r in triples]
        out = self._model.predict(data, batch_size=16, gpus=0, progress_bar=False)
        return [float(x) for x in out.scores]


def load_comet_model() -> CometScorer:
    """Download (if needed) and load ``Unbabel/wmt22-comet-da``. Raises on any problem."""
    try:
        comet = importlib.import_module("comet")
    except ImportError as exc:
        raise RuntimeError(
            "COMET is not installed (optional extra): uv sync --extra comet"
        ) from exc
    path = comet.download_model(COMET_MODEL)
    return _CometModel(comet.load_from_checkpoint(path))


COMET_LOADER: Callable[[], CometScorer] = load_comet_model
"""Replaceable in tests (no 2 GB model download)."""


def comet_scores(
    scorer: CometScorer,
    items: Sequence[tuple[list[str], str, list[str]]],
) -> tuple[list[float], float]:
    """COMET for several recordings: (source sentences, translation, reference sentences).

    Returns the mean per recording and the mean over all sentence pairs.
    """
    triples: list[tuple[str, str, str]] = []
    bounds: list[tuple[int, int]] = []
    for sources, hypothesis, refs in items:
        pieces = align_to_references(hypothesis, refs)
        start = len(triples)
        triples.extend(zip(sources, pieces, refs, strict=True))
        bounds.append((start, len(triples)))
    scores = scorer.score(triples) if triples else []
    per = [round(sum(scores[a:b]) / (b - a), 4) if b > a else 0.0 for a, b in bounds]
    total = round(sum(scores) / len(scores), 4) if scores else 0.0
    return per, total
