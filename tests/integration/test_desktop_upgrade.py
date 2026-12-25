"""Consent, portable backups and migration guards at the desktop service boundary."""

import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.infrastructure.database import library as database
from iris.infrastructure.storage.library import LibraryBusyError, encoding_access, import_access
from iris.services import AssetService, BackupCancelled, BackupProgress, BackupService
from iris.services.library import LibraryService, LibraryUpgrade


def legacy(root: Path, version: int = 9) -> Library:
    """Generate the actual older schemas, with one published image where supported."""
    library = LibraryService().create(root)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            database._migrate_0_to_1(db, library.id)
            for n in range(1, version):
                getattr(database, f"_migrate_{n}_to_{n + 1}")(db)
        (root / "library.db").write_bytes(db.serialize())
    if version >= 2:
        source = root.parent / "练习.png"
        with Image.new("RGB", (24, 16), "teal") as image:
            image.save(source)
        info = AssetService.inspect(source)
        target = root / info.relative_path
        target.parent.mkdir()
        target.write_bytes(source.read_bytes())
        key, op, timestamp = str(uuid4()), str(uuid4()), "2026-12-21T11:00:00+08:00"
        with database.transaction(root / "library.db", write=True) as conn:
            conn.execute("""
                INSERT INTO assets(id, sha256, relative_path, name, format, width, height,
                    byte_size, created_at, imported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (key, info.sha256, info.relative_path.as_posix(), info.name, info.format,
                  info.width, info.height, info.byte_size, timestamp, timestamp))
            conn.execute("""
                INSERT INTO file_operations VALUES (?, 'import', ?, ?, ?, 'completed', NULL, ?)
            """, (op, key, f"staging/{op}.part", info.relative_path.as_posix(), timestamp))
    return library


def snapshot(root: Path) -> dict[Path, bytes | None]:
    return {p.relative_to(root): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


@pytest.mark.parametrize("version", range(1, database.SCHEMA_VERSION))
def test_old_library_stays_unchanged_until_confirmation(tmp_path: Path, version: int) -> None:
    root = tmp_path / "旧库.irislib"
    library = legacy(root, version)
    before = snapshot(root)
    request = LibraryService.open_desktop(root)
    assert request == LibraryUpgrade(library, version, database.SCHEMA_VERSION)
    assert LibraryService.open_desktop(root, expected_id=library.id) == request
    assert snapshot(root) == before
    backup = tmp_path / "升级前备份"
    assert LibraryService.open_desktop(root, confirmed=request, backup=backup) == library
    assert LibraryService.open_desktop(root) == library
    prior, = (root / "backups").glob("*.db")
    assert database.inspect_database(prior, library.id) == version
    service = BackupService()
    report = service.verify(backup)
    assert report.library_id == library.id and report.schema_version == version
    assert report.count == (1 if version > 1 else 0)
    restored = service.restore(backup, tmp_path / "隔离恢复")
    assert restored.schema_version == database.SCHEMA_VERSION
    copy = LibraryService().open(restored.root)
    assert AssetService(copy).list_assets() == AssetService(library).list_assets()
    assert service.verify(backup) == report


def test_pending_import_only_recovers_after_confirmation(tmp_path: Path) -> None:
    root = legacy(tmp_path / "旧库", 12).root
    with database.transaction(root / "library.db", write=True) as db:
        db.execute("UPDATE assets SET imported_at = NULL")
        db.execute("UPDATE file_operations SET state = 'pending'")
    notices = []
    before = snapshot(root)
    request = LibraryService.open_desktop(root, on_recovery=notices.append)
    assert isinstance(request, LibraryUpgrade) and not request.can_backup
    with pytest.raises(LibraryError, match="未完成"):
        LibraryService.open_desktop(root, confirmed=request, backup=tmp_path / "备份")
    assert snapshot(root) == before and not notices
    opened = LibraryService.open_desktop(root, confirmed=request, on_recovery=notices.append)
    assert isinstance(opened, Library) and AssetService(opened).list_assets().total == 1
    assert len(notices) == 1


@pytest.mark.parametrize("change", ["replacement", "schema", "wrong_path", "startup"])
def test_stale_confirmation_cannot_migrate_a_different_source(tmp_path: Path, change: str) -> None:
    root = legacy(tmp_path / "原路径").root
    request = LibraryService.open_desktop(root)
    expected = None
    if change == "replacement":
        root.rename(tmp_path / "已搬走")
        legacy(root)
    elif change == "schema":
        with database.transaction(root / "library.db", write=True) as db:
            database._migrate_9_to_10(db)
    elif change == "wrong_path":
        root = legacy(tmp_path / "另一库").root
    else:
        expected = uuid4()
    before = snapshot(tmp_path)
    with pytest.raises(LibraryError):
        LibraryService.open_desktop(root, confirmed=request, backup=tmp_path / "备份", expected_id=expected)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("change", ["database_id", "schema"])
def test_migration_transaction_rechecks_identity_and_version(tmp_path: Path, change: str) -> None:
    root = legacy(tmp_path / "旧库").root
    request = LibraryService.open_desktop(root)
    before = snapshot(root)
    changed = []

    def external_writer(progress: BackupProgress) -> None:
        # A different SQLite client might not honour the Iris manifest lock.
        if progress.stage == "正在升级素材库":
            with database.transaction(root / "library.db", write=True) as db:
                if change == "database_id":
                    db.execute("UPDATE library_metadata SET library_id = ?", (str(uuid4()),))
                else:
                    database._migrate_9_to_10(db)
            changed.append((root / "library.db").read_bytes())

    with pytest.raises(LibraryError, match="数据库与素材库标识不一致|数据库版本已变化"):
        LibraryService.open_desktop(root, confirmed=request, on_progress=external_writer)
    assert changed and snapshot(root) == {**before, Path("library.db"): changed[0]}


@pytest.mark.parametrize("stage", ["正在复制并校验原图", "正在升级素材库"])
def test_cancel_before_migration_keeps_original(tmp_path: Path, stage: str) -> None:
    root = legacy(tmp_path / "旧库").root
    request = LibraryService.open_desktop(root)
    before = snapshot(root)
    backup = tmp_path / "备份"
    stop = Event()

    def cancel(progress: BackupProgress) -> None:
        if progress.stage == stage:
            stop.set()

    with pytest.raises(BackupCancelled):
        LibraryService.open_desktop(root, confirmed=request, backup=backup, cancel=stop, on_progress=cancel)
    assert snapshot(root) == before
    if stage == "正在升级素材库":
        assert BackupService().verify(backup).schema_version == 9
    else:
        assert not backup.exists()


def test_published_backup_must_pass_independent_verification(tmp_path: Path) -> None:
    root = legacy(tmp_path / "旧库").root
    request = LibraryService.open_desktop(root)
    before = snapshot(root)
    backup = tmp_path / "备份"

    def damage(progress: BackupProgress) -> None:
        if progress.stage == "正在校验备份清单":
            (backup / "snapshot.db").write_bytes(b"broken")

    with pytest.raises(LibraryError, match="校验失败"):
        LibraryService.open_desktop(root, confirmed=request, backup=backup, on_progress=damage)
    assert snapshot(root) == before


def test_busy_or_nonempty_target_never_starts_migration(tmp_path: Path) -> None:
    library = legacy(tmp_path / "旧库")
    request = LibraryService.open_desktop(library.root)
    occupied = tmp_path / "非空"
    occupied.mkdir()
    (occupied / "保留文件").write_bytes(b"keep")
    before = snapshot(tmp_path)
    for lock in (import_access, encoding_access):
        with lock(library), pytest.raises(LibraryBusyError):
            LibraryService.open_desktop(library.root, confirmed=request, backup=tmp_path / "新备份")
    with pytest.raises(LibraryError, match="非空"):
        LibraryService.open_desktop(library.root, confirmed=request, backup=occupied)
    assert snapshot(tmp_path) == before
