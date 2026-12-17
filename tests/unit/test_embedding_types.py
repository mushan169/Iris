"""Feature representations and encoder contracts, without optional runtimes."""

import struct
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from iris.ai import loaded_encoder
from iris.ai.clip import LocalClipEncoder
from iris.domain.embeddings import Embedding, ModelInfo
from iris.domain.library import LibraryError

MODEL = ModelInfo(
    provider="test", checkpoint="绘画", revision="r1", weights_sha256="a" * 64,
    preprocessing_signature="resize/224", dimension=2,
)


def test_model_id_covers_weights_and_preprocessing_even_for_equal_dimensions() -> None:
    assert MODEL.id == replace(MODEL).id and len(MODEL.id) == 64
    variants = [
        replace(MODEL, provider="other"), replace(MODEL, checkpoint="drawing"),
        replace(MODEL, revision="r2"), replace(MODEL, weights_sha256="b" * 64),
        replace(MODEL, preprocessing_signature="resize/256"),
        replace(MODEL, supports_text=False), replace(MODEL, dimension=3),
    ]
    assert len({item.id for item in [MODEL, *variants]}) == len(variants) + 1


@pytest.mark.parametrize("changes", [
    {"checkpoint": ""}, {"revision": "  "}, {"provider": "test\0lib"},
    {"weights_sha256": "0" * 63}, {"preprocessing_signature": " "},
    {"dimension": 0}, {"dimension": True}, {"dimension": 2.5}, {"dimension": 2**63},
    {"supports_text": 1}, {"dtype": "float16"}, {"normalization": "none"},
])
def test_incomplete_or_unsupported_model_is_rejected(changes: dict) -> None:
    with pytest.raises(LibraryError):
        replace(MODEL, **changes)


def test_vector_round_trip_preserves_float32_little_endian_bytes() -> None:
    vector = Embedding.from_values(MODEL, "image", [3, -4])
    assert vector.data == struct.pack("<ff", 0.6, -0.8)
    assert vector.values == pytest.approx((0.6, -0.8))
    assert Embedding(MODEL, "image", vector.data) == vector
    with pytest.raises(LibraryError):
        Embedding(replace(MODEL, supports_text=False), "text", vector.data)


@pytest.mark.parametrize("values", [
    [0, 0], [1], [0, 0, 1], [1, float("inf")], [float("nan"), 1], ["1", 0],
])
def test_invalid_outputs_are_rejected(values: list) -> None:
    with pytest.raises(LibraryError):
        Embedding.from_values(MODEL, "image", values)


@pytest.mark.parametrize("blob", [
    b"short", bytes(8), struct.pack("<ff", 3, 4), struct.pack("<ff", float("nan"), 0),
    struct.pack("<ff", 0, float("inf")),
])
def test_read_rejects_invalid_blobs(blob: bytes) -> None:
    with pytest.raises(LibraryError):
        Embedding(MODEL, "image", blob)


def test_encoder_unloads_after_load_failure_or_false_capability() -> None:
    class BrokenEncoder:
        loaded = False
        fail = True

        def load(self) -> None:
            self.loaded = True
            if self.fail:
                raise LibraryError("无权重")

        def unload(self) -> None:
            self.loaded = False

        def model_info(self) -> ModelInfo:
            return MODEL

        def encode_images(self, images: list) -> tuple:
            return ()

    encoder = BrokenEncoder()
    for failure, message in [(True, "无权重"), (False, "缺少文本")]:
        encoder.fail = failure
        with pytest.raises(LibraryError, match=message), loaded_encoder(encoder):
            pytest.fail("unexpected model access")
        assert not encoder.loaded


def test_missing_local_snapshot_never_creates_cache(tmp_path: Path) -> None:
    from experiments.clip_retrieval.checkpoints import CLIP

    encoder = LocalClipEncoder(CLIP, tmp_path)
    with pytest.raises(LibraryError, match="本地快照"), loaded_encoder(encoder):
        pytest.fail("unexpected model access")
    with pytest.raises(LibraryError, match="尚未加载"):
        encoder.model_info()
    assert not list(tmp_path.iterdir())


def test_import_and_plain_library_do_not_require_ai_runtime(tmp_path: Path) -> None:
    script = """
import sys
from pathlib import Path
from iris.ai.clip import LocalClipEncoder
from iris.services import EmbeddingService, LibraryService
library = LibraryService().create(Path(sys.argv[1]) / "plain")
assert EmbeddingService(LibraryService().open(library.root)).list_models() == ()
assert not set(sys.modules) & {"torch", "transformers", "numpy", "PySide6"}
"""
    subprocess.run([sys.executable, "-c", script, str(tmp_path)], timeout=15, check=True)
