"""Atomic edits to the virtual folder hierarchy and its asset links."""

import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

from iris.domain.folders import Folder, MissingFolderError
from iris.domain.library import LibraryError
from iris.infrastructure.database.access import LibraryRepository


def require_folder(db: sqlite3.Connection, folder_id: UUID) -> None:
    if not isinstance(folder_id, UUID) or not db.execute(
        "SELECT 1 FROM folders WHERE id = ?", (str(folder_id),)
    ).fetchone():
        raise MissingFolderError("文件夹不存在，请刷新后重试。")


def _parent(db: sqlite3.Connection, parent_id: UUID | None) -> str | None:
    if parent_id is None:
        return None
    require_folder(db, parent_id)
    return str(parent_id)


class SQLiteFolderRepository(LibraryRepository):
    def list_folders(self) -> tuple[Folder, ...]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT f.id, f.parent_id, f.name, count(a.id) AS asset_count
                FROM folders f
                LEFT JOIN asset_folders af ON af.folder_id = f.id
                LEFT JOIN assets a ON a.id = af.asset_id AND a.imported_at IS NOT NULL
                    AND a.deleted_at IS NULL
                GROUP BY f.id
                ORDER BY f.sort_order, f.name_key, f.id
            """).fetchall()
            children: dict[UUID | None, list[Folder]] = defaultdict(list)
            for row in rows:
                parent = UUID(row["parent_id"]) if row["parent_id"] is not None else None
                folder = Folder(UUID(row["id"]), parent, row["name"], row["asset_count"])
                children[parent].append(folder)

        # Walk iteratively so deep trees don't depend on the Python recursion limit.
        ordered = []
        pending = list(reversed(children.pop(None, [])))
        while pending:
            folder = pending.pop()
            ordered.append(folder)
            pending.extend(reversed(children.pop(folder.id, [])))
        if children:
            raise LibraryError("文件夹层级存在循环或缺少上级。")
        return tuple(ordered)

    @contextmanager
    def _edit(self) -> Iterator[sqlite3.Connection]:
        with self._connect(write=True) as db:
            try:
                yield db
            except sqlite3.IntegrityError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                    raise LibraryError("同一层级已有同名文件夹。") from exc
                if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_TRIGGER:
                    raise LibraryError("不能将文件夹移动到自身或其子文件夹。") from exc
                raise

    def create(self, name: str, parent_id: UUID | None) -> Folder:
        folder = Folder(uuid4(), parent_id, name)
        with self._edit() as db:
            db.execute(
                "INSERT INTO folders(id, parent_id, name, name_key) VALUES (?, ?, ?, ?)",
                (str(folder.id), _parent(db, parent_id), name, name.casefold()),
            )
        return folder

    def rename(self, folder_id: UUID, name: str) -> None:
        with self._edit() as db:
            require_folder(db, folder_id)
            db.execute(
                "UPDATE folders SET name = ?, name_key = ? WHERE id = ?",
                (name, name.casefold(), str(folder_id)),
            )

    def move(self, folder_id: UUID, parent_id: UUID | None) -> None:
        with self._edit() as db:
            require_folder(db, folder_id)
            db.execute(
                "UPDATE folders SET parent_id = ? WHERE id = ?",
                (_parent(db, parent_id), str(folder_id)),
            )

    def delete(self, folder_id: UUID) -> None:
        with self._connect(write=True) as db:
            require_folder(db, folder_id)
            key = (str(folder_id),)
            if db.execute("SELECT 1 FROM folders WHERE parent_id = ?", key).fetchone():
                raise LibraryError("请先移走或删除子文件夹。")
            db.execute("DELETE FROM folders WHERE id = ?", key)

    def change_assets(self, folder_id: UUID, asset_ids: tuple[UUID, ...], *, add: bool) -> int:
        statement = (
            "INSERT INTO asset_folders(folder_id, asset_id) VALUES (?, ?) "
            "ON CONFLICT(asset_id, folder_id) DO NOTHING"
            if add else "DELETE FROM asset_folders WHERE folder_id = ? AND asset_id = ?"
        )
        changed = 0
        with self._connect(write=True) as db:
            require_folder(db, folder_id)
            for asset_id in asset_ids:
                if not db.execute(
                    "SELECT 1 FROM assets WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL",
                    (str(asset_id),),
                ).fetchone():
                    raise LibraryError("素材不存在或尚未完成导入，本次归类操作已取消。")
                changed += db.execute(statement, (str(folder_id), str(asset_id))).rowcount
                if add:
                    # An explicit assignment also resolves a previously lost import target.
                    db.execute("""
                        DELETE FROM import_targets WHERE EXISTS (
                            SELECT 1 FROM file_operations o WHERE o.id = import_targets.operation_id
                                AND o.asset_id = ? AND o.state = 'completed'
                        )
                    """, (str(asset_id),))
        return changed
