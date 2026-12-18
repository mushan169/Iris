"""Run one device in a fresh process. All images and library contents are temporary."""

import argparse
import hashlib
import json
import os
import platform
import sys
from collections.abc import Callable
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Literal
from uuid import UUID

from experiments.clip_retrieval.checkpoints import CHINESE_CLIP, CLIP
from iris.ai import MultimodalEncoder, loaded_encoder
from iris.ai.clip import LocalClipEncoder
from iris.domain.library import Library
from iris.services import (
    AssetQuery, AssetService, EmbeddingService, ImportService, LibraryService, MetadataPatch,
    MetadataService, SearchService,
)

from .metrics import CUTOFFS, hit_ranks, latency_ms, summarize
from .scenes import FINGERPRINT, SUBJECTS, VERSION, Query, queries, render, scenes

type Lookup = Callable[[Library, Query], list[UUID]]


def _progress(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _peak_rss_mib() -> float:
    """Process high-water mark, including any previous model in this process."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class MemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("remaining", ctypes.c_size_t * 7),
            ]

        counters = MemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        process = ctypes.windll.kernel32.GetCurrentProcess
        process.restype = wintypes.HANDLE
        read = ctypes.windll.psapi.GetProcessMemoryInfo
        read.argtypes = (wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD)
        if not read(process(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError()
        size = counters.PeakWorkingSetSize
    else:
        import resource

        size = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform != "darwin":
            size *= 1024
    return round(size / 2**20, 2)


def _prepare(base: Path) -> tuple[Library, dict[str, UUID], str]:
    library = LibraryService().create(base / "临时评测库")
    importer = ImportService(library)
    tags = MetadataService(library)
    ids = {}
    digest = hashlib.sha256(VERSION.encode())
    for scene in scenes():
        # Keyword ties use stable names with no grouping by label.
        source = base / (hashlib.sha256(scene.code.encode()).hexdigest() + ".png")
        with render(scene) as illustration:
            digest.update(scene.code.encode())
            digest.update(illustration.tobytes())
            illustration.save(source)
        result = importer.import_file(source)
        if result.status != "imported" or result.operation is None:
            raise RuntimeError(f"测试图 {scene.code} 导入失败。")
        ids[scene.code] = result.operation.asset.id
    for subject, labels in enumerate(SUBJECTS):
        members = [ids[scene.code] for scene in scenes() if scene.subject == subject]
        tags.update(members, MetadataPatch(add_tags=labels))
    for query in queries():
        digest.update(json.dumps(asdict(query), sort_keys=True).encode())
    return library, ids, digest.hexdigest()


def evaluate(
    library: Library, ids: dict[str, UUID], lookup: Lookup, *, by_image: bool = False,
) -> dict:
    codes = {uid: code for code, uid in ids.items()}
    samples, cold, hot, trace = [], [], [], {}
    for q in queries():
        if by_image and q.reference is None:
            continue
        # Application cold start for a library only. Do not evict OS disk caches or reload weights.
        start = perf_counter()
        reopened = LibraryService().open(library.root)
        order = lookup(reopened, q)
        cold.append((perf_counter() - start) * 1000)
        start = perf_counter()
        repeat = lookup(reopened, q)
        hot.append((perf_counter() - start) * 1000)
        if repeat != order or len(order) != max(CUTOFFS):
            raise RuntimeError(f"排序不稳定或返回数量不足 {q.key}。")
        sample = hit_ranks(
            [codes[uid] for uid in order], q.relevant, exclude=q.reference if by_image else None,
        )
        samples.append(sample)
        trace[q.key] = [sample[0], sample[1], round(cold[-1], 6), round(hot[-1], 6)]
    return {
        "queries": len(samples), "mean": summarize(samples),
        "reopen_search_ms": latency_ms(cold), "repeat_ms": latency_ms(hot), "trace": trace,
    }


def keyword(library: Library, query: Query) -> list[UUID]:
    page = AssetService(library).list_assets(
        query=AssetQuery(tag=SUBJECTS[query.subject][0]), order="name", limit=max(CUTOFFS),
    )
    return [a.id for a in page.items]


def measure_model(
    library: Library, ids: dict[str, UUID], encoder: MultimodalEncoder,
) -> dict:
    model = encoder.model_info()
    index = EmbeddingService(library)
    db = library.root / "library.db"
    size_before = db.stat().st_size
    start = perf_counter()
    for count, job in enumerate(index.index_pending(encoder), 1):
        if job.state != "completed":
            raise RuntimeError(f"索引失败 {job.error}。")
        if count % 72 == 0:
            _progress(f"{model.checkpoint} 已编码 {count}/{len(ids)}")
    elapsed = perf_counter() - start
    if index.progress(model).completed != len(ids):
        raise RuntimeError("索引覆盖不完整。")

    def image(lib: Library, query: Query) -> list[UUID]:
        assert query.reference is not None
        hits = SearchService(lib).by_asset(ids[query.reference], model, top_k=max(CUTOFFS))
        return [hit.asset_id for hit in hits]

    def text_lookup(language: str, filtered: bool) -> Lookup:
        def search(lib: Library, query: Query) -> list[UUID]:
            tag = SUBJECTS[query.subject][0] if filtered else None
            hits = SearchService(lib).by_text(
                getattr(query, language), encoder, query=AssetQuery(tag=tag), top_k=max(CUTOFFS),
            )
            return [hit.asset_id for hit in hits]

        return search

    modes = {}
    for language in ("zh", "en"):
        for filtered in (False, True):
            name = ("tag_" if filtered else "") + language
            _progress(f"{model.checkpoint} {name}")
            modes[name] = evaluate(library, ids, text_lookup(language, filtered))
    modes["image"] = evaluate(library, ids, image, by_image=True)
    return {
        "model": asdict(model), "model_id": model.id,
        "index_seconds": round(elapsed, 4), "images_per_second": round(len(ids) / elapsed, 3),
        "vector_bytes": len(ids) * model.dimension * 4, "db_growth_bytes": db.stat().st_size - size_before,
        "retrieval": modes,
    }


def run(models: Path, device: Literal["cpu", "cuda"]) -> dict:
    import torch

    cuda = device == "cuda"
    if cuda and not torch.cuda.is_available():
        raise RuntimeError("当前环境无法使用 CUDA。")
    environment = {
        "python": platform.python_version(), "system": platform.platform(),
        "processor": platform.processor(), "torch": torch.__version__, "threads": torch.get_num_threads(),
        "transformers": version("transformers"), "pillow": version("Pillow"), "numpy": version("numpy"),
        "gpu": torch.cuda.get_device_name(0) if cuda else None, "cuda_build": torch.version.cuda,
    }
    with TemporaryDirectory() as directory:
        _progress(f"{device} 创建固定测试集")
        library, ids, digest = _prepare(Path(directory))
        if digest != FINGERPRINT:
            raise RuntimeError("固定测试集摘要不一致，请检查绘图环境和相关性标注。")
        _progress(f"{len(ids)} 张合成图，开始关键词对照")
        report = {
            "dataset": VERSION, "sha256": digest, "images": len(ids), "device": device,
            "environment": environment, "keyword": evaluate(library, ids, keyword), "models": [],
        }
        for snapshot in (CLIP, CHINESE_CLIP):
            if cuda:
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats()
            _progress(f"加载 {snapshot.repo}")
            start = perf_counter()
            with loaded_encoder(LocalClipEncoder(snapshot, models, device=device)) as encoder:
                if cuda:
                    torch.cuda.synchronize()
                load_ms = round(1000 * (perf_counter() - start), 3)
                data = measure_model(library, ids, encoder)
                data["load_ms"] = load_ms
                data["process_peak_rss_mib"] = _peak_rss_mib()
                data["cuda_peak_allocated_mib"] = (
                    round(torch.cuda.max_memory_allocated() / 2**20, 2) if cuda else None
                )
                report["models"].append(data)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, default=Path("models"))
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("输出文件已存在，请指定一个新文件。")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    result = json.dumps(run(args.models, args.device), ensure_ascii=False, allow_nan=False)
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(result + "\n")
    else:
        print(result)
