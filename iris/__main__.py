"""Source checkout fallback when the calling Python has no installed Iris."""

import runpy
import sys
from pathlib import Path

# With an installed package Python uses src/iris/__main__.py directly. Otherwise
# replace this namespace package with the real src package for this process only.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.modules.pop("iris", None)
runpy.run_module("iris", run_name="__main__")
