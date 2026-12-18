"""Offline M3-03 checks against an independent exhaustive scoring loop."""

import argparse
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID

from iris.ai import loaded_encoder
from iris.ai.clip import LocalClipEncoder
from iris.services import (
    AssetQuery, AssetService, EmbeddingService, ImportService, LibraryService,
    MetadataPatch, MetadataService, SearchHit, SearchService,
)

from .checkpoints import CHINESE_CLIP, CLIP
from .samples import samples


def verify_order(
    hits: tuple[SearchHit, ...], query: tuple[float, ...], vectors: dict[UUID, tuple[float, ...]],
) -> None:
    scores = {key: math.sumprod(query, vector) for key, vector in vectors.items()}
    expected = sorted(scores, key=lambda key: (-scores[key], key))
    assert [hit.asset_id for hit in hits] == expected
    assert all(abs(hit.score - scores[hit.asset_id]) < 1e-10 for hit in hits)


def verify(models: Path, device: Literal["cpu", "cuda"]) -> None:
    with TemporaryDirectory() as directory:
        base = Path(directory)
        library = LibraryService().create(base / "相似图.irislib")
        cases = samples()
        keys, paths = [], []
        for i, sample in enumerate(cases):
            path = base / f"图形{i}.png"
            sample.image.save(path)
            result = ImportService(library).import_file(path)
            assert result.status == "imported" and result.operation is not None
            keys.append(result.operation.asset.id)
            paths.append(path)
        MetadataService(library).update(keys[-2:], MetadataPatch(add_tags=("筛选",)))
        index = EmbeddingService(library)
        search = SearchService(library)
        expected = {}
        for snapshot in (CLIP, CHINESE_CLIP):
            with loaded_encoder(LocalClipEncoder(snapshot, models, device=device)) as encoder:
                info = encoder.model_info()
                first = list(index.index_pending(encoder, limit=5))
                rest = list(index.index_pending(encoder))
                assert len(first) == 5 and len(rest) == len(keys) - 5
                assert index.progress(info).completed == len(keys)
                assert not list(index.index_pending(encoder))
                vectors = {key: index.get(key, info).values for key in keys}
                counts = []
                for lang in ("zh", "en"):
                    correct = 0
                    for key, sample in zip(keys, cases, strict=True):
                        text = getattr(sample, lang)
                        hits = search.by_text(text, encoder)
                        verify_order(hits, encoder.encode_texts([text])[0].values, vectors)
                        correct += hits[0].asset_id == key
                    counts.append(correct)
                for key, path in zip(keys, paths, strict=True):
                    hits = search.by_asset(key, info)
                    verify_order(hits, vectors[key], {k: v for k, v in vectors.items() if k != key})
                    assert search.by_file(path, encoder, top_k=1)[0].asset_id == key
                filtered = search.by_asset(keys[0], info, query=AssetQuery(tag="筛选"), top_k=1)
                expected[info] = search.by_asset(keys[0], info)
                assert filtered == tuple(h for h in expected[info] if h.asset_id in keys[-2:])[:1]
                print(device, info.checkpoint, "top1 zh/en", *counts, "images", len(keys))
        moved = library.root.rename(base / "移动后.irislib")
        reopened = LibraryService().open(moved)
        assert AssetService(reopened).list_assets().total == len(keys)
        for info, hits in expected.items():
            assert SearchService(reopened).by_asset(keys[0], info) == hits
        print("两套模型均通过增量编码、精确排序、筛选与整库移动检查。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, default=Path("models"))
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    verify(args.models, args.device)
