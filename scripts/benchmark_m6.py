"""Measure end-to-end service calls against a disposable 10,000-image library."""

import argparse
import hashlib
import json
import math
import platform
import sqlite3
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import PIL
from PIL import Image

from iris.domain.assets import Asset
from iris.domain.library import Library
from iris.infrastructure.database.library import SCHEMA_VERSION, check_identity, transaction
from iris.services import (
    AssetQuery, AssetService, BackupService, ImportProgress, ImportService, LibraryService,
)

PAGE_SIZE = 96


def _generate(source: Path, count: int) -> dict[str, str]:
    source.mkdir()
    manifest = {}
    for i in range(count):
        prefix = "光影" if i % 10 == 0 else "构图"
        path = source / f"{prefix}-{i:05d}.png"
        with Image.new("RGB", (48, 32), (i >> 8, i & 255, 200)) as image:
            image.save(path)
        manifest[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return manifest


def _durations(samples: list[float]) -> dict[str, float]:
    values = sorted(samples)
    return {
        f"p{p}_ms": round(values[math.ceil(p * len(values) / 100) - 1], 3)
        for p in (50, 95)
    }


def _browse(service: AssetService, names: list[str]) -> tuple[list[Asset], dict[str, float]]:
    assets = []
    times = []
    for offset in range(0, len(names), PAGE_SIZE):
        start = perf_counter()
        page = service.list_assets(order="name", offset=offset, limit=PAGE_SIZE)
        times.append((perf_counter() - start) * 1000)
        actual = [asset.image.name for asset in page.items]
        if page.total != len(names) or actual != names[offset:offset + PAGE_SIZE]:
            raise RuntimeError(f"Page mismatch at offset {offset}")
        assets.extend(page.items)
    return assets, {
        "pages": len(times), "first_ms": round(times[0], 3),
        "sum_ms": round(sum(times), 3), **_durations(times),
    }


def _search(
    service: AssetService, names: list[str], rounds: int,
) -> dict[str, dict[str, float]]:
    cases = {
        "common": AssetQuery(text="光影", field="name"),
        "unique": AssetQuery(text=names[-1], field="name"),
        "absent": AssetQuery(text="不存在"),
    }
    expected = {key: [n for n in names if q.text in n] for key, q in cases.items()}
    times: dict[str, list[float]] = {key: [] for key in cases}
    for _ in range(rounds):
        for key, query in cases.items():
            start = perf_counter()
            page = service.list_assets(order="name", query=query, limit=PAGE_SIZE)
            times[key].append((perf_counter() - start) * 1000)
            actual = [asset.image.name for asset in page.items]
            if page.total != len(expected[key]) or actual != expected[key][:PAGE_SIZE]:
                raise RuntimeError(f"Search mismatch for {key}")
    return {k: {"hits": len(expected[k]), **_durations(t)} for k, t in times.items()}


def _audit(
    library: Library, source: Path, manifest: dict[str, str], assets: list[Asset],
) -> dict[str, int]:
    root = library.root
    database = root / "library.db"
    with transaction(database, write=False) as db:
        check_identity(db, library.id)
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("Database integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Foreign key check failed")
        rows = db.execute("SELECT asset_id, state, target_path FROM file_operations").fetchall()
    expected = {(str(a.id), "completed", a.image.relative_path.as_posix()) for a in assets}
    if len(rows) != len(manifest) or set(rows) != expected:
        raise RuntimeError("Unexpected import journal")
    if any((root / "staging").iterdir()):
        raise RuntimeError("Unfinished staged files")
    originals = {p for p in (root / "assets").rglob("*") if p.is_file()}
    if originals != {root / a.image.relative_path for a in assets}:
        raise RuntimeError("Unexpected original files")
    for asset in assets:
        info = asset.image
        digest = manifest[info.name]
        if digest != info.sha256:
            raise RuntimeError("Unexpected asset digest")
        for path in (source / info.name, root / info.relative_path):
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise RuntimeError("Source or original changed")
    return {
        "originals": len(originals), "completed": len(rows), "db_bytes": database.stat().st_size,
    }


def _backup(
    library: Library, source: Path, manifest: dict[str, str], assets: list[Asset],
) -> dict[str, object]:
    service = BackupService()
    target = library.root.parent / "备份"
    destination = library.root.parent / "恢复.irislib"
    print("Creating backup", file=sys.stderr, flush=True)
    start = perf_counter()
    created = service.create(library, target)
    create_s = perf_counter() - start
    if (
        created.root != target or created.library_id != library.id or created.name != library.name
        or created.count != len(manifest) or created.schema_version != SCHEMA_VERSION
        or created.total_bytes != sum(a.image.byte_size for a in assets)
    ):
        raise RuntimeError("Backup report does not match library")
    print(f"Created in {create_s:.3f}s, verifying", file=sys.stderr, flush=True)
    start = perf_counter()
    verified = service.verify(target)
    verify_s = perf_counter() - start
    if verified != created:
        raise RuntimeError("Backup verification report changed")
    print(f"Verified in {verify_s:.3f}s, restoring", file=sys.stderr, flush=True)
    start = perf_counter()
    restored = service.restore(target, destination)
    restore_s = perf_counter() - start
    if restored != replace(created, root=destination):
        raise RuntimeError("Restore report changed")
    print(f"Restored in {restore_s:.3f}s, checking library", file=sys.stderr, flush=True)
    opened = LibraryService().open(destination)
    if opened != replace(library, root=destination):
        raise RuntimeError("Restored library identity changed")
    copies, _ = _browse(AssetService(opened), sorted(manifest))
    if copies != assets:
        raise RuntimeError("Restored asset metadata changed")
    return {
        "create_s": round(create_s, 3), "verify_s": round(verify_s, 3),
        "restore_s": round(restore_s, 3), "original_bytes": restored.total_bytes,
        "schema_version": restored.schema_version,
        "audit": _audit(opened, source, manifest, copies),
    }


def run(count: int = 10_000, rounds: int = 30, *, backup: bool = False) -> dict[str, object]:
    if not 1 <= count <= 10_000 or not 1 <= rounds <= 100:
        raise ValueError("Expected 1..10000 images and 1..100 rounds")
    with TemporaryDirectory(prefix="iris-m6-") as temp:
        root = Path(temp)
        source = root / "输入"
        manifest = _generate(source, count)
        library = LibraryService().create(root / "参考.irislib")
        import_start = perf_counter()

        def progress(event: ImportProgress) -> None:
            if event.result.status != "imported":
                raise RuntimeError(f"Import {event.result.status}: {event.result.error}")
            if event.processed % 500 == 0 or event.processed == count:
                elapsed = perf_counter() - import_start
                print(f"{event.processed}/{count} in {elapsed:.2f}s", file=sys.stderr, flush=True)

        report = ImportService(library).import_paths(source, on_progress=progress)
        import_s = perf_counter() - import_start
        if report.cancelled or report.total != count or len(report.results) != count:
            raise RuntimeError("Incomplete import")
        source = source.rename(root / "已移动")
        reopen_start = perf_counter()
        opened = LibraryService().open(library.root)
        reopen_ms = (perf_counter() - reopen_start) * 1000
        if opened != library:
            raise RuntimeError("Library identity changed")
        service = AssetService(opened)
        names = sorted(manifest)
        assets, pages = _browse(service, names)
        results: dict[str, object] = {
            "platform": platform.platform(), "python": platform.python_version(),
            "pillow": PIL.__version__, "sqlite": sqlite3.sqlite_version,
            "input_sha256": hashlib.sha256(
                json.dumps(manifest, sort_keys=True).encode()
            ).hexdigest(),
            "count": count, "rounds": rounds, "import_s": round(import_s, 3),
            "reopen_ms": round(reopen_ms, 3), "browse": pages,
            "search": _search(service, names, rounds),
            "audit": _audit(opened, source, manifest, assets),
        }
        if backup:
            results["backup"] = _backup(opened, source, manifest, assets)
        return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=10_000)
    parser.add_argument("--rounds", type=int, default=30)
    parser.add_argument("--backup", action="store_true", help="Create, verify and restore a backup")
    args = parser.parse_args()
    print(json.dumps(run(args.count, args.rounds, backup=args.backup), indent=2))
