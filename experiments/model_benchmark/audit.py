"""Recompute summary metrics and latency percentiles from saved per-query traces."""

import argparse
import json
import math
from pathlib import Path

from .metrics import CUTOFFS, summarize
from .scenes import FINGERPRINT, VERSION, queries, scenes


def check_mode(mode: dict, *, image: bool) -> None:
    trace = mode["trace"]
    expected = {
        q.key: len(q.relevant) - int(image) for q in queries() if not image or q.reference is not None
    }
    if mode["queries"] != len(expected) or trace.keys() != expected.keys():
        raise ValueError("查询编号或数量不符。")
    samples = []
    for key, (total, hits, cold, hot) in trace.items():
        if total != expected[key] or len(hits) > total or sorted(set(hits)) != hits:
            raise ValueError(f"{key} 的正例数量或名次不符。")
        if not all(type(i) is int and 1 <= i <= max(CUTOFFS) for i in hits):
            raise ValueError(f"{key} 有越界名次。")
        if not all(math.isfinite(t) and t >= 0 for t in (cold, hot)):
            raise ValueError(f"{key} 延迟样本无效。")
        samples.append((total, hits))
    if summarize(samples) != mode["mean"]:
        raise ValueError("汇总检索指标与逐条名次不一致。")
    for column, field in ((2, "reopen_search_ms"), (3, "repeat_ms")):
        times = sorted(row[column] for row in trace.values())
        for p in (50, 95):
            value = times[math.ceil(len(times) * p / 100) - 1]
            if not math.isclose(mode[field][f"p{p}"], value, rel_tol=0, abs_tol=0.000501):
                raise ValueError(f"{field} P{p} 与逐条计时不一致。")


def audit(report: dict) -> int:
    if (report["dataset"], report["sha256"], report["images"]) != (VERSION, FINGERPRINT, len(scenes())):
        raise ValueError("固定测试集标识、摘要或数量不符。")
    catalog = report["models"]
    if len(catalog) != 2 or len({m["model_id"] for m in catalog}) != 2:
        raise ValueError("请检查两个模型的标识。")
    check_mode(report["keyword"], image=False)
    count = report["keyword"]["queries"]
    for entry in catalog:
        modes = entry["retrieval"]
        if set(modes) != {"zh", "en", "image", "tag_zh", "tag_en"}:
            raise ValueError("检索模式不符。")
        for name, mode in modes.items():
            check_mode(mode, image=name == "image")
            count += mode["queries"]
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+", type=Path)
    for path in parser.parse_args().files:
        saved = json.loads(path.read_text(encoding="utf-8"))
        print(f"{saved['device']} 已核对 {audit(saved)} 组查询。")
