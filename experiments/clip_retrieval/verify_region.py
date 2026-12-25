"""M7-04. Compare EXIF-oriented selections with independent files on both local snapshots."""

import argparse
import hashlib
import os
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Literal
from uuid import UUID

from PIL import Image

from iris.ai import loaded_encoder
from iris.ai.clip import LocalClipEncoder
from iris.services import (
    AssetQuery, AssetService, ColorFilter, ColorRange, Embedding, EmbeddingService,
    FolderService, ImageRegion, ImportService, LibraryService, MetadataPatch,
    MetadataService, PaletteService, SearchService,
)

from .checkpoints import CHINESE_CLIP, CLIP
from .samples import samples
from .verify_search import verify_order


class _CheckedEncoder(LocalClipEncoder):
    """Observe the exact pixels delivered to the real processor, before white compositing."""

    expected: Image.Image | None = None

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        if self.expected is not None:
            image, = images
            assert image.mode == "RGBA" and image.size == self.expected.size
            assert image.tobytes() == self.expected.tobytes()
            self.expected = None
        return super().encode_images(images)


def _digests(root: Path) -> dict[Path, bytes]:
    return {
        path.relative_to(root): hashlib.sha256(path.read_bytes()).digest()
        for path in root.rglob("*") if path.is_file()
    }


def verify(models: Path, device: Literal["cpu", "cuda"]) -> None:
    with TemporaryDirectory() as directory:
        base = Path(directory)
        library = LibraryService().create(base / "局部搜图.irislib")
        importer = ImportService(library)

        def add(path: Path) -> UUID:
            imported = importer.import_file(path)
            assert imported.status == "imported" and imported.operation is not None
            return imported.operation.asset.id

        # Save the independent query files before constructing the EXIF source.
        targets = {0: ImageRegion(39, 29, 295, 285), 5: ImageRegion(392, 144, 648, 400)}
        paths, keys = [], []
        with Image.new("RGBA", (648, 400), "#28384F") as scene:
            for i, case in enumerate(samples()):
                path = base / f"图形{i}.png"
                with case.image.convert("RGBA") as patch:
                    if i == 5:
                        patch.paste((225, 20, 10, 0), (0, 0, 256, 20))
                        patch.paste((0, 0, 255, 128), (33, 70, 62, 168))
                    patch.save(path)
                    if i in targets:
                        box = targets[i]
                        scene.paste(patch, (box.left, box.top))
                paths.append(path)
                keys.append(add(path))
            exif = Image.Exif()
            exif[274] = 6
            source = base / "参考图.png"
            with scene.transpose(Image.Transpose.ROTATE_90) as stored:
                stored.save(source, exif=exif)
        reference = add(source)
        folders = FolderService(library)
        folder = folders.create("构图")
        folders.add_assets(folder.id, [reference, *keys[:3], keys[5]])
        MetadataService(library).update([reference, *keys[1:]], MetadataPatch(add_tags=("练习",)))
        tagged = AssetQuery(tag="练习")
        filters = AssetQuery(tag=tagged.tag, color_ranges=(
            ColorRange(ColorFilter("#FF0000", 0), .1, .6),
            ColorRange(ColorFilter("#FFFFFF", 0), .4, .9),
        ))
        palettes = PaletteService(library)
        assert all(result.error is None for result in palettes.index_pending())
        assets = AssetService(library)
        index = EmbeddingService(library)
        search = SearchService(library)
        for snapshot in (CLIP, CHINESE_CLIP):
            with loaded_encoder(_CheckedEncoder(snapshot, models, device=device)) as encoder:
                info = encoder.model_info()
                jobs = list(index.index_pending(encoder))
                assert len(jobs) == len(keys) + 1 == index.progress(info).completed
                vectors = {}
                for key in keys:
                    vector = index.get(key, info)
                    assert vector is not None
                    vectors[key] = vector.values
                before = _digests(library.root)
                for i, region in targets.items():
                    with Image.open(paths[i]) as expected:
                        expected.load()
                        encoder.expected = expected
                        start = perf_counter()
                        hits = search.by_region(reference, region, encoder)
                        elapsed = 1000 * (perf_counter() - start)
                        assert encoder.expected is None
                    by_file = search.by_file(paths[i], encoder)
                    assert len(by_file) == len(keys) + 1
                    assert hits == tuple(hit for hit in by_file if hit.asset_id != reference)
                    verify_order(hits, vectors[keys[i]], vectors)
                    assert hits[0].asset_id == keys[i]
                    scoped = search.by_region(reference, region, encoder, query=tagged, folder_id=folder.id)
                    assert scoped == tuple(h for h in hits if h.asset_id in (keys[1], keys[2], keys[5]))
                    restricted = search.by_region(
                        reference, region, encoder, query=filters, folder_id=folder.id, top_k=1,
                    )
                    assert restricted == tuple(h for h in hits if h.asset_id in keys[1:3])[:1]
                    print(device, info.checkpoint, "target", i, "hits", len(hits), "scoped", len(scoped),
                          "filtered", keys.index(restricted[0].asset_id), f"{elapsed:.2f} ms")
                # The database snapshot covers jobs, vectors for every model and whole-image palettes.
                assert assets.list_assets().total == len(keys) + 1
                assert _digests(library.root) == before


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, default=Path("models"))
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    verify(args.models, args.device)
