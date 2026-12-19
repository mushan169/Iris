"""Transactional trash state and one durable intent per confirmed original."""

import sqlite3
from datetime import UTC, datetime
from uuid import UUID

from iris.domain.assets import Asset
from iris.domain.library import LibraryError
from iris.infrastructure.database.access import LibraryRepository
from iris.infrastructure.database.assets import _COLUMNS, _asset
from iris.infrastructure.database.folders import link_asset, require_folder, unlink_origin


def _entry(db: sqlite3.Connection, asset_id: UUID) -> Asset:
    row = db.execute(
        f"SELECT {_COLUMNS} FROM assets a WHERE a.id = ? AND a.imported_at IS NOT NULL "
        "AND a.deleted_at IS NOT NULL", (str(asset_id),),
    ).fetchone()
    if row is None:
        raise LibraryError("所选素材不在回收站，请刷新后重试。")
    return _asset(row)


def _check_operation(db: sqlite3.Connection, asset: Asset) -> None:
    row = db.execute(
        "SELECT sha256, deleted_at FROM purge_operations WHERE asset_id = ?", (str(asset.id),)
    ).fetchone()
    if (
        row is None or asset.deleted_at is None or row["sha256"] != asset.image.sha256
        or row["deleted_at"] != asset.deleted_at.isoformat()
    ):
        raise LibraryError("永久删除记录与回收站不一致，已停止处理。")


class SQLiteTrashRepository(LibraryRepository):
    def move_to_trash(self, ids: tuple[UUID, ...]) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect(write=True) as db:
            changed = db.executemany(
                "UPDATE assets SET deleted_at = ? WHERE id = ? "
                "AND imported_at IS NOT NULL AND deleted_at IS NULL",
                ((now, str(key)) for key in ids),
            ).rowcount
            if changed != len(ids):
                raise LibraryError("素材不存在、已在回收站或尚未完成导入，本次操作已取消。")

    def trashed_assets(self, ids: tuple[UUID, ...]) -> tuple[Asset, ...]:
        with self._connect() as db:
            assets = []
            for key in ids:
                if db.execute("SELECT 1 FROM purge_operations WHERE asset_id = ?", (str(key),)).fetchone():
                    raise LibraryError("此素材有未完成的永久删除记录，请重新打开素材库。")
                assets.append(_entry(db, key))
            return tuple(assets)

    def restore(
        self, assets: tuple[Asset, ...], folder_id: UUID | None = None, *, source_id: UUID | None = None,
    ) -> int:
        added = 0
        with self._connect(write=True) as db:
            if folder_id is not None:
                require_folder(db, folder_id)
            for asset in assets:
                changed = db.execute(
                    "UPDATE assets SET deleted_at = NULL WHERE id = ? AND deleted_at = ? "
                    "AND sha256 = ? AND NOT EXISTS "
                    "(SELECT 1 FROM purge_operations WHERE asset_id = assets.id)",
                    (str(asset.id), asset.deleted_at.isoformat(), asset.image.sha256),
                ).rowcount
                if changed != 1:
                    raise LibraryError("回收站内容已变化，恢复已取消。")
                if folder_id is not None:
                    if source_id:
                        unlink_origin(db, source_id, asset.id)
                    added += link_asset(db, folder_id, asset.id)
        return added

    def record_purge(self, asset: Asset) -> None:
        with self._connect(write=True) as db:
            if _entry(db, asset.id) != asset:
                raise LibraryError("回收站内容已变化，永久删除已取消。")
            db.execute(
                "INSERT INTO purge_operations(asset_id, sha256, deleted_at, confirmed_at) "
                "VALUES (?, ?, ?, ?)",
                (str(asset.id), asset.image.sha256, asset.deleted_at.isoformat(),
                 datetime.now(UTC).isoformat()),
            )

    def pending_purges(self) -> tuple[Asset, ...]:
        with self._connect() as db:
            rows = db.execute("SELECT asset_id FROM purge_operations")
            entries = tuple(_entry(db, UUID(row[0])) for row in rows)
            for asset in entries:
                _check_operation(db, asset)
            return entries

    def resolve_purge(self, asset: Asset, *, removed: bool) -> None:
        with self._connect(write=True) as db:
            if _entry(db, asset.id) != asset:
                raise LibraryError("回收站内容已变化，已保留操作记录。")
            _check_operation(db, asset)
            key = (str(asset.id),)
            db.execute("DELETE FROM purge_operations WHERE asset_id = ?", key)
            if removed:
                db.execute("DELETE FROM file_operations WHERE asset_id = ?", key)
                # Also cascades to this asset's tag and folder links, jobs and vectors.
                db.execute("DELETE FROM assets WHERE id = ?", key)
