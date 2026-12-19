"""Atomic SQLite reference board layouts, with live trash state and durable placeholders."""

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

from iris.domain.boards import Board, BoardItem, BoardSummary
from iris.domain.library import LibraryError
from iris.infrastructure.database.access import LibraryRepository

_STALE = "参考板已被修改或删除，请重新打开参考板。"


def create_board_tables(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE boards (
            id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL CHECK (length(name) > 0),
            name_key TEXT NOT NULL UNIQUE,
            revision INTEGER NOT NULL CHECK (typeof(revision) = 'integer' AND revision >= 1),
            updated_at TEXT NOT NULL
        ) WITHOUT ROWID
    """)
    db.execute("""
        CREATE TABLE board_items (
            id TEXT PRIMARY KEY NOT NULL,
            board_id TEXT NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
            x REAL NOT NULL CHECK (x BETWEEN -1000000 AND 1000000),
            y REAL NOT NULL CHECK (y BETWEEN -1000000 AND 1000000),
            scale REAL NOT NULL CHECK (scale BETWEEN 0.05 AND 20),
            rotation REAL NOT NULL CHECK (rotation BETWEEN -360 AND 360),
            z_order INTEGER NOT NULL CHECK (typeof(z_order) = 'integer' AND z_order BETWEEN 0 AND 499),
            UNIQUE(board_id, z_order)
        ) WITHOUT ROWID
    """)
    db.execute("CREATE INDEX board_asset ON board_items(asset_id)")


def _uuid(value: str) -> UUID:
    if not isinstance(value, str) or str(key := UUID(value)) != value:
        raise LibraryError("参考板中存在无效的标识。")
    return key


def _items(db: sqlite3.Connection, board_id: str, *, with_stretch: bool = True) -> tuple[BoardItem, ...]:
    # Inspection also reads v9–11 snapshots before any migration or restore.
    axes = "i.stretch_x, i.stretch_y" if with_stretch else "1.0, 1.0"
    rows = db.execute(f"""
        SELECT i.id, i.asset_id, i.x, i.y, i.scale, i.rotation, i.z_order, a.imported_at, a.deleted_at,
               {axes}
        FROM board_items i LEFT JOIN assets a ON a.id = i.asset_id
        WHERE i.board_id = ? ORDER BY i.z_order
    """, (board_id,))
    items = []
    for key, asset, x, y, scale, rotation, z, imported, deleted, stretch_x, stretch_y in rows:
        if asset is not None and imported is None:
            raise LibraryError("参考板中存在尚未完成导入的素材。")
        items.append(BoardItem(
            _uuid(key), _uuid(asset) if asset is not None else None, x, y, scale, rotation, z,
            "missing" if asset is None else "trashed" if deleted is not None else "active",
            stretch_x, stretch_y,
        ))
    return tuple(items)


def verify_board_tables(db: sqlite3.Connection, *, with_stretch: bool = True) -> None:
    # Even an empty library must have every placement column and both delete rules.
    db.execute("SELECT id, board_id, asset_id, x, y, scale, rotation, z_order FROM board_items LIMIT 0")
    if with_stretch:
        db.execute("SELECT stretch_x, stretch_y FROM board_items LIMIT 0")
    links = {(row[3], row[2], row[4], row[6]) for row in db.execute("PRAGMA foreign_key_list(board_items)")}
    if links != {("board_id", "boards", "id", "CASCADE"), ("asset_id", "assets", "id", "SET NULL")}:
        raise LibraryError("参考板关联缺少删除保护。")
    for key, name, folded, revision, updated in db.execute(
        "SELECT id, name, name_key, revision, updated_at FROM boards"
    ):
        board = Board(_uuid(key), name, revision, _items(db, key, with_stretch=with_stretch)).validated()
        if (board.name != name or board.name.casefold() != folded or revision == 0
                or not isinstance(updated, str) or datetime.fromisoformat(updated).tzinfo is None):
            raise LibraryError("参考板记录无效。")


def _check_references(db: sqlite3.Connection, board: Board) -> None:
    # A placeholder can only survive from the exact same saved placement. Otherwise
    # a stale editor could silently reattach a purged image to a new import.
    previous = {item.id: item for item in _items(db, str(board.id))}
    for item in board.items:
        if item.id in previous:
            old = previous[item.id]
            if old.status != item.status or old.asset_id != item.asset_id:
                raise LibraryError("素材状态已变化，请重新打开参考板。")
        elif item.status != "active" or not db.execute(
            "SELECT 1 FROM assets WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL",
            (str(item.asset_id),),
        ).fetchone():
            raise LibraryError("无法添加素材，请确认素材仍在库中且未移入回收站。")


class SQLiteBoardRepository(LibraryRepository):
    def list_boards(self) -> tuple[BoardSummary, ...]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT b.id, b.name, b.revision, count(i.id)
                FROM boards b LEFT JOIN board_items i ON i.board_id = b.id
                GROUP BY b.id ORDER BY b.updated_at DESC, b.id
            """)
            return tuple(BoardSummary(_uuid(key), name, revision, n) for key, name, revision, n in rows)

    def get(self, board_id: UUID) -> Board:
        with self._connect() as db:
            key = str(board_id)
            row = db.execute("SELECT name, revision FROM boards WHERE id = ?", (key,)).fetchone()
            if row is None:
                raise LibraryError("参考板不存在，请刷新后重试。")
            return Board(board_id, row[0], row[1], _items(db, key)).validated()

    def save(self, board: Board) -> Board:
        key = str(board.id)
        with self._connect(write=True) as db:
            fields = (board.name, board.name.casefold(), datetime.now(UTC).isoformat(), key)
            try:
                if board.revision == 0:
                    db.execute(
                        "INSERT INTO boards(name, name_key, updated_at, id, revision) VALUES (?, ?, ?, ?, 1)",
                        fields,
                    )
                elif not db.execute("""
                    UPDATE boards SET name = ?, name_key = ?, updated_at = ?, revision = revision + 1
                    WHERE id = ? AND revision = ?
                """, (*fields, board.revision)).rowcount:
                    raise LibraryError(_STALE)
            except sqlite3.IntegrityError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                    raise LibraryError("已存在同名参考板。") from exc
                if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY:
                    raise LibraryError(_STALE) from exc
                raise
            _check_references(db, board)
            # Replace only this snapshot, allowing layer swaps under the unique constraint.
            db.execute("DELETE FROM board_items WHERE board_id = ?", (key,))
            db.executemany("""
                INSERT INTO board_items(
                    id, board_id, asset_id, x, y, scale, rotation, z_order, stretch_x, stretch_y
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                (str(item.id), key, str(item.asset_id) if item.asset_id is not None else None,
                 item.x, item.y, item.scale, item.rotation, item.z_order, item.stretch_x, item.stretch_y)
                for item in board.items
            ))
        return replace(board, revision=board.revision + 1)

    def delete(self, board_id: UUID, revision: int) -> None:
        with self._connect(write=True) as db:
            if not db.execute(
                "DELETE FROM boards WHERE id = ? AND revision = ?", (str(board_id), revision),
            ).rowcount:
                raise LibraryError(_STALE)
