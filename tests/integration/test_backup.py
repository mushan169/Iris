"""Portable backup safety, interruption and migration on disposable libraries."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import SCHEMA_VERSION, transaction
from iris.infrastructure.storage.library import LibraryBusyError, encoding_access, import_access
from iris.services import (
    AssetQuery, AssetService, BackupCancelled, BackupProgress, BackupService, Board, BoardItem,
    BoardService, FolderService, ImageRegion, ImageService, ImportService, LibraryService, MetadataPatch,
    MetadataService, SmartFolderService, TrashService,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    library = LibraryService().create(tmp_path / "源库.irislib", "绘画与色彩")
    for color in ("purple", "teal"):
        path = tmp_path / f"{color}.png"
        with Image.new("RGB", (50, 36), color) as image:
            image.save(path)
        assert ImportService(library).import_file(path).status == "imported"
    return library


def _hashes(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def _reindex(backup: Path, **changes: object) -> None:
    path = backup / "backup.json"
    index = json.loads(path.read_bytes())
    index.update(changes)
    index["files"]["snapshot.db"] = hashlib.sha256((backup / "snapshot.db").read_bytes()).hexdigest()
    path.write_text(json.dumps(index), encoding="utf-8")


def test_round_trip_keeps_trash_annotations_boards_and_rebuilds_cache(
    library: Library, tmp_path: Path,
) -> None:
    service = BackupService()
    first, second = AssetService(library).list_assets().items
    folders = FolderService(library)
    folder = folders.create("色彩参考")
    folders.add_assets(folder.id, [first.id])
    meta = MetadataService(library)
    meta.update([first.id], MetadataPatch(add_tags=("剪影",), rating=4, note="光影"))
    saved = meta.read([first.id])
    rule = SmartFolderService(library).create("高分", AssetQuery(rating=4), folder_id=folder.id)
    board = BoardService(library).save(Board(uuid4(), "构图", 0, (
        BoardItem(uuid4(), second.id, 4, -2, 1, 30, 0, stretch_x=-1.5, stretch_y=0.75),
        BoardItem(uuid4(), second.id, 10, 20, 2, -30, 1, region=ImageRegion(7, 10, 50, 36)),
    )))
    thumb = ImageService(library).thumbnail(first.id)
    TrashService(library).move_to_trash([second.id])
    (library.root / "indexes" / "cache").write_bytes(b"discardable")
    source = _hashes(library.root)
    out = tmp_path / "备份"
    out.mkdir()
    report = service.create(library, out)
    assert report.count == 2 and report.total_bytes == first.image.byte_size + second.image.byte_size
    assert source == _hashes(library.root)
    assert {p.name for p in out.iterdir()} == {"library.json", "snapshot.db", "backup.json", "assets"}
    assert (out / "library.json").read_bytes() == (library.root / "library.json").read_bytes()
    before = _hashes(out)
    with pytest.raises(LibraryError):
        LibraryService().open(out)
    assert service.verify(out) == report
    meta.update([first.id], MetadataPatch(note="备份后的修改"))
    copy = service.restore(out, tmp_path / "副本.irislib")
    assert _hashes(out) == before
    restored = LibraryService().open(copy.root)
    assert restored.id == library.id == copy.library_id and restored.name == library.name
    assert not any((copy.root / "thumbnails" / "small").iterdir())
    assert not any((copy.root / "indexes").iterdir())
    assert ImageService(restored).thumbnail(first.id) == thumb
    assert any((copy.root / "thumbnails" / "small").iterdir())
    assert MetadataService(restored).read([first.id]) == saved != meta.read([first.id])
    assert SmartFolderService(restored).list_assets(rule.id).items == (first,)
    assert BoardService(restored).get(board.id) == BoardService(library).get(board.id)
    assert BoardService(restored).get(board.id).items[0].status == "trashed"
    assert TrashService(restored).restore([second.id]) == 1
    assert BoardService(restored).get(board.id) == board
    assert AssetService(library).list_assets(trashed=True).total == 1
    for asset in (first, second):
        assert (copy.root / asset.image.relative_path).read_bytes() == (tmp_path / asset.image.name).read_bytes()


def _remove_personal_palettes(db: sqlite3.Connection) -> None:
    db.execute("DROP TABLE saved_swatches")
    db.execute("DROP TABLE saved_palettes")
    db.execute("DROP TABLE palette_groups")


@pytest.mark.parametrize("version", [11, 12, 13])
def test_restore_board_keeps_original_layout_and_snapshot(library: Library, tmp_path: Path, version: int) -> None:
    service = BackupService()
    asset = AssetService(library).list_assets().items[0]
    item = BoardItem(uuid4(), asset.id, 4, -2, 2.75, 30, 0)
    board = BoardService(library).save(Board(uuid4(), "构图", 0, (item,)))
    backup = service.create(library, tmp_path / f"v{version}").root
    with transaction(backup / "snapshot.db", write=True) as db:
        db.execute("DROP TABLE board_regions")
        if version < 13:
            _remove_personal_palettes(db)
        if version == 11:
            db.execute("ALTER TABLE board_items DROP COLUMN stretch_x")
            db.execute("ALTER TABLE board_items DROP COLUMN stretch_y")
        db.execute(f"PRAGMA user_version = {version}")
    _reindex(backup, schema_version=version)
    before = _hashes(backup)
    assert service.verify(backup).schema_version == version
    result = service.restore(backup, tmp_path / "升级副本")
    assert result.schema_version == SCHEMA_VERSION
    assert _hashes(backup) == before
    assert BoardService(LibraryService().open(result.root)).get(board.id) == board


def test_empty_library_and_older_schema_upgrade_copy_only(library: Library, tmp_path: Path) -> None:
    service = BackupService()
    empty = LibraryService().create(tmp_path / "empty")
    assert service.create(empty, tmp_path / "zero").count == 0
    assert service.restore(tmp_path / "zero", tmp_path / "clean").count == 0
    backup = service.create(library, tmp_path / "legacy").root
    with transaction(backup / "snapshot.db", write=True) as db:
        db.execute("DROP TABLE board_regions")
        _remove_personal_palettes(db)
        db.execute("DROP TABLE import_targets")
        db.execute("DROP TABLE board_items")
        db.execute("DROP TABLE boards")
        db.execute("DROP TABLE smart_folders")
        db.execute("PRAGMA user_version = 8")
    _reindex(backup, schema_version=8)
    before = _hashes(backup)
    assert service.verify(backup).schema_version == 8
    stop = Event()
    destination = tmp_path / "取消升级"
    destination.mkdir()

    def interrupt_upgrade(progress: BackupProgress) -> None:
        if progress.stage == "正在检查数据库完整性" and list((destination / "backups").glob("*.db")):
            stop.set()

    with pytest.raises(BackupCancelled):
        service.restore(backup, destination, cancel=stop, on_progress=interrupt_upgrade)
    assert not list(destination.iterdir())
    result = service.restore(backup, tmp_path / "升级副本")
    assert result.schema_version == SCHEMA_VERSION
    assert _hashes(backup) == before
    migrated = LibraryService().open(result.root)
    assert AssetService(migrated).list_assets() == AssetService(library).list_assets()
    assert SmartFolderService(migrated).list_folders() == ()
    old, = (result.root / "backups").glob("library-v8-*.db")
    with transaction(old, write=False) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (8,)


@pytest.mark.parametrize("damage", [
    "original", "missing", "unknown", "snapshot", "identity", "version", "path", "log", "pending",
    "journal", "duplicate", "manifest", "linked", "foreign", "purge", "time", "completed", "region",
])
def test_reject_corruption_even_with_recomputed_digest(
    library: Library, tmp_path: Path, damage: str,
) -> None:
    service = BackupService()
    asset = AssetService(library).list_assets().items[0]
    if damage == "region":
        item = BoardItem(uuid4(), asset.id, 0, 0, 1, 0, 0, region=ImageRegion(0, 0, 50, 36))
        BoardService(library).save(Board(uuid4(), "局部", 0, (item,)))
    backup = service.create(library, tmp_path / "backup").root
    file = backup / asset.image.relative_path
    index = backup / "backup.json"
    db_path = backup / "snapshot.db"
    if damage == "original":
        file.write_bytes(b"?" * file.stat().st_size)
    elif damage == "missing":
        file.unlink()
    elif damage == "unknown":
        (file.parent / "untracked.png").write_bytes(b"?")
    elif damage == "snapshot":
        db_path.write_bytes(db_path.read_bytes() + b"?")
    elif damage == "identity":
        (backup / "library.json").write_bytes(b"{}")
    elif damage == "journal":
        (backup / "snapshot.db-wal").touch()
    elif damage == "linked":
        (tmp_path / "other.png").hardlink_to(file)
    elif damage == "duplicate":
        index.write_bytes(b'{"files": {},' + index.read_bytes()[1:])
    elif damage == "manifest":
        data = json.loads(index.read_bytes())
        data["files"]["../outside"] = "0" * 64
        index.write_text(json.dumps(data), encoding="utf-8")
    else:
        with transaction(db_path, write=True) as db:
            if damage == "path":
                db.execute("UPDATE assets SET relative_path = ? WHERE id = ?", ("../outside", str(asset.id)))
            elif damage == "log":
                db.execute("UPDATE file_operations SET staged_path = ? WHERE asset_id = ?",
                           ("../outside", str(asset.id)))
            elif damage == "version":
                db.execute("PRAGMA user_version = 99")
            elif damage == "foreign":
                db.execute("UPDATE library_metadata SET library_id = ?", (str(uuid4()),))
            elif damage == "time":
                db.execute("UPDATE assets SET created_at = ?", ("损坏",))
            elif damage == "completed":
                db.execute("DELETE FROM file_operations")
            elif damage == "region":
                db.execute("UPDATE board_regions SET right_px = 51")
            elif damage == "purge":
                db.execute("INSERT INTO purge_operations VALUES (?, ?, ?, ?)",
                           (str(asset.id), asset.image.sha256, "now", "now"))
            else:
                db.execute("UPDATE file_operations SET state = 'pending'")
        _reindex(backup)
    before = _hashes(backup)
    dest = tmp_path / "new"
    with pytest.raises(LibraryError):
        service.verify(backup)
    with pytest.raises(LibraryError):
        service.restore(backup, dest)
    assert _hashes(backup) == before and not dest.exists() and not (tmp_path / "outside").exists()


def test_no_overwrite_or_nesting(library: Library, tmp_path: Path) -> None:
    service = BackupService()
    other = LibraryService().create(tmp_path / "other")
    eagle = tmp_path / "fake.library"
    eagle.mkdir()
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep").write_text("preserve")
    backup = service.create(library, tmp_path / "copy").root
    before = _hashes(tmp_path)
    for dest in (library.root, library.root / "backups", backup / "more", other.root / "staging",
                 occupied, other.root / "nonexistent", eagle / "sub", tmp_path / ".." / "escape"):
        with pytest.raises(LibraryError):
            service.create(library, dest)
        with pytest.raises(LibraryError):
            service.restore(backup, dest)
    assert _hashes(tmp_path) == before and not list(eagle.iterdir())


def test_foreign_file_added_during_backup_prevents_publication(library: Library, tmp_path: Path) -> None:
    dest = tmp_path / "shared"

    def create_unrelated(progress: BackupProgress) -> None:
        if progress.completed == 1 and progress.total == 2:
            (dest / "notes").write_bytes(b"other")

    with pytest.raises(LibraryError, match="未知文件"):
        BackupService().create(library, dest, on_progress=create_unrelated)
    assert list(dest.iterdir()) == [dest / "notes"]


@pytest.mark.parametrize("restore", [True, False])
def test_cancel_during_copy_preserves_existing_directory_and_other_files(
    library: Library, tmp_path: Path, restore: bool,
) -> None:
    service = BackupService()
    stop = Event()
    backup = service.create(library, tmp_path / "backup").root
    dest = tmp_path / "cancelled"
    dest.mkdir()

    def cancel(progress: BackupProgress) -> None:
        if progress.completed == 1 and progress.total == 2:
            (dest / "unrelated").write_bytes(b"other")
            stop.set()

    with pytest.raises(BackupCancelled, match="已取消"):
        if restore:
            service.restore(backup, dest, cancel=stop, on_progress=cancel)
        else:
            service.create(library, dest, cancel=stop, on_progress=cancel)
    assert list(dest.iterdir()) == [dest / "unrelated"]
    assert service.verify(backup).count == 2


@pytest.mark.parametrize("restore", [True, False])
def test_process_exit_mid_copy_never_publishes_partial_output(
    library: Library, tmp_path: Path, restore: bool,
) -> None:
    service = BackupService()
    source = service.create(library, tmp_path / "valid").root if restore else library.root
    before = _hashes(source)
    dest = tmp_path / "interrupted"
    script = """
