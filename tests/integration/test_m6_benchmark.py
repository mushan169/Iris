"""Exercise the disposable M6 benchmark without a fixed performance threshold."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from iris.infrastructure.database.library import SCHEMA_VERSION
from iris.services import AssetService, ImportService, LibraryService
from scripts import benchmark_m6


def _measure(tmp_path: Path, count: int, *options: str) -> dict:
    repo = Path(__file__).resolve().parents[2]
    completed = subprocess.run(
        [
            sys.executable, "-X", "utf8", "-m", "scripts.benchmark_m6",
            "--count", str(count), "--rounds", "3", *options,
        ],
        cwd=repo,
        env=dict(os.environ, PYTHONPATH=str(repo / "src"), TMPDIR=str(tmp_path)),
        capture_output=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
    assert f"{count}/{count}".encode() in completed.stderr
    assert not list(tmp_path.glob("iris-m6-*"))
    return json.loads(completed.stdout)


def test_m6_benchmark_crosses_page_boundary(tmp_path: Path) -> None:
    summary = _measure(tmp_path, 97)
    assert "backup" not in summary
    assert summary["audit"]["originals"] == summary["audit"]["completed"] == 97
    assert summary["browse"]["pages"] == 2
    assert summary["rounds"] == 3
    assert {k: v["hits"] for k, v in summary["search"].items()} == {
        "common": 10, "unique": 1, "absent": 0,
    }
    for metrics in (summary["browse"], *summary["search"].values()):
        assert 0 <= metrics["p50_ms"] <= metrics["p95_ms"]


def test_m6_benchmark_restores_to_independent_library(tmp_path: Path) -> None:
    summary = _measure(tmp_path, 7, "--backup")
    backup = summary["backup"]
    assert backup["audit"]["completed"] == backup["audit"]["originals"] == 7
    assert backup["schema_version"] == SCHEMA_VERSION
    assert backup["original_bytes"] > 0
    assert all(backup[phase] >= 0 for phase in ("create_s", "verify_s", "restore_s"))


def test_m6_percentiles_use_nearest_rank() -> None:
    assert benchmark_m6._durations(list(range(21, 0, -1))) == {"p50_ms": 11, "p95_ms": 20}


def test_m6_benchmark_rejects_changed_original(tmp_path: Path) -> None:
    source = tmp_path / "输入"
    manifest = benchmark_m6._generate(source, 1)
    library = LibraryService().create(tmp_path / "参考.irislib")
    ImportService(library).import_paths(source)
    assets = AssetService(library).list_assets().items
    (library.root / assets[0].image.relative_path).write_bytes(b"corrupted")
    with pytest.raises(RuntimeError, match="Source or original changed"):
        benchmark_m6._audit(library, source, manifest, list(assets))
