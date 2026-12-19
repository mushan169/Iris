"""Short, per-call SQLite transactions for import reservations and publication."""

import sqlite3
from datetime import UTC, datetime
from uuid import UUID, uuid4

from iris.domain.assets import (
    Asset, AssetOrder, AssetPage, AssetQuery, ImageInfo, ImportOperation, ImportReservation,
)
from iris.domain.library import LibraryError
from iris.infrastructure.database.access import LibraryRepository
from iris.infrastructure.database.folders import require_folder
from iris.infrastructure.database.search import asset_filter, fold_text

# Keep user notes out of grid, import journal and thumbnail reads.
_COLUMNS = (
    "a.id, a.sha256, a.relative_path, a.name, a.format, a.width, a.height, "
    "a.byte_size, a.created_at, a.imported_at, a.deleted_at"
)
_OPERATIONS = f"""
    SELECT {_COLUMNS}, o.id AS operation_id, o.staged_path, o.target_path, o.state, o.error,
           o.updated_at, t.folder_id
    FROM file_operations AS o JOIN assets AS a ON a.id = o.asset_id
    LEFT JOIN import_targets AS t ON t.operation_id = o.id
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
    image = image.stored(UUID(row["id"]), row["relative_path"])
    return Asset(
        id=UUID(row["id"]),
        image=image,
        created_at=datetime.fromisoformat(row["created_at"]),
        imported_at=datetime.fromisoformat(row["imported_at"]) if row["imported_at"] else None,
        deleted_at=datetime.fromisoformat(row["deleted_at"]) if row["deleted_at"] is not None else None,
    )


def _operation(row: sqlite3.Row) -> ImportOperation:
    operation = ImportOperation(
        id=UUID(row["operation_id"]),
        asset=_asset(row),
        state=row["state"],
        error=row["error"],
        updated_at=datetime.fromisoformat(row["updated_at"]),
        folder_id=UUID(row["folder_id"]) if row["folder_id"] is not None else None,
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


class SQLiteAssetRepository(LibraryRepository):
    def list_assets(
        self, order: AssetOrder, offset: int, limit: int, folder_id: UUID | None = None,
        query: AssetQuery = AssetQuery(), *, trashed: bool = False,
    ) -> AssetPage:
        # Only fixed SQL fragments can enter ORDER BY. UUID breaks ties across pages.
        sort = {
            "newest": "imported_at DESC",
            "oldest": "imported_at ASC",
            "name": "name COLLATE NOCASE ASC",
            "size": "byte_size DESC",
            "rating": "rating DESC",
        }.get(order)
        if (
            sort is None or type(offset) is not int or type(limit) is not int
            or not 0 <= offset <= 2**63 - 1 or not 1 <= limit <= 500
        ):
            raise ValueError("无效的素材排序或分页参数。")
        predicate, params = asset_filter(query, folder_id, trashed=trashed)
        source = f"FROM assets AS a WHERE {predicate}"
        with self._connect() as db:
            if query.text.strip():
                db.create_function("iris_fold", 1, fold_text, deterministic=True)
            total = db.execute(f"SELECT count(*) {source}", params).fetchone()[0]
            rows = db.execute(
                f"SELECT {_COLUMNS} {source} ORDER BY {sort}, id LIMIT ? OFFSET ?",
                (*params, limit, offset),
            )
            return AssetPage(tuple(_asset(row) for row in rows), total)

    def reserve(self, image: ImageInfo, folder_id: UUID | None = None) -> ImportReservation:
        with self._connect(write=True) as db:
            # BEGIN IMMEDIATE serializes the decision and both inserts across writers.
            row = db.execute(
                f"SELECT {_COLUMNS} FROM assets AS a WHERE sha256 = ? "
                "ORDER BY imported_at IS NULL, deleted_at IS NOT NULL, "
                "EXISTS (SELECT 1 FROM asset_folders WHERE asset_id = a.id AND folder_id = ?) DESC, "
                "deleted_at DESC, imported_at, id LIMIT 1",
                (image.sha256, str(folder_id) if folder_id else None),
            ).fetchone() if image.copy_id is None else None
            now = datetime.now(UTC)
            if row is None:
                asset = Asset(image.copy_id or uuid4(), image, now, None)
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

            if folder_id is not None:
                require_folder(db, folder_id)
            operation = ImportOperation(uuid4(), asset, "pending", None, now, folder_id)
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
            if folder_id is not None:
                db.execute(
                    "INSERT INTO import_targets(operation_id, folder_id) VALUES (?, ?)",
                    (str(operation.id), str(folder_id)),
                )
            return ImportReservation("reserved", operation)

    def get_operation(self, operation_id: UUID) -> ImportOperation:
        with self._connect() as db:
            return _get_operation(db, operation_id)

    def pending_imports(self) -> list[ImportOperation]:
        with self._connect() as db:
            rows = db.execute(_OPERATIONS + " WHERE o.state = 'pending' ORDER BY o.updated_at, o.id")
            return [_operation(row) for row in rows]

    def unassigned_imports(self) -> list[ImportOperation]:
        with self._connect() as db:
            rows = db.execute(_OPERATIONS + """
                WHERE t.operation_id IS NOT NULL AND o.state = 'completed'
                AND a.deleted_at IS NULL ORDER BY o.updated_at, o.id
            """)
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
            if current.folder_id is not None:
                # Publication, membership and journal cleanup share one commit. If the
                # original UUID disappeared, keep the intent for a user-selected retry.
                if state == "failed" or db.execute("""
                    INSERT INTO asset_folders(asset_id, folder_id)
                    SELECT ?, id FROM folders WHERE id = ?
                """, (str(current.asset.id), str(current.folder_id))).rowcount:
                    db.execute("DELETE FROM import_targets WHERE operation_id = ?", (str(current.id),))
            return _get_operation(db, operation.id)

    def get_asset(self, asset_id: UUID, *, trashed: bool = False) -> Asset | None:
        scope = "deleted_at IS NOT NULL" if trashed else "deleted_at IS NULL"
        with self._connect() as db:
            row = db.execute(
                f"SELECT {_COLUMNS} FROM assets AS a WHERE id = ? AND imported_at IS NOT NULL AND {scope}",
                (str(asset_id),),
            ).fetchone()
            return _asset(row) if row is not None else None

    def get_assets(self, ids: tuple[UUID, ...]) -> tuple[Asset, ...]:
        if not ids:
            return ()
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as db:
            rows = db.execute(
                f"SELECT {_COLUMNS} FROM assets AS a WHERE a.id IN ({placeholders}) "
                "AND a.imported_at IS NOT NULL AND a.deleted_at IS NULL",
                tuple(map(str, ids)),
            )
            found = {item.id: item for item in map(_asset, rows)}
        return tuple(found[key] for key in ids if key in found)

    def rename(self, asset_id: UUID, name: str) -> None:
        with self._connect(write=True) as db:
            if not db.execute(
                "UPDATE assets SET name = ? WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL",
                (name, str(asset_id)),
            ).rowcount:
                raise LibraryError("素材不可用，请刷新后重试。")

    def find_by_sha256(self, sha256: str) -> Asset | None:
        with self._connect() as db:
            row = db.execute(
                f"SELECT {_COLUMNS} FROM assets AS a WHERE sha256 = ? "
                "AND imported_at IS NOT NULL AND deleted_at IS NULL ORDER BY imported_at, id LIMIT 1",
                (sha256,),
            ).fetchone()
            return _asset(row) if row is not None else None
