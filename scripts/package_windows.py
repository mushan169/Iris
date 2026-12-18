"""Build and smoke-test the unsigned, local-only Windows GUI candidate."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from importlib import metadata, util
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


def include_guide(bundle: Path) -> None:
    """Include only the offline user guide and the synthetic examples it references."""
    shutil.copyfile(ROOT / "docs/guide.md", bundle / "guide.md")
    images = bundle / "benchmarks"
    images.mkdir()
    for name in ("m6-after.png", "m6-create.png", "m6-restore.png"):
        shutil.copyfile(ROOT / "docs/benchmarks" / name, images / name)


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
