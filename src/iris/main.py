"""Application entry point; GUI is optional in the initial scaffold."""

import argparse
import sys
from collections.abc import Sequence

from iris import __version__


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="iris", description="Iris 智能视觉资产管理系统")
    parser.add_argument("--version", action="version", version=f"Iris {__version__}")
    parser.parse_args(argv)
    try:
        from iris.ui.main_window import run_gui
    except ModuleNotFoundError as exc:
        if exc.name != "PySide6":
            raise
        print('未安装 PySide6。请运行 python -m pip install -e ".[gui]"', file=sys.stderr)
        return 1
    return run_gui()
