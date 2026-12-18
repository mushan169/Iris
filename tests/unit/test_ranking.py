"""Exact top-k using known unit vectors. No weights or model runtime required."""

import math
import sys
from dataclasses import replace
from random import Random
from uuid import UUID

import pytest

from iris.ai.ranking import rank
from iris.domain.embeddings import Embedding, ModelInfo
from iris.domain.library import LibraryError

MODEL = ModelInfo(
    provider="test", checkpoint="shapes", revision="r1", weights_sha256="1" * 64,
    preprocessing_signature="test", dimension=2,
)
QUERY = Embedding.from_values(MODEL, "text", (1, 0))


def test_normalized_scores_and_uuid_ties_at_cutoff() -> None:
    candidates = [
        (UUID(int=i), Embedding.from_values(MODEL, "image", values))
        for i, values in enumerate([(-3, 4), (0, 2), (5, 0), (3, 4), (30, 40), (300, 400)])
    ]
    hits = rank(QUERY, candidates, 99)
    assert [h.asset_id.int for h in hits] == [2, 3, 4, 5, 1, 0]
    assert [h.score for h in hits] == pytest.approx([1, 0.6, 0.6, 0.6, 0, -0.6])
    assert rank(QUERY, candidates[::-1], 3) == hits[:3]
    assert rank(QUERY, [], 1) == ()


def test_exact_top_k_matches_exhaustive_search_without_optional_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rng = Random(303)
    model = replace(MODEL, dimension=32)
    query = Embedding.from_values(model, "image", [rng.random() for _ in range(32)])
    candidates = [
        (UUID(int=i), Embedding.from_values(model, "image", [rng.uniform(-1, 1) for _ in range(32)]))
        for i in range(1025)
    ]
    expected = sorted(
        ((key, math.sumprod(v.values, query.values)) for key, v in candidates),
        key=lambda item: -item[1],
    )[:31]
    for force_fallback in (False, True):
        if force_fallback:
            monkeypatch.setitem(sys.modules, "numpy", None)
        hits = rank(query, candidates, 31)
        assert [h.asset_id for h in hits] == [key for key, _ in expected]
        assert [h.score for h in hits] == pytest.approx([score for _, score in expected], abs=1e-12)


@pytest.mark.parametrize("k", [0, -1, True, 2.5, None])
def test_invalid_result_count(k: object) -> None:
    with pytest.raises(ValueError):
        rank(QUERY, [], k)


def test_rejects_text_candidates_and_other_spaces_of_same_size() -> None:
    for candidate in [QUERY, Embedding(replace(MODEL, revision="r2"), "image", QUERY.data)]:
        with pytest.raises(LibraryError):
            rank(QUERY, [(UUID(int=1), candidate)], 1)
