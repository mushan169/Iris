"""Run the actual benchmark in miniature, without imposing machine-specific timings."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


def test_m1_benchmark_smoke(tmp_path: Path) -> None:
    pytest.importorskip("PySide6")
    repo = Path(__file__).resolve().parents[2]
    scratch = tmp_path / "benchmark"
    scratch.mkdir()
    env = dict(os.environ, PYTHONPATH=str(repo / "src"), TMPDIR=str(scratch))
    completed = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "scripts.benchmark_m1", "--count", "8"],
        cwd=repo, env=env, capture_output=True, timeout=120,
    )
    assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
    summary = json.loads(completed.stdout)
    assert summary["results"] == {"imported": 8, "duplicate": 4, "failed": 4}
    assert summary["import"]["progress_events"] == 16
    assert summary["replay"] == {"duplicate": 12, "failed": 4}
    for phase in ("import", "restart", "move"):
        metrics = summary[phase]
        assert metrics["tiles"] == 8 and metrics["previews"] == 4
        audit = metrics["audit"]
        assert audit["originals"] == audit["operations"] == audit["cache_files"] == 8
        assert audit == summary["import"]["audit"]
    assert not list(scratch.glob("iris-m1-*"))
