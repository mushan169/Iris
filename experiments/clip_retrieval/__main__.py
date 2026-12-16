"""M3-01 only: probe the local runtime and compare two pinned checkpoints."""

import argparse
import gc
import json
import os
import platform
import sys
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import TYPE_CHECKING

from .checkpoints import CHINESE_CLIP, CLIP, Checkpoint
from .samples import samples, summarize

if TYPE_CHECKING:
    from torch import Tensor


def probe(requested: str) -> dict[str, object]:
    import torch

    available = torch.cuda.is_available()
    if requested == "cuda" and not available:
        raise RuntimeError("CUDA 不可用。可用 --device cpu 独立检查 CPU。")
    device = "cuda" if available and requested != "cpu" else "cpu"
    with torch.inference_mode():
        matrix = torch.arange(16, device=device, dtype=torch.float32).reshape(4, 4)
        if not torch.equal(matrix @ torch.eye(4, device=device), matrix):
            raise RuntimeError("设备矩阵运算校验失败。")
    info = {
        "python": platform.python_version(), "platform": platform.system(),
        "torch": torch.__version__, "cuda_build": torch.version.cuda,
        "cuda_available": available, "device": device,
        "transformers": version("transformers"), "numpy": version("numpy"),
        "pillow": version("pillow"),
    }
    if device == "cuda":
        properties = torch.cuda.get_device_properties(0)
        info.update(
            gpu=properties.name, capability=torch.cuda.get_device_capability(0),
            total_mib=round(properties.total_memory / 2**20),
        )
    return info


def _unit(features: "Tensor", rows: int) -> "Tensor":
    import torch

    if features.ndim != 2 or features.shape[0] != rows or features.shape[1] == 0:
        raise ValueError("模型输出的向量数量或维度错误。")
    values = features.float()
    norms = torch.linalg.vector_norm(values, dim=1, keepdim=True)
    if not torch.isfinite(norms).all() or (norms <= 0).any():
        raise ValueError("模型返回了零向量或非有限向量。")
    return values / norms


def compare(checkpoint: Checkpoint, folder: Path, device: str) -> dict[str, object]:
    import torch
    from transformers import ChineseCLIPModel, ChineseCLIPProcessor, CLIPModel, CLIPProcessor

    if checkpoint == CLIP:
        processor_cls, model_cls = CLIPProcessor, CLIPModel
    else:
        processor_cls, model_cls = ChineseCLIPProcessor, ChineseCLIPModel
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    processor = processor_cls.from_pretrained(folder, local_files_only=True, use_fast=False)
    model, loading = model_cls.from_pretrained(
        folder, local_files_only=True, use_safetensors=False, weights_only=True,
        output_loading_info=True,
    )
    if any(loading.values()):
        raise ValueError(f"{checkpoint.repo} 权重未完整载入，请检查模型和运行环境版本。")
    model.eval().to(device)
    cases = samples()
    n = len(cases)
    prompts = [item.zh for item in cases] + [item.en for item in cases]
    inputs = processor(
        text=prompts, images=[item.image for item in cases], padding=True, return_tensors="pt"
    ).to(device)
    elapsed = []
    with torch.inference_mode():
        # One warm-up. Only time the forward pass, including device completion.
        model(**inputs)
        if device == "cuda":
            torch.cuda.synchronize()
        for _ in range(3):
            start = perf_counter()
            result = model(**inputs)
            if device == "cuda":
                torch.cuda.synchronize()
            elapsed.append((perf_counter() - start) * 1000)
            images, texts = result.image_embeds, result.text_embeds
            del result
        images = _unit(images, n)
        texts = _unit(texts, n * 2)
        if images.shape[1] != texts.shape[1] or images.shape[1] != model.config.projection_dim:
            raise ValueError("图像、文本和模型声明的维度不一致。")
        scores = (texts @ images.T).cpu().tolist()

    return {
        "repo": checkpoint.repo, "revision": checkpoint.revision,
        "weights_sha256": checkpoint.weights_sha256, "config_sha256": checkpoint.config_sha256,
        "processor": type(processor.image_processor).__name__,
        "tokenizer": type(processor.tokenizer).__name__,
        "input_shape": list(inputs.pixel_values.shape), "dimension": images.shape[1],
        "dtype": str(model.dtype), "normalization": "L2", "queries": len(prompts),
        "zh": summarize(scores[:n]), "en": summarize(scores[n:]),
        "forward_ms": [round(ms, 2) for ms in elapsed],
        "median_ms": round(median(elapsed), 2),
        "peak_mib": round(torch.cuda.max_memory_allocated() / 2**20, 1) if device == "cuda" else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="离线验证 CLIP 和 Chinese-CLIP 的中英文图文检索")
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--probe", action="store_true", help="只检查运行环境与矩阵计算")
    parser.add_argument("--models", type=Path, default=Path("models"), help="固定版本的本地模型根目录")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    try:
        runtime = probe(args.device)
        results = []
        if not args.probe:
            import torch

            snapshots = [(item, item.verify(args.models)) for item in (CLIP, CHINESE_CLIP)]
            for item, folder in snapshots:
                results.append(compare(item, folder, str(runtime["device"])))
                gc.collect()
                if runtime["device"] == "cuda":
                    torch.cuda.empty_cache()
        print(json.dumps({"runtime": runtime, "models": results}, indent=2, ensure_ascii=False))
        return 0
    except ImportError as exc:
        print(f"缺少或无法加载实验依赖 {exc.name}，请检查独立实验环境。", file=sys.stderr)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"实验未完成。{exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
