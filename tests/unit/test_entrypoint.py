import importlib.util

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