import os, sys
from iris.services import LibraryService, BackupService
def interrupt(progress):
    if progress.completed == 1 and progress.total == 2:
        os._exit(73)
source, dest, mode = sys.argv[1:]
if mode == 'restore':
    BackupService().restore(source, dest, on_progress=interrupt)
else:
    BackupService().create(LibraryService().open(source), dest, on_progress=interrupt)
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    result = subprocess.run(
        [sys.executable, "-c", script, str(source), str(dest), "restore" if restore else "create"],
        env=env, timeout=30, check=False,
    )
    assert result.returncode == 73 and _hashes(source) == before
    assert len(list((dest / "assets").glob("*/*.png"))) == 1
    with pytest.raises(LibraryError):
        LibraryService().open(dest)
    with pytest.raises(LibraryError):
        service.verify(dest)
    assert not (dest / ("library.json" if restore else "backup.json")).exists()
    fresh = tmp_path / "retry"
    if restore:
        assert service.restore(source, fresh).count == 2
    else:
        assert service.create(library, fresh).count == 2


def test_writers_busy_missing_or_unregistered_originals_stop_creation(
    library: Library, tmp_path: Path,
) -> None:
    service = BackupService()
    dest = tmp_path / "backup"
    for lock in (import_access, encoding_access):
        with lock(library), pytest.raises(LibraryBusyError):
            service.create(library, dest)
        assert not dest.exists()
    path = library.root / AssetService(library).list_assets().items[0].image.relative_path
    path.rename(path.with_name("unknown.png"))
    with pytest.raises(LibraryError, match="未登记"):
        service.create(library, dest)
    assert not dest.exists()
    path.with_name("unknown.png").unlink()
    with pytest.raises(LibraryError, match="缺失"):
        service.create(library, dest)
    assert not dest.exists()


def test_metadata_writer_waits_until_originals_are_copied(library: Library, tmp_path: Path) -> None:
    service = BackupService()
    asset = AssetService(library).list_assets().items[0]
    ids = [asset.id]
    before = MetadataService(library).read(ids)
    copying, attempted, finished = Event(), Event(), Event()

    def update() -> None:
        assert copying.wait(5)
        attempted.set()
        MetadataService(library).update(ids, MetadataPatch(note="并发修改"))
        finished.set()

    def during_copy(progress: BackupProgress) -> None:
        if progress.completed == 1 and progress.total == 2:
            copying.set()
            assert attempted.wait(5)
            assert not finished.wait(0.1)

    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(update)
        backup = service.create(library, tmp_path / "frozen", on_progress=during_copy)
        writer.result(timeout=5)
    restored = service.restore(backup.root, tmp_path / "restored")
    metadata = MetadataService(LibraryService().open(restored.root))
    assert finished.is_set() and metadata.read(ids) == before != MetadataService(library).read(ids)
