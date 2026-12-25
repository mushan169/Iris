"""SQLite snapshots and the authoritative list of originals, including trash."""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import UUID

from iris.domain.assets import ImageInfo
from iris.domain.backup import BackupTask
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import SCHEMA_VERSION, check_identity, inspect_database, transaction


def snapshot(
    library: Library, target: Path, task: BackupTask, *, expected_version: int = SCHEMA_VERSION,
) -> None:
    def progress(status: int, remaining: int, total: int) -> None:
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise LibraryError("数据库正忙，请稍后重试。")
        task.progress("正在备份数据库", total - remaining, total)

    with transaction(library.root / "library.db", write=False) as db:
        if check_identity(db, library.id, allow_upgrade=True) != expected_version:
            raise LibraryError("数据库版本已变化，请重新打开素材库。")
        with closing(sqlite3.connect(target.as_uri() + "?mode=rw", uri=True)) as copy:
            db.backup(copy, pages=256, progress=progress)


def pending_files(db: sqlite3.Connection, version: int) -> bool:
    return bool(
        (version >= 2 and db.execute("SELECT 1 FROM file_operations WHERE state = 'pending'").fetchone())
        or (version >= 5 and db.execute("SELECT 1 FROM purge_operations").fetchone())
    )


def inventory(
    path: Path, library_id: UUID, task: BackupTask,
) -> tuple[int, dict[str, ImageInfo]]:
    task.progress("正在检查数据库完整性")
    version = inspect_database(path, library_id, full=True)
    originals: dict[str, ImageInfo] = {}
    if version == 1:
        return version, originals
    # Close even a partially iterated cursor before rollback removes the file on Windows.
    with transaction(path, write=False) as db, closing(db.cursor()) as rows:
        if pending_files(db, version):
            raise LibraryError("有未完成的文件操作，请先重新打开原素材库并完成恢复。")
        deleted = "deleted_at" if version >= 5 else "NULL"
        rows.execute(f"""
            SELECT id, name, sha256, format, width, height, byte_size, relative_path,
                   created_at, imported_at, {deleted}
            FROM assets ORDER BY relative_path
        """)
        for asset_id, name, digest, fmt, width, height, size, relative, created, imported, trashed in rows:
            task.check()
            image = ImageInfo(name, digest, fmt, width, height, size)
            if version >= 11:
                image = image.stored(UUID(asset_id), relative)
            if (not isinstance(asset_id, str) or str(UUID(asset_id)) != asset_id
                    or image.relative_path.as_posix() != relative):
                raise LibraryError("素材标识或原图路径与素材指纹不一致。")
            datetime.fromisoformat(created)
            if trashed is not None:
                datetime.fromisoformat(trashed)
            if imported is not None:
                datetime.fromisoformat(imported)
                originals[relative] = image
        completed: set[str] = set()
        for operation_id, staged, target, original, updated, state in rows.execute("""
            SELECT o.id, o.staged_path, o.target_path, a.relative_path, o.updated_at, o.state
            FROM file_operations o JOIN assets a ON a.id = o.asset_id
        """):
            task.check()
            if (not isinstance(operation_id, str) or staged != f"staging/{UUID(operation_id)}.part"
                    or target != original):
                raise LibraryError("导入日志含有无效路径。")
            datetime.fromisoformat(updated)
            if state == "completed":
                completed.add(target)
        if completed != originals.keys():
            raise LibraryError("已导入的原图与导入日志不符。")
    return version, originals
