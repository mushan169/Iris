"""Binary relevance at fixed cutoffs. Evaluate one query at a time, then macro-average."""

import math
from collections.abc import Iterable, Sequence
from statistics import fmean

CUTOFFS = (1, 5, 10)


def hit_ranks(
    order: Sequence[str], relevant: Sequence[str], *, exclude: str | None = None,
) -> tuple[int, list[int]]:
    positives = set(relevant) - {exclude}
    if not positives or len(order) != len(set(order)) or exclude in order:
        raise ValueError("需至少一个正例，结果不能重复或包含参考图。")
    return len(positives), [i for i, code in enumerate(order, 1) if code in positives]


def summarize(samples: Sequence[tuple[int, list[int]]]) -> dict[str, float]:
    if not samples:
        raise ValueError("没有可评估的查询。")
    scores = {}
    for k in CUTOFFS:
        recall, ap, ndcg = [], [], []
        for total, ranks in samples:
            hits = [rank for rank in ranks if rank <= k]
            possible = min(total, k)
            recall.append(len(hits) / total)
            ap.append(sum(n / rank for n, rank in enumerate(hits, 1)) / possible)
            ideal = sum(1 / math.log2(rank + 1) for rank in range(1, possible + 1))
            ndcg.append(sum(1 / math.log2(rank + 1) for rank in hits) / ideal)
        scores[f"recall@{k}"] = round(fmean(recall), 6)
        scores[f"map@{k}"] = round(fmean(ap), 6)
        scores[f"ndcg@{k}"] = round(fmean(ndcg), 6)
    return scores


def latency_ms(values: Iterable[float]) -> dict[str, float]:
    """Wall-clock milliseconds, nearest rank, no interpolation."""
    times = sorted(values)
    if not times or any(t < 0 or not math.isfinite(t) for t in times):
        raise ValueError("延迟样本必须非空且为有限非负值。")
    return {f"p{p}": round(times[math.ceil(len(times) * p / 100) - 1], 3) for p in (50, 95)}
