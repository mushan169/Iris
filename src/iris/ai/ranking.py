"""Exact inner-product search over a filtered snapshot of unit vectors."""

import math
from collections.abc import Iterable, Sequence
from heapq import nsmallest
from uuid import UUID

from iris.domain.embeddings import Embedding, SearchHit
from iris.domain.library import LibraryError

type Candidates = Sequence[tuple[UUID, Embedding]]


def _scores(reference: Embedding, candidates: Candidates) -> Iterable[float]:
    try:
        import numpy as np
    except ImportError:
        # A library with existing vectors can be searched without the AI extras.
        values = reference.values
        return (math.sumprod(values, vector.values) for _, vector in candidates)

    data = b"".join(vector.data for _, vector in candidates)
    matrix = np.frombuffer(data, dtype="<f4").reshape(len(candidates), reference.model.dimension)
    query = np.frombuffer(reference.data, dtype="<f4")
    return map(float, np.einsum("ij,j->i", matrix, query, dtype=np.float64))


def check_top_k(top_k: int) -> None:
    if type(top_k) is not int or top_k < 1:
        raise ValueError("返回数量必须是正整数。")


def rank(reference: Embedding, candidates: Candidates, top_k: int) -> tuple[SearchHit, ...]:
    check_top_k(top_k)
    if not candidates:
        return ()
    if any(v.model != reference.model or v.modality != "image" for _, v in candidates):
        raise LibraryError("候选图像向量与查询模型不匹配。")
    hits = (
        SearchHit(key, score)
        for (key, _), score in zip(candidates, _scores(reference, candidates), strict=True)
    )
    # Include the UUID in the heap key so ties at the cutoff are reproducible.
    return tuple(nsmallest(min(top_k, len(candidates)), hits, key=lambda h: (-h.score, h.asset_id)))
