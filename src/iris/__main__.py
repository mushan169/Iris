import subprocess
import sys
from pathlib import Path

from iris.main import main


def _checkout_python() -> Path | None:
    """Prefer the checkout's AI venv, without touching installed or packaged builds."""
    root = Path(__file__).resolve().parents[2]
    if (sys.flags.no_site or root != Path.cwd().resolve()
            or not (root / "pyproject.toml").is_file() or not (root / "src/iris").is_dir()):
        return None
    env = root / "local_data" / "m3-01"
    python = env / "Scripts" / "python.exe"
    if (Path(sys.prefix).resolve() == env.resolve() or not python.is_file()
            or not (env / "pyvenv.cfg").is_file()):
        return None
    return python


if len(sys.argv) == 1 and (python := _checkout_python()):
    raise SystemExit(subprocess.call([str(python), "-m", "iris"]))

raise SystemExit(main())
