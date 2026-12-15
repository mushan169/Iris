"""Run the M1 acceptance scenario on disposable synthetic data only."""

import argparse
import hashlib
import json
import os
import platform
import sqlite3
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from multiprocessing import get_context
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter

import PIL
import PySide6
from PIL import Image, ImageDraw

from iris.infrastructure.database.library import check_identity, transaction
from iris.services import ImportReport, ImportService
from scripts._m1_desktop import Session, run_desktop

EXTENSIONS = ("jpg", "png", "webp", "bmp")
SIZES = ((640, 480), (768, 1024), (960, 960), (1280, 720))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sources(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): digest(p) for p in folder.rglob("*") if p.is_file()}


def generate(folder: Path, count: int) -> dict[str, str]:
    """Vary resolution independently of encoding. Include four bad inputs before valid ones."""
    rng = Random(105)
    for i in range(count):
        ext = EXTENSIONS[i % 4]
        width, height = SIZES[(i // 4) % 4]
        group = folder / f"参考 {i // 100:02}"
        group.mkdir(parents=True, exist_ok=True)
        path = group / f"色块-{i:04}.{ext}"
        with Image.new("RGB", (width, height), rng.getrandbits(24)) as image:
            draw = ImageDraw.Draw(image, "RGBA")
            for _ in range(40):
                points = [(rng.randrange(width), rng.randrange(height)) for _ in range(3)]
                draw.polygon(points, fill=(*rng.randbytes(3), 110))
            image.save(path)
        if i < 4:
            data = path.read_bytes()
            (folder / f"损坏-{i}.{ext}").write_bytes(data[:16])
            copies = folder / "重复"
            copies.mkdir(exist_ok=True)
            (copies / f"改名-{i}.{ext}").write_bytes(data)
    return sources(folder)


def check_report(
    report: ImportReport, expected: dict[str, str], *, replay: bool = False
) -> dict[str, int]:
    outcomes = Counter(item.status for item in report.results)
    expected_counts = Counter(failed=4, duplicate=len(expected) - 4 if replay else 4)
    if not replay:
        expected_counts["imported"] = len(expected) - 8
    if report.cancelled or report.total != len(expected) or outcomes != expected_counts:
        raise RuntimeError(f"Unexpected import totals: {outcomes}")
    by_name = {Path(name).name: sha for name, sha in expected.items()}
    seen: set[str] = set()
    for item in report.results:
        if item.source is None or item.source.name in seen:
            raise RuntimeError("Missing or repeated input in report")
        name = item.source.name
        seen.add(name)
        if name.startswith("损坏-"):
            if item.status != "failed" or item.error != "invalid_image":
                raise RuntimeError(f"Unexpected handling of {name}")
        else:
            status = "duplicate" if replay or name.startswith("改名-") else "imported"
            if (
                item.status != status or not item.operation
                or item.operation.asset.image.sha256 != by_name[name]
            ):
                raise RuntimeError(f"Incorrect result for {name}")
    if seen != set(by_name):
        raise RuntimeError("Not all input names were reported")
    return dict(outcomes)


def audit(session: Session, expected: dict[str, str]) -> dict[str, int]:
    """Check closed-library bytes and SQLite independently of the desktop display."""
    root = session.library.root
    assets = session.assets
    unique = {Path(name).name: sha for name, sha in expected.items() if name.startswith("参考 ")}
    if len({a.id for a in assets}) != len(unique) or len(set(unique.values())) != len(unique):
        raise RuntimeError("Missing or repeated identity in the grid or input")
    if {a.image.name: a.image.sha256 for a in assets} != unique:
        raise RuntimeError("Original names or hashes differ from the input")
    originals = {root / a.image.relative_path for a in assets}
    if originals != {p for p in (root / "assets").rglob("*") if p.is_file()}:
        raise RuntimeError("Extra or missing originals")
    for asset in assets:
        info = asset.image
        original = root / info.relative_path
        if original.stat().st_size != info.byte_size or digest(original) != info.sha256:
            raise RuntimeError(f"Original mismatch for {info.name}")
    if any((root / "staging").iterdir()):
        raise RuntimeError("Staging is not empty")
    thumbs = [p for p in (root / "thumbnails").rglob("*") if p.is_file()]
    if len(thumbs) != len(unique) or {p.stem for p in thumbs} != set(unique.values()):
        raise RuntimeError("Missing or extra thumbnail cache files")
    database = root / "library.db"
    with transaction(database, write=False) as db:
        check_identity(db, session.library.id)
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("SQLite foreign key check failed")
        if db.execute("SELECT COUNT(*) FROM assets").fetchone()[0] != len(unique):
            raise RuntimeError("Unexpected hidden assets")
        rows = db.execute("SELECT asset_id, state, target_path FROM file_operations").fetchall()
        wanted = {(str(a.id), "completed", a.image.relative_path.as_posix()) for a in assets}
        if len(rows) != len(wanted) or set(rows) != wanted:
            raise RuntimeError("Import journal differs from published assets")
    return {
        "originals": len(originals), "operations": len(rows), "cache_files": len(thumbs),
        "original_bytes": sum(a.image.byte_size for a in assets),
        "cache_bytes": sum(p.stat().st_size for p in thumbs), "db_bytes": database.stat().st_size,
    }


def signature(root: Path) -> tuple[str, str, dict[Path, int]]:
    """Detect database or manifest changes and unexpected thumbnail rewrites."""
    timestamps = {
        p.relative_to(root): p.stat().st_mtime_ns for p in (root / "thumbnails").rglob("*.png")
    }
    return digest(root / "library.json"), digest(root / "library.db"), timestamps


def run(count: int) -> dict[str, object]:
    output: dict[str, object] = {
        "environment": {
            "os": platform.platform(), "logical_cpus": os.cpu_count(),
            "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
            "pillow": PIL.__version__, "pyside6": PySide6.__version__,
        },
        "unique": count,
    }
    with TemporaryDirectory(prefix="iris-m1-") as temp:
        base = Path(temp)
        source = base / "输入"
        root = base / "光影.irislib"
        print(f"Generating {count} originals and 8 controls", file=sys.stderr, flush=True)
        start = perf_counter()
        expected = generate(source, count)
        output["generation_s"] = round(perf_counter() - start, 4)
        output["input_sha256"] = hashlib.sha256(
            json.dumps(expected, sort_keys=True).encode()
        ).hexdigest()
        baseline = None
        for phase in ("import", "restart", "move"):
            print(f"Starting {phase}", file=sys.stderr, flush=True)
            if phase == "move":
                destination = base / "绘画 #2"
                destination.mkdir()
                root = root.rename(destination / "新位置.irislib")
            # Destroy the complete process (including Qt, handles and caches) between phases.
            with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
                session = pool.submit(
                    run_desktop, root, count, source if phase == "import" else None
                ).result()
            if session.library.root != root or len(session.assets) != count:
                raise RuntimeError(f"{phase}: wrong library location or asset count")
            if baseline is None:
                if not session.report:
                    raise RuntimeError("Missing desktop import report")
                output["results"] = check_report(session.report, expected)
                baseline = session
                initial = signature(root)
                # The application must not depend on the source files remaining in place.
                source = source.rename(base / "原目录已移动")
            elif (
                session.library != replace(baseline.library, root=root)
                or session.assets != baseline.assets
                or signature(root) != initial
            ):
                raise RuntimeError(f"{phase}: identity, order or metadata changed")
            output[phase] = {**session.metrics, "audit": audit(session, expected)}
            print(f"{phase} passed: {session.metrics}", file=sys.stderr, flush=True)

        start = perf_counter()
        replay = ImportService(session.library).import_paths(source)
        output["replay_s"] = round(perf_counter() - start, 4)
        output["replay"] = check_report(replay, expected, replay=True)
        audit(session, expected)
        if sources(source) != expected or signature(root) != initial:
            raise RuntimeError("Replay changed source files or library state")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=1000, help="unique images, default 1000")
    args = parser.parse_args()
    if not 4 <= args.count <= 1000 or args.count % 4:
        parser.error("--count must be a multiple of four between 4 and 1000")
    print(json.dumps(run(args.count), indent=2))


if __name__ == "__main__":
    main()
