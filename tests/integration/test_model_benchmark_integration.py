"""Exercise the full benchmark loop on twelve generated fixtures without the AI extras."""

from collections.abc import Sequence
from pathlib import Path

import pytest
from PIL import Image

from experiments.model_benchmark import __main__ as benchmark
from experiments.model_benchmark.metrics import summarize
from experiments.model_benchmark.scenes import queries, scenes
from iris.services import Embedding, ModelInfo


class PixelEncoder:
    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def model_info(self) -> ModelInfo:
        return ModelInfo(
            provider="test", checkpoint="pixels", revision="1", weights_sha256="1" * 64,
            preprocessing_signature="rgba", dimension=3,
        )

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        return tuple(
            Embedding.from_values(self.model_info(), "image", image.getpixel((10, 10))[:3])
            for image in images
        )

    def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        return tuple(Embedding.from_values(self.model_info(), "text", [1, 0, 0]) for _ in texts)


def test_dry_run_with_temp_library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(benchmark, "SUBJECTS", benchmark.SUBJECTS[:1])
    monkeypatch.setattr(benchmark, "scenes", lambda: scenes()[:12])
    monkeypatch.setattr(benchmark, "queries", lambda: queries()[:3])
    library, ids, _ = benchmark._prepare(tmp_path)
    baseline = benchmark.evaluate(library, ids, benchmark.keyword)
    assert baseline["queries"] == 3
    data = benchmark.measure_model(library, ids, PixelEncoder())
    assert data["vector_bytes"] == 12 * 3 * 4
    modes = data["retrieval"]
    assert set(modes) == {"image", "zh", "en", "tag_zh", "tag_en"}
    for name, mode in modes.items():
        assert mode["queries"] == len(mode["trace"]) == 3
        trace = mode["trace"].values()
        assert {row[0] for row in trace} == {3 if name == "image" else 4}
        assert summarize([(row[0], row[1]) for row in trace]) == mode["mean"]
        for field, column in (("reopen_search_ms", 2), ("repeat_ms", 3)):
            # The trace and percentiles independently round the timer to 6 and 3
            # decimal places. Compare the order statistics without rounding twice.
            _, median, maximum = sorted(row[column] for row in trace)
            assert mode[field] == pytest.approx({"p50": median, "p95": maximum}, abs=0.000501)
