"""Exercise the M3-02 contracts with both pinned local snapshots and a temporary library."""

import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from iris.ai import loaded_encoder
from iris.ai.clip import LocalClipEncoder
from iris.services import EmbeddingService, ImportService, LibraryService

from .checkpoints import CHINESE_CLIP, CLIP
from .samples import samples


def verify(models: Path, device: Literal["cpu", "cuda"]) -> None:
    import torch

    with TemporaryDirectory() as directory:
        base = Path(directory)
        library = LibraryService().create(base / "测试.irislib")
        case = samples()[0]
        source = base / "图形.png"
        case.image.save(source)
        imported = ImportService(library).import_file(source)
        assert imported.status == "imported" and imported.operation is not None
        asset_id = imported.operation.asset.id
        service = EmbeddingService(library)
        expected = {}
        for snapshot in (CLIP, CHINESE_CLIP):
            with loaded_encoder(LocalClipEncoder(snapshot, models, device=device)) as encoder:
                info = encoder.model_info()
                texts = encoder.encode_texts([case.zh, case.en])
                assert len(texts) == 2 and all(t.model == info and t.modality == "text" for t in texts)
                job = service.enqueue(asset_id, info)
                completed = service.run(job, encoder)
                assert completed.state == "completed"
                vector = service.get(asset_id, info)
                assert vector is not None and len(vector.data) == 2048
                assert vector == encoder.encode_images([case.image])[0]
                # Compare both independent paths to the joint forward pass used in M3-01.
                with torch.inference_mode():
                    inputs = encoder._processor(
                        text=[case.zh, case.en], images=[case.image], padding=True, return_tensors="pt"
                    ).to(device)
                    joint = encoder._model(**inputs)
                    torch.testing.assert_close(
                        torch.tensor([t.values for t in texts]), joint.text_embeds.cpu(),
                        atol=1e-5, rtol=1e-5,
                    )
                    torch.testing.assert_close(
                        torch.tensor([vector.values]), joint.image_embeds.cpu(), atol=1e-5, rtol=1e-5,
                    )
                    del joint, inputs
                expected[info] = vector
                print(device, info.checkpoint, info.id, info.dimension, len(vector.data))
        moved = library.root.rename(base / "已移动.irislib")
        reopened = EmbeddingService(LibraryService().open(moved))
        assert len(expected) == 2 and set(reopened.list_models()) == set(expected)
        for info, vector in expected.items():
            assert reopened.get(asset_id, info) == vector
            assert reopened.progress(info).completed == 1
        print("已验证同一素材的两个特征空间和移动重开后的向量。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, default=Path("models"))
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    verify(args.models, args.device)
