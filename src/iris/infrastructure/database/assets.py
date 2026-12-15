"""Short, per-call SQLite transactions for import reservations and publication."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID, uuid4

from iris.domain.assets import (
    Asset, AssetOrder, AssetPage, ImageInfo, ImportOperation, ImportReservation,
)
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import check_identity, transaction
from iris.infrastructure.storage.library import library_access

_OPERATIONS = """
    SELECT a.*, o.id AS operation_id, o.staged_path, o.target_path, o.state, o.error,
           o.updated_at
    FROM file_operations AS o JOIN assets AS a ON a.id = o.asset_id
"""


def _asset(row: sqlite3.Row) -> Asset:
    image = ImageInfo(
        name=row["name"],
        sha256=row["sha256"],
        format=row["format"],
        width=row["width"],
        height=row["height"],
        byte_size=row["byte_size"],
    )
    if row["relative_path"] != image.relative_path.as_posix():
        raise LibraryError("原图路径与素材指纹不一致。")
    return Asset(
        id=UUID(row["id"]),
        image=image,
        created_at=datetime.fromisoformat(row["created_at"]),
        imported_at=datetime.fromisoformat(row["imported_at"]) if row["imported_at"] else None,
    )


def _operation(row: sqlite3.Row) -> ImportOperation:
    operation = ImportOperation(
        id=UUID(row["operation_id"]),
        asset=_asset(row),
        state=row["state"],
        error=row["error"],
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )
    if (
        row["staged_path"] != operation.staged_path.as_posix()
        or row["target_path"] != operation.target_path.as_posix()
    ):
        raise LibraryError("导入日志含有无效路径。")
    return operation


def _get_operation(db: sqlite3.Connection, operation_id: UUID) -> ImportOperation:
    row = db.execute(_OPERATIONS + " WHERE o.id = ?", (str(operation_id),)).fetchone()
    if row is None:
        raise LibraryError("找不到导入操作。")
    return _operation(row)


class SQLiteAssetRepository:
    def __init__(self, library: Library) -> None:
        self.library = library

    @contextmanager
    def _connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        root = self.library.root
        try:
            with library_access(root) as library:
                if library.id != self.library.id:
                    raise LibraryError("素材库已被替换，请重新打开。")
                with transaction(root / "library.db", write=write) as db:
                    check_identity(db, self.library.id)
                    db.row_factory = sqlite3.Row
                    yield db
        except (OSError, sqlite3.Error, ValueError) as exc:
            raise LibraryError("无法访问素材库或导入记录。") from exc

    def list_assets(self, order: AssetOrder, offset: int, limit: int) -> AssetPage:
        # Only fixed SQL fragments can enter ORDER BY. UUID breaks ties across pages.
        sort = {
            "newest": "imported_at DESC",
            "oldest": "imported_at ASC",
            "name": "name COLLATE NOCASE ASC",
            "size": "byte_size DESC",
        }.get(order)
        if sort is None or offset < 0 or not 1 <= limit <= 500:
            raise ValueError("无效的素材排序或分页参数。")
        with self._connect() as db:
            total = db.execute(
                "SELECT count(*) FROM assets WHERE imported_at IS NOT NULL"
            ).fetchone()[0]
            rows = db.execute(
                "SELECT * FROM assets WHERE imported_at IS NOT NULL "
                f"ORDER BY {sort}, id LIMIT ? OFFSET ?", (limit, offset),
            )
            return AssetPage(tuple(_asset(row) for row in rows), total)

    def reserve(self, image: ImageInfo) -> ImportReservation:
        with self._connect(write=True) as db:
            # BEGIN IMMEDIATE serializes the decision and both inserts across writers.
            row = db.execute("SELECT * FROM assets WHERE sha256 = ?", (image.sha256,)).fetchone()
            now = datetime.now(UTC)
            if row is None:
                asset = Asset(uuid4(), image, now, None)
                db.execute(
                    """
                    INSERT INTO assets (id, sha256, relative_path, name, format, width,
                                        height, byte_size, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(asset.id), image.sha256, image.relative_path.as_posix(),
                        image.name, image.format, image.width, image.height,
                        image.byte_size, now.isoformat(),
                    ),
                )
            else:
                asset = _asset(row)
                previous = db.execute(
                    _OPERATIONS + " WHERE o.asset_id = ? AND o.state IN ('pending', 'completed')",
                    (str(asset.id),),
                ).fetchone()
                if previous is not None:
                    operation = _operation(previous)
                    if (operation.state == "completed") != (asset.imported_at is not None):
                        raise LibraryError("素材可见状态与导入日志不一致。")
                    if operation.state == "completed":
                        return ImportReservation("duplicate", operation)
                    return ImportReservation("in_progress", operation)
                if asset.imported_at is not None:
                    raise LibraryError("已导入素材缺少完成记录。")

            operation = ImportOperation(uuid4(), asset, "pending", None, now)
            db.execute(
                """
                INSERT INTO file_operations (id, kind, asset_id, staged_path, target_path,
                                             state, updated_at)
                VALUES (?, 'import', ?, ?, ?, 'pending', ?)
                """,
                (
                    str(operation.id), str(asset.id), operation.staged_path.as_posix(),
                    operation.target_path.as_posix(), now.isoformat(),
                ),
            )
            return ImportReservation("reserved", operation)

    def get_operation(self, operation_id: UUID) -> ImportOperation:
        with self._connect() as db:
            return _get_operation(db, operation_id)

    def pending_imports(self) -> list[ImportOperation]:
        with self._connect() as db:
            rows = db.execute(_OPERATIONS + " WHERE o.state = 'pending' ORDER BY o.updated_at, o.id")
            return [_operation(row) for row in rows]

    def finish(self, operation: ImportOperation, error: str | None) -> ImportOperation:
        state = "failed" if error is not None else "completed"
        with self._connect(write=True) as db:
            current = _get_operation(db, operation.id)
            if current.state == state and current.error == error:
                return current
            if current.state != "pending" or current != operation:
                raise LibraryError("导入操作已变化，无法更新。")
            now = datetime.now(UTC).isoformat()
            db.execute(
                "UPDATE file_operations SET state = ?, error = ?, updated_at = ? WHERE id = ?",
                (state, error, now, str(current.id)),
            )
            if state == "completed":
                db.execute(
                    "UPDATE assets SET imported_at = ? WHERE id = ?",
                    (now, str(current.asset.id)),
                )
            return _get_operation(db, operation.id)

    def get_asset(self, asset_id: UUID) -> Asset | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM assets WHERE id = ? AND imported_at IS NOT NULL",
                (str(asset_id),),
            ).fetchone()
            return _asset(row) if row is not None else None

    def find_by_sha256(self, sha256: str) -> Asset | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM assets WHERE sha256 = ? AND imported_at IS NOT NULL",
                (sha256,),
            ).fetchone()
            return _asset(row) if row is not None else None
