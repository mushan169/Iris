"""Offline CUDA comparison on coast-v1. No library access or model downloads."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from typing import Callable

import torch
from PIL import Image

from iris.ai import loaded_encoder
from iris.ai.checkpoints import CHINESE_CLIP, CLIP, QWEN_VL
from iris.ai.clip import LocalClipEncoder
from iris.ai.qwen import LocalQwenEncoder

from .metrics import hit_ranks, latency_ms, summarize
from .scenes import VERSION, queries, render, scenes

@torch.inference_mode()
def compare(encode: Callable[[Image.Image | str], torch.Tensor]) -> dict:
    codes = [s.code for s in scenes()]
    vectors, image_times, text_times = [], [], []
    with render(scenes()[0]) as warmup:
        encode(warmup)
    encode("帆船")
    for scene in scenes():
        with render(scene) as sample:
            start = perf_counter()
            vectors.append(encode(sample))
            image_times.append((perf_counter() - start) * 1000)
    matrix = torch.stack(vectors)
    results = {"dataset": VERSION, "images": len(codes), "dimension": matrix.shape[1]}
    for mode in ("zh", "en", "image"):
        samples = []
        for query in queries():
            exclude = query.reference if mode == "image" else None
            if mode == "image":
                if not exclude:
                    continue
                vector = matrix[codes.index(exclude)]
            else:
                start = perf_counter()
                vector = encode(getattr(query, mode))
                text_times.append((perf_counter() - start) * 1000)
            scores = matrix @ vector
            if not torch.isfinite(scores).all() or abs(float(vector.norm()) - 1) > 1e-5:
                raise ValueError("异常向量或得分")
            order = [codes[i] for i in scores.argsort(descending=True, stable=True) if codes[i] != exclude]
            samples.append(hit_ranks(order[:10], query.relevant, exclude=exclude))
        results[mode] = {
            "queries": len(samples), "top1_hits": sum(1 in hits for _, hits in samples),
            **summarize(samples),
        }
    results.update(image_ms=latency_ms(image_times), text_ms=latency_ms(text_times),
                   peak_cuda_mib=round(torch.cuda.max_memory_allocated() / 2**20, 1))
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=("clip", "chinese", "qwen", "qwen-task"))
    name = parser.parse_args().model
    if name.startswith("qwen"):
        snapshot = QWEN_VL
        adapter = LocalQwenEncoder(Path("models"), device="cuda", instruct=name == "qwen-task")
    else:
        snapshot = CLIP if name == "clip" else CHINESE_CLIP
        adapter = LocalClipEncoder(snapshot, Path("models"), device="cuda")
    with loaded_encoder(adapter) as encoder:
        def encode(value: Image.Image | str) -> torch.Tensor:
            vectors = (encoder.encode_texts([value]) if isinstance(value, str)
                       else encoder.encode_images([value]))
            return torch.tensor(vectors[0].values)

        result = compare(encode)
    print(json.dumps(dict(model=name, revision=snapshot.revision, **result), indent=2))


if __name__ == "__main__":
    main()
