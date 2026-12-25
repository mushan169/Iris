"""Atomic edits to the virtual folder hierarchy and its asset links."""

import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID, uuid4

from iris.domain.assets import AssetUnavailableError
from iris.domain.folders import Folder, FolderMembership, MissingFolderError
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


def unlink_origin(db: sqlite3.Connection, source_id: UUID, asset_id: UUID) -> None:
    if not db.execute(
        "DELETE FROM asset_folders WHERE folder_id = ? AND asset_id = ?",
        (str(source_id), str(asset_id)),
    ).rowcount:
        raise LibraryError("有素材未直接归入原文件夹，已取消移动。请从所属文件夹移动。")


def link_asset(db: sqlite3.Connection, folder_id: UUID, asset_id: UUID) -> int:
    added = db.execute(
        "INSERT INTO asset_folders(folder_id, asset_id) VALUES (?, ?) "
        "ON CONFLICT(asset_id, folder_id) DO NOTHING", (str(folder_id), str(asset_id)),
    ).rowcount
    db.execute("""
        DELETE FROM import_targets WHERE operation_id IN (
            SELECT id FROM file_operations WHERE asset_id = ? AND state = 'completed'
        )
    """, (str(asset_id),))
    return added


class SQLiteFolderRepository(LibraryRepository):
    def list_folders(self) -> tuple[Folder, ...]:
        with self._connect() as db:
            # Walk upwards once per populated folder, not once per asset.
            # UNION also stops a damaged cycle before the tree check below.
            rows = db.execute("""
                WITH RECURSIVE branches(ancestor, descendant) AS (
                    SELECT DISTINCT folder_id, folder_id FROM asset_folders
                    UNION
                    SELECT p.parent_id, b.descendant FROM branches b JOIN folders p ON p.id = b.ancestor
                    WHERE p.parent_id IS NOT NULL
                )
                SELECT f.id, f.parent_id, f.name,
                       count(a.id) FILTER (WHERE b.descendant = f.id) AS asset_count,
                       count(DISTINCT a.id) AS subtree_count
                FROM folders f
                LEFT JOIN branches b ON b.ancestor = f.id
                LEFT JOIN asset_folders af ON af.folder_id = b.descendant
                LEFT JOIN assets a ON a.id = af.asset_id AND a.imported_at IS NOT NULL
                    AND a.deleted_at IS NULL
                GROUP BY f.id
                ORDER BY f.sort_order, f.name_key, f.id
            """).fetchall()
            children: dict[UUID | None, list[Folder]] = defaultdict(list)
            for row in rows:
                parent = UUID(row["parent_id"]) if row["parent_id"] is not None else None
                folder = Folder(
                    UUID(row["id"]), parent, row["name"], row["asset_count"], row["subtree_count"],
                )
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

    def memberships(self, asset_id: UUID) -> tuple[UUID, ...]:
        with self._connect() as db:
            return tuple(UUID(row[0]) for row in db.execute(
                "SELECT folder_id FROM asset_folders WHERE asset_id = ?", (str(asset_id),)
            ))

    def membership_paths(self, asset_id: UUID) -> tuple[FolderMembership, ...]:
        with self._connect() as db:
            if not isinstance(asset_id, UUID) or not db.execute(
                "SELECT 1 FROM assets WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL",
                (str(asset_id),),
            ).fetchone():
                raise AssetUnavailableError("只能查看已导入且未删除素材的归类。")
            # Only follow linked folders upwards. UNION visits shared ancestors once,
            # and terminates even if another program introduced a cycle.
            rows = db.execute("""
                WITH RECURSIVE direct(id) AS (
                    SELECT folder_id FROM asset_folders WHERE asset_id = ?
                ), ancestors(id) AS (
                    SELECT id FROM direct
                    UNION
                    SELECT f.parent_id FROM folders f JOIN ancestors a ON f.id = a.id
                    WHERE f.parent_id IS NOT NULL
                )
                SELECT a.id, f.parent_id, f.name, a.id IN (SELECT id FROM direct) AS linked
                FROM ancestors a LEFT JOIN folders f ON f.id = a.id
            """, (str(asset_id),))
            folders = {row["id"]: row for row in rows}
            links = []
            for key, row in folders.items():
                if not row["linked"]:
                    continue
                names = []
                seen = set()
                current = key
                while current is not None:
                    node = folders[current]
                    if current in seen or node["name"] is None:
                        raise LibraryError("文件夹层级存在循环或缺少上级。")
                    seen.add(current)
                    names.append(node["name"])
                    current = node["parent_id"]
                links.append(FolderMembership(UUID(key), " / ".join(reversed(names))))
            return tuple(sorted(links, key=lambda link: (link.path.casefold(), link.id)))

    def change_assets(
        self, folder_id: UUID, asset_ids: tuple[UUID, ...], *, action: str,
        source_id: UUID | None = None,
    ) -> int:
        changed = 0
        with self._connect(write=True) as db:
            require_folder(db, folder_id)
            if source_id is not None:
                require_folder(db, source_id)
                if source_id == folder_id:
                    return 0
            for asset_id in asset_ids:
                if not db.execute(
                    "SELECT 1 FROM assets WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL",
                    (str(asset_id),),
                ).fetchone():
                    raise LibraryError("素材不存在或尚未完成导入，本次归类操作已取消。")
                if action == "remove":
                    changed += db.execute(
                        "DELETE FROM asset_folders WHERE folder_id = ? AND asset_id = ?",
                        (str(folder_id), str(asset_id)),
                    ).rowcount
                    continue
                if action == "move":
                    origin = source_id
                    if origin is None:
                        # An all-assets view has no source folder. Don't guess when
                        # someone has explicitly filed this image in several places.
                        links = db.execute(
                            "SELECT folder_id FROM asset_folders WHERE asset_id = ?", (str(asset_id),),
                        ).fetchall()
                        if any(row[0] == str(folder_id) for row in links):
                            continue
                        if len(links) > 1:
                            raise LibraryError("存在多重归类，请从具体文件夹移动，或按 Ctrl 拖动追加。")
                        origin = UUID(links[0][0]) if links else None
                    if origin:
                        unlink_origin(db, origin, asset_id)
                added = link_asset(db, folder_id, asset_id)
                changed += 1 if action == "move" else added
        return changed
