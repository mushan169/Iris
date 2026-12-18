"""The M3-05 dataset and metric rules are fixed independently of model performance."""

import hashlib
import json
import math
from dataclasses import asdict
from itertools import product

import pytest

from experiments.model_benchmark.audit import check_mode
from experiments.model_benchmark.metrics import hit_ranks, latency_ms, summarize
from experiments.model_benchmark.scenes import FINGERPRINT, VERSION, queries, render, scenes


def test_fixed_dataset_and_label_fingerprint() -> None:
    cases = scenes()
    assert len(cases) == len({case.code for case in cases}) == 216
    digest = hashlib.sha256(VERSION.encode())
    pixels = set()
    for scene in cases:
        with render(scene) as image:
            assert image.mode == "RGB" and image.size == (320, 320)
            data = image.tobytes()
        pixels.add(hashlib.sha256(data).digest())
        digest.update(scene.code.encode())
        digest.update(data)
    assert len(pixels) == len(cases)
    for query in queries():
        digest.update(json.dumps(asdict(query), sort_keys=True).encode())
    assert digest.hexdigest() == FINGERPRINT


def test_fixed_relevance_includes_positives_and_hard_negatives() -> None:
    prompts = queries()
    assert len(prompts) == len({q.key for q in prompts}) == 66
    assert len({q.zh for q in prompts}) == len({q.en for q in prompts}) == 66
    scenes_by_code = {s.code: s for s in scenes()}
    assert sum(q.reference is not None for q in prompts) == 54
    for q in prompts:
        positives = [scenes_by_code[code] for code in q.relevant]
        assert all(s.subject == q.subject for s in positives)
        if q.reference is not None:
            assert q.reference in q.relevant
            ref = scenes_by_code[q.reference]
            assert {s.variant for s in positives} == set(range(4))
            assert all((s.light, s.position) == (ref.light, ref.position) for s in positives)
            assert any(
                s.subject == ref.subject and s.light == ref.light and s.position != ref.position
                and s.code not in q.relevant for s in scenes_by_code.values()
            )
        else:
            assert len(positives) == 18
            assert len({s.variant // 2 for s in positives}) == 1
            assert {(s.light, s.position) for s in positives} == set(product(range(3), repeat=2))


def test_rank_metrics_macro_average_and_reference_exclusion() -> None:
    first = hit_ranks(["b", "x", "c"], ["a", "b", "c"], exclude="a")
    assert first == (2, [1, 3])
    scores = summarize([first, hit_ranks(["x", "y"], ["a"])])
    assert scores["recall@1"] == 0.25
    assert scores["map@1"] == scores["ndcg@1"] == 0.5
    assert scores["recall@5"] == scores["recall@10"] == 0.5
    assert scores["map@5"] == pytest.approx((1 + 2 / 3) / 4, abs=1e-6)
    assert scores["ndcg@5"] == pytest.approx(1.5 / (1 + 1 / math.log2(3)) / 2, abs=1e-6)
    assert summarize([(18, list(range(1, 11)))])["map@10"] == 1.0


def test_no_artificially_inflated_metrics() -> None:
    with pytest.raises(ValueError):
        hit_ranks(["a", "a"], ["a"])
    with pytest.raises(ValueError):
        hit_ranks(["a", "b"], ["a", "b"], exclude="b")
    with pytest.raises(ValueError):
        hit_ranks(["a"], ["b"], exclude="b")
    with pytest.raises(ValueError):
        summarize([])


def test_latency_nearest_rank() -> None:
    assert latency_ms(range(20, 0, -1)) == {"p50": 10, "p95": 19}
    for bad in ([], [-1], [float("nan")], [float("inf")]):
        with pytest.raises(ValueError):
            latency_ms(bad)


def test_audit_checks_positions_and_recomputes_quality_and_percentiles() -> None:
    trace = {q.key: [3, [2], 10.0, 5.0] for q in queries() if q.reference is not None}
    mode = {
        "queries": len(trace), "trace": trace, "mean": summarize([(3, [2])]),
        "reopen_search_ms": {"p50": 10.0, "p95": 10.0}, "repeat_ms": {"p50": 5.0, "p95": 5.0},
    }
    check_mode(mode, image=True)
    trace["scene-000"][1] = [1, 1]
    with pytest.raises(ValueError, match="名次"):
        check_mode(mode, image=True)
    trace["scene-000"][1] = [1]
    with pytest.raises(ValueError, match="指标"):
        check_mode(mode, image=True)
    trace["scene-000"][1] = [2]
    mode["repeat_ms"]["p95"] = 100.0
    with pytest.raises(ValueError, match="P95"):
        check_mode(mode, image=True)
