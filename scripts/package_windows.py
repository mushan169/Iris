"""Build and smoke-test the unsigned, local-only Windows GUI candidate."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from importlib import metadata, util
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
WHEELS = (
    "Pillow", "PySide6", "PySide6_Essentials", "shiboken6",
    "PyInstaller", "pyinstaller-hooks-contrib",
)
CONDA_RUNTIMES = (
    "bzip2", "libexpat", "libffi", "libzlib", "openssl", "sqlite", "ucrt", "vc14_runtime", "xz",
)
GUIDE_IMAGES = (
    "r22-inspector.png", "r22-pick.png", "r22-manager.png", "r22-aco.png",
    "r16-transform.png", "m6-v13-upgrade.png", "m6-v13-create.png", "m6-v13-restore.png",
)


def sources(root: Path) -> dict[Path, bytes]:
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*.py")}


def check_environment() -> str:
    if (sys.platform != "win32" or platform.machine() != "AMD64"
            or sys.version_info[:2] != (3, 12) or sys.prefix == sys.base_prefix):
        raise RuntimeError("Build in a Windows x64 Python 3.12 venv")
    for name in ("torch", "numpy", "transformers", "onnxruntime", "cupy"):
        if util.find_spec(name) is not None:
            raise RuntimeError(f"Recreate the GUI-only build environment without {name}")
    import iris

    installed = Path(iris.__file__).resolve().parent
    if (not installed.is_relative_to(Path(sys.prefix).resolve())
            or sources(installed) != sources(ROOT / "src/iris")
            or iris.__version__ != metadata.version("iris-visual-assets")):
        raise RuntimeError("Install the current checkout in the venv without editable mode")
    return iris.__version__


def notices(target: Path) -> None:
    """Copy bundled license files only, never pip or conda installation records."""
    target.mkdir()
    shutil.copyfile(ROOT / "docs/third_party.md", target / "third_party.md")
    prefix = Path(sys.base_prefix)
    python_license = prefix / ("LICENSE_PYTHON.txt" if (prefix / "conda-meta").is_dir()
                               else "LICENSE.txt")
    shutil.copyfile(python_license, target / "LICENSE_PYTHON.txt")
    for name in WHEELS:
        dist = metadata.distribution(name)
        folder = target / f"{name}-{dist.version}"
        folder.mkdir()
        for file in dist.files or ():
            if (len(file.parts) == 3 and file.parts[0].endswith(".dist-info")
                    and file.parts[1] == "licenses"):
                shutil.copyfile(file.locate(), folder / file.name)
        if not any(folder.iterdir()):
            raise RuntimeError(f"Missing license files for {name}")

    if (prefix / "conda-meta").is_dir():
        for name in CONDA_RUNTIMES:
            record, = (prefix / "conda-meta").glob(f"{name}-[0-9]*.json")
            info = json.loads(record.read_text(encoding="utf-8"))
            package = Path(info["link"]["source"])
            if package.name != record.stem:
                raise RuntimeError(f"Unexpected package cache path for {name}")
            folder = target / f"{name}-{info['version']}"
            folder.mkdir()
            for file in (package / "info/licenses").glob("*"):
                if file.is_file() and file.stem.upper() in {"LICENSE", "COPYING", "NOTICE"}:
                    shutil.copyfile(file, folder / file.name)
            if not any(folder.iterdir()):
                raise RuntimeError(f"Missing cached license files for {name}")


def check_bundle(folder: Path) -> None:
    """Reject unplanned payloads before adding notices and creating the ZIP."""
    for file in folder.rglob("*"):
        relative = file.relative_to(folder)
        if file.is_symlink() or file.is_junction():
            raise RuntimeError(f"Unexpected link in bundle: {relative}")
        if file.is_dir() or relative == Path("Iris.exe"):
            continue
        if relative in (Path("_internal/base_library.zip"),
                         Path("_internal/PySide6/translations/qtbase_zh_CN.qm")):
            continue
        if (relative.parts[0] != "_internal" or file.suffix.lower() not in {".pyd", ".dll"}
                or any(s in str(relative).lower() for s in (
                    "torch", "cuda", "cudnn", "numpy", "onnx", "transformers", "webengine",
                ))):
            raise RuntimeError(f"Unexpected file in bundle: {relative}")


def _guide_file(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise RuntimeError(f"Missing or unsafe guide file: {path.name}")
    return path.read_bytes()


def include_guide(bundle: Path) -> None:
    """Ship a self-contained manual. Only standalone, reviewed images may be linked."""
    from PIL import Image

    from iris import __version__

    docs = ROOT / "docs"
    images = docs / "benchmarks"
    for folder in (docs, images):
        if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
            raise RuntimeError(f"Missing or unsafe guide directory: {folder.name}")
    manual = _guide_file(docs / "guide-current.md")
    lines = manual.decode("utf-8").splitlines()
    if not lines or lines[0] != f"# Iris 使用手册 · Windows {__version__}":
        raise RuntimeError(f"Offline guide must match Iris {__version__}")
    referenced = set()
    for number, line in enumerate(lines, 1):
        if match := re.fullmatch(r"!\[[^\[\]<>]+\]\(benchmarks/([a-z0-9-]+\.png)\)", line):
            referenced.add(match[1])
        elif re.search(r"[\[\]<>]|://", line):
            raise RuntimeError(f"Unsupported offline guide link on line {number}")
    if difference := referenced.symmetric_difference(GUIDE_IMAGES):
        raise RuntimeError(f"Unexpected or unreferenced guide images: {sorted(difference)}")

    # All paths come from the reviewed list, never from a Markdown destination.
    files = {name: _guide_file(images / name) for name in GUIDE_IMAGES}
    for name, content in files.items():
        try:
            with Image.open(BytesIO(content), formats=("PNG",)) as image:
                image.verify()
        except (OSError, SyntaxError) as error:
            raise RuntimeError(f"Invalid guide image: {name}") from error
    (bundle / "benchmarks").mkdir()
    with (bundle / "guide.md").open("xb") as stream:
        stream.write(manual)
    for name, content in files.items():
        with (bundle / "benchmarks" / name).open("xb") as stream:
            stream.write(content)


def build(destination: Path) -> Path:
    version = check_environment()
    destination = destination.resolve()
    destination.mkdir(exist_ok=True, parents=True)
    output = destination / f"Iris-{version}-windows-x64.zip"
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory(dir=destination, prefix="iris-build-") as work:
        stage = Path(work)
        windows = Path(os.environ["SystemRoot"])
        system_path = os.pathsep.join((str(windows / "System32"), str(windows)))
        prefix = Path(sys.base_prefix)
        build_path = os.pathsep.join((str(prefix / "Library/bin"), str(prefix), system_path))
        subprocess.run(
            [sys.executable, "-I", "-m", "PyInstaller", ROOT / "scripts/iris_windows.spec"],
            cwd=stage, check=True,
            env={**os.environ, "PATH": build_path, "PYINSTALLER_CONFIG_DIR": str(stage / "cache")},
        )
        bundle = stage / "dist/Iris"
        check_bundle(bundle)
        include_guide(bundle)
        notices(bundle / "notices")
        archive = stage / output.name
        extracted = stage / "解压 测试"
        with ZipFile(archive, "x", compression=ZIP_DEFLATED) as package:
            for file in sorted(bundle.rglob("*")):
                if file.is_file():
                    package.write(file, file.relative_to(bundle.parent))
        with ZipFile(archive) as package:
            package.extractall(extracted)
        # Run from the extracted ZIP with no PATH entries from the developer environment.
        subprocess.run(
            [extracted / "Iris/Iris.exe", "--smoke-test"], cwd=extracted, check=True, timeout=40,
            env={"SystemRoot": str(windows), "PATH": system_path, "TMP": work, "TEMP": work,
                 "QT_OPENGL": "software", "CUDA_VISIBLE_DEVICES": "-1", "HF_HUB_OFFLINE": "1"},
        )
        # Windows rename refuses to overwrite a file even if it appeared during the build.
        archive.rename(output)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    result = build(parser.parse_args().output_dir)
    print(result)
    with result.open("rb") as stream:
        print("SHA-256", hashlib.file_digest(stream, "sha256").hexdigest())
