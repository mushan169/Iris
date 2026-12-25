"""Run the same entry point used to validate the extracted Windows bundle."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")


def test_smoke_test_is_isolated_and_removes_its_library(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    work = tmp_path / "临时 自检"
    work.mkdir()
    # Never let a regression in the entry point load the developer's last library.
    probe = """
import runpy
import sys
from unittest.mock import patch
from iris.ui.desktop_session import DesktopSession

with patch.object(DesktopSession, "local", side_effect=AssertionError("session accessed")):
    sys.argv.pop(0)
    runpy.run_path(sys.argv[0], run_name="__main__")
"""
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-W", "error", "-c", probe,
         root / "scripts/iris_windows_entry.py", "--smoke-test"],
        cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        env={
            **os.environ, "PYTHONPATH": str(root / "src"), "QT_QPA_PLATFORM": "offscreen",
            "QT_OPENGL": "software", "CUDA_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1",
            "TMPDIR": str(work), "TMP": str(work), "TEMP": str(work),
        },
    )
    assert result.returncode == 0, result.stderr
    assert not list(work.glob("Iris-*"))
