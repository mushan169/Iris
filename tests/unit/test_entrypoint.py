import importlib.util
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from iris import __version__
from iris.main import main


def test_version(capsys):
    with pytest.raises(SystemExit) as result:
        main(["--version"])
    assert result.value.code == 0
    assert capsys.readouterr().out.strip() == f"Iris {__version__}"


def test_help_does_not_load_gui(capsys):
    with pytest.raises(SystemExit) as result:
        main(["--help"])
    assert result.value.code == 0
    assert "--version" in capsys.readouterr().out


def test_missing_gui_message(capsys):
    if importlib.util.find_spec("PySide6") is not None:
        pytest.skip("PySide6 installed; missing dependency case not applicable")
    assert main([]) == 1
    assert "PySide6" in capsys.readouterr().err


def test_uninstalled_checkout_version_works_without_site_packages() -> None:
    result = subprocess.run(
        [sys.executable, "-S", "-E", "-m", "iris", "--version"], capture_output=True,
        cwd=Path(__file__).resolve().parents[2], text=True, check=True, timeout=10,
    )
    assert result.stdout.strip() == f"Iris {__version__}"


def test_checkout_launch_uses_ai_python_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = Path(__file__).resolve().parents[2] / "src/iris/__main__.py"
    entry = tmp_path / "src/iris/__main__.py"
    entry.parent.mkdir(parents=True)
    entry.write_bytes(source.read_bytes())
    (tmp_path / "pyproject.toml").touch()
    env = tmp_path / "local_data/m3-01"
    python = env / "Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    (env / "pyvenv.cfg").touch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["iris"])
    calls = []
    monkeypatch.setattr(subprocess, "call", lambda args: calls.append(args) or 12)
    monkeypatch.setattr("iris.main.main", lambda: 0)
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(entry), run_name="__main__")
    assert result.value.code == 12
    monkeypatch.setattr(sys, "prefix", str(env))
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(entry), run_name="__main__")
    assert result.value.code == 0 and calls == [[str(python), "-m", "iris"]]
