"""Exercises the isolated experiment without downloading or importing models."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from experiments.clip_retrieval.checkpoints import Checkpoint
from experiments.clip_retrieval.samples import samples, summarize


def test_synthetic_queries_have_distinct_bilingual_targets() -> None:
    cases = samples()
    assert len(cases) == 12
    assert len({item.image.tobytes() for item in cases}) == len(cases)
    assert len({item.zh for item in cases}) == len({item.en for item in cases}) == len(cases)
    assert all(item.image.size == (256, 256) and item.image.mode == "RGB" for item in cases)
    assert [item.image.tobytes() for item in samples()] == [item.image.tobytes() for item in cases]


def test_ranks_count_ties_conservatively_and_reject_bad_scores() -> None:
    assert summarize([[1, 0, 0], [0, 0, 1], [0, 1, 1]]) == {
        "top1": 1, "top3": 3, "ranks": [1, 3, 2],
    }
    for invalid in ([], [[1, 2]], [[float("nan")]], [[float("inf")]]):
        with pytest.raises(ValueError):
            summarize(invalid)


def test_model_files_must_match_the_pinned_snapshot(tmp_path: Path) -> None:
    config = b"{}"
    weights = b"test data"
    checkpoint = Checkpoint(
        "test", "v1", hashlib.sha256(weights).hexdigest(),
        hashlib.sha256(b"config.json\0" + hashlib.sha256(config).digest()).hexdigest(),
        ("config.json",),
    )
    with pytest.raises(ValueError, match="缺少"):
        checkpoint.verify(tmp_path)
    folder = tmp_path / "test" / "v1"
    folder.mkdir(parents=True)
    (folder / "config.json").write_bytes(config)
    (folder / "pytorch_model.bin").write_bytes(weights)
    assert checkpoint.verify(tmp_path) == folder
    (folder / "pytorch_model.bin").write_bytes(b"wrong")
    with pytest.raises(ValueError, match="权重校验"):
        checkpoint.verify(tmp_path)
    (folder / "config.json").write_bytes(b"incorrect")
    with pytest.raises(ValueError, match="配置或词表"):
        checkpoint.verify(tmp_path)
    (folder / "unexpected.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="清单之外"):
        checkpoint.verify(tmp_path)


def test_experiment_reports_missing_torch_without_touching_user_data(tmp_path: Path) -> None:
    script = """
import sys
sys.modules["torch"] = None
from experiments.clip_retrieval.__main__ import main
sys.exit(main())
"""
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script, "--models", str(tmp_path)],
        cwd=Path(__file__).resolve().parents[2], capture_output=True, encoding="utf8", timeout=15,
    )
    assert result.returncode == 1 and "实验依赖 torch" in result.stderr
    assert not list(tmp_path.iterdir())
