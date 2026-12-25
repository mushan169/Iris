"""Store personal palettes without linking their lifetime to derived color caches."""

import sqlite3
from datetime import UTC, datetime
from uuid import UUID, uuid4

from iris.domain.colors import normalize_hex
from iris.domain.library import LibraryError
from iris.domain.saved_palettes import (
    UNGROUPED, CollectionResult, NewPalette, PaletteCatalog, PaletteChanged, PaletteTarget, SavedSwatch,
    UndoBatch, palette_name,
)
from iris.infrastructure.database.access import LibraryRepository
from iris.infrastructure.database.colors import require_visible_asset

_STALE = "调色盘已变化，无法撤销本次收藏。"


def create_palette_tables(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE palette_groups (
            id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL CHECK (length(name) > 0),
            name_key TEXT NOT NULL UNIQUE
        ) WITHOUT ROWID
    """)
    db.execute("""
        CREATE TABLE saved_palettes (
            id TEXT PRIMARY KEY NOT NULL,
            group_id TEXT NOT NULL REFERENCES palette_groups(id) ON DELETE RESTRICT,
            name TEXT NOT NULL CHECK (length(name) > 0),
            name_key TEXT NOT NULL,
            revision INTEGER NOT NULL CHECK (typeof(revision) = 'integer' AND revision >= 1),
            updated_at TEXT NOT NULL,
            UNIQUE(group_id, name_key)
        ) WITHOUT ROWID
    """)
    db.execute("""
        CREATE TABLE saved_swatches (
            id TEXT PRIMARY KEY NOT NULL,
            palette_id TEXT NOT NULL REFERENCES saved_palettes(id) ON DELETE CASCADE,
            hex TEXT NOT NULL CHECK (hex GLOB '#[0-9A-F][0-9A-F][0-9A-F][0-9A-F][0-9A-F][0-9A-F]'),
            name TEXT NOT NULL DEFAULT '',
            position INTEGER NOT NULL CHECK (typeof(position) = 'integer' AND position >= 0),
            asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
            UNIQUE(palette_id, hex),
            UNIQUE(palette_id, position)
        ) WITHOUT ROWID
    """)
    db.execute("CREATE INDEX saved_swatch_asset ON saved_swatches(asset_id)")


def _valid_id(value: str) -> bool:
    return isinstance(value, str) and str(UUID(value)) == value


def verify_palette_tables(db: sqlite3.Connection) -> None:
    for table, required in (
        ("palette_groups", {("id",), ("name_key",)}),
        ("saved_palettes", {("id",), ("group_id", "name_key")}),
        ("saved_swatches", {("id",), ("palette_id", "hex"), ("palette_id", "position")}),
    ):
        unique = {
            tuple(c[0] for c in db.execute("SELECT name FROM pragma_index_info(?) ORDER BY seqno", (name,)))
            for _, name, is_unique, _, partial in db.execute(f"PRAGMA index_list({table})")
            if is_unique and not partial
        }
        if not required <= unique:
            raise LibraryError("调色盘缺少唯一性约束。")
    for table, expected in (
        ("saved_palettes", {("group_id", "palette_groups", "id", "RESTRICT")}),
        ("saved_swatches", {("palette_id", "saved_palettes", "id", "CASCADE"),
                            ("asset_id", "assets", "id", "SET NULL")}),
    ):
        links = db.execute(f"PRAGMA foreign_key_list({table})")
        if {(row[3], row[2], row[4], row[6]) for row in links} != expected:
            raise LibraryError("调色盘关联缺少删除保护。")
    for key, name, folded in db.execute("""
        SELECT id, name, name_key FROM palette_groups
        UNION ALL SELECT id, name, name_key FROM saved_palettes
    """):
        if not _valid_id(key) or palette_name(name) != name or folded != name.casefold():
            raise LibraryError("调色盘名称或标识无效。")
    for revision, updated in db.execute("SELECT revision, updated_at FROM saved_palettes"):
        if (type(revision) is not int or revision < 1 or not isinstance(updated, str)
                or datetime.fromisoformat(updated).tzinfo is None):
            raise LibraryError("调色盘版本或时间无效。")
    previous = None
    position = 0
    for key, palette, value, name, index, source, imported in db.execute("""
        SELECT s.id, s.palette_id, s.hex, s.name, s.position, s.asset_id, a.imported_at
        FROM saved_swatches s LEFT JOIN assets a ON a.id = s.asset_id
        ORDER BY s.palette_id, s.position
    """):
        if palette != previous:
            position = 0
            previous = palette
        if (not _valid_id(key) or normalize_hex(value) != value or not isinstance(name, str)
                or index != position or (source is not None and (not _valid_id(source) or not imported))):
            raise LibraryError("调色盘色块或来源记录无效。")
        position += 1


def _catalog(db: sqlite3.Connection, preferred: UUID | None) -> PaletteCatalog:
    group_ids = tuple((name, UUID(key)) for name, key in db.execute(
        "SELECT name, id FROM palette_groups WHERE name <> ? ORDER BY name_key", (UNGROUPED,),
    ))
    groups = tuple(name for name, _ in group_ids) + (UNGROUPED,)
    # Position is dense. The (palette_id, position) index serves both the count and
    # preview without loading every swatch of every palette into the browser.
    targets = tuple(
        PaletteTarget(UUID(key), group, name, revision, count, tuple(preview.split(",")) if preview else ())
        for key, group, name, revision, count, preview in db.execute("""
            SELECT p.id, g.name, p.name, p.revision,
                   (SELECT coalesce(max(position) + 1, 0) FROM saved_swatches WHERE palette_id = p.id),
                   (SELECT group_concat(hex) FROM (
                       SELECT hex FROM saved_swatches WHERE palette_id = p.id ORDER BY position LIMIT 4
                   ))
            FROM saved_palettes p
            JOIN palette_groups g ON g.id = p.group_id ORDER BY p.updated_at DESC, p.id
        """)
    )
    current = next((p for p in targets if preferred is None or p.id == preferred), None)
    if current is None:
        return PaletteCatalog(targets, groups=groups, group_ids=group_ids)
    swatches = tuple(
        SavedSwatch(
            UUID(key), value, name, UUID(source) if source else None, filename or "", deleted is not None,
            current.id, current.revision, position,
        )
        for key, value, name, source, filename, deleted, position in db.execute("""
            SELECT s.id, s.hex, s.name, s.asset_id, a.name, a.deleted_at, s.position
            FROM saved_swatches s LEFT JOIN assets a ON a.id = s.asset_id
            WHERE s.palette_id = ? ORDER BY s.position
        """, (str(current.id),))
    )
    return PaletteCatalog(targets, current, swatches, groups, group_ids)


def _group_id(
    db: sqlite3.Connection, name: str, *, create: bool = False, expected_id: UUID | None = None,
) -> str:
    row = db.execute("SELECT id FROM palette_groups WHERE name_key = ?", (name.casefold(),)).fetchone()
    # Check inside the write transaction. A concurrent rename can free the same name for a new group.
    if expected_id is not None and (row is None or UUID(row[0]) != expected_id):
        raise PaletteChanged("分组已变化，请刷新后重试。")
    if row:
        return row[0]
    if not create and name != UNGROUPED:
        raise PaletteChanged("分组已变化，请重新选择。")
    key = str(uuid4())
    db.execute("INSERT INTO palette_groups(id, name, name_key) VALUES (?, ?, ?)", (key, name, name.casefold()))
    return key


def _check_group_name(db: sqlite3.Connection, name: str, exclude_id: str = "") -> None:
    if name == UNGROUPED or db.execute(
        "SELECT 1 FROM palette_groups WHERE name_key = ? AND id <> ?", (name.casefold(), exclude_id),
    ).fetchone():
        raise LibraryError("已有同名分组，请修改名称。")


def _create(db: sqlite3.Connection, target: NewPalette, *, expected_group_id: UUID | None = None) -> UUID:
    group_id = _group_id(db, target.group, create=True, expected_id=expected_group_id)
    key = uuid4()
    try:
        db.execute("""
            INSERT INTO saved_palettes(id, group_id, name, name_key, revision, updated_at)
            VALUES (?, ?, ?, ?, 1, ?)
        """, (str(key), group_id, target.name, target.name.casefold(), datetime.now(UTC).isoformat()))
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise LibraryError("组内已有同名调色盘，请修改名称。") from exc
        raise
    return key


def _advance(db: sqlite3.Connection, palette_id: UUID) -> None:
    db.execute("""
        UPDATE saved_palettes SET revision = revision + 1, updated_at = ? WHERE id = ?
    """, (datetime.now(UTC).isoformat(), str(palette_id)))


def _checked_key(db: sqlite3.Connection, palette: PaletteTarget) -> str:
    """Only used inside BEGIN IMMEDIATE, so the revision cannot change after this check."""
    key = str(palette.id)
    row = db.execute("""
        SELECT 1 FROM saved_palettes p JOIN palette_groups g ON g.id = p.group_id
        WHERE p.id = ? AND p.revision = ? AND p.name = ? AND g.name = ?
          AND (SELECT coalesce(max(position) + 1, 0) FROM saved_swatches WHERE palette_id = p.id) = ?
    """, (key, palette.revision, palette.name, palette.group, palette.count)).fetchone()
    if row is None:
        raise PaletteChanged("调色盘已被修改或删除，请刷新后重试。")
    return key


def _position(db: sqlite3.Connection, key: str, swatch_id: UUID) -> int:
    row = db.execute(
        "SELECT position FROM saved_swatches WHERE palette_id = ? AND id = ?", (key, str(swatch_id)),
    ).fetchone()
    if row is None:
        raise PaletteChanged("色块已不存在，请重新选择。")
    return row[0]


def _shift(db: sqlite3.Connection, palette: PaletteTarget, low: int, high: int, step: int) -> None:
    """Shift an inclusive range via unused positions to avoid transient UNIQUE collisions."""
    if low > high:
        return
    offset = palette.count + 1
    sql = """UPDATE saved_swatches SET position = position + ?
             WHERE palette_id = ? AND position BETWEEN ? AND ?"""
    db.execute(sql, (offset, str(palette.id), low, high))
    db.execute(sql, (step - offset, str(palette.id), low + offset, high + offset))


class SQLiteSavedPaletteRepository(LibraryRepository):
    def catalog(self, preferred: UUID | None) -> PaletteCatalog:
        with self._connect() as db:
            return _catalog(db, preferred)

    def collect(
        self, asset_id: UUID, colors: tuple[str, ...], target: UUID | NewPalette,
    ) -> CollectionResult:
        with self._connect(write=True) as db:
            require_visible_asset(db, str(asset_id))
            # Recheck the selection and use extraction order, independent of click order.
            selected = set(colors)
            ranked = [value for (value,) in db.execute(
                "SELECT hex FROM colors WHERE asset_id = ? ORDER BY rank", (str(asset_id),)
            ) if value in selected]
            if not ranked or len(ranked) != len(selected):
                raise LibraryError("图片主色已变化，请重新提取后收藏。")
            if isinstance(target, NewPalette):
                key = _create(db, target)
                revision = 1
            else:
                key = target
                row = db.execute("SELECT revision FROM saved_palettes WHERE id = ?", (str(key),)).fetchone()
                if row is None:
                    raise PaletteChanged("目标调色盘已不存在，请重新选择。")
                revision = row[0]
            position = db.execute(
                "SELECT count(*) FROM saved_swatches WHERE palette_id = ?", (str(key),)
            ).fetchone()[0]
            added = []
            for value in ranked:
                swatch = uuid4()
                if db.execute("""
                    INSERT INTO saved_swatches(id, palette_id, hex, position, asset_id)
                    VALUES (?, ?, ?, ?, ?) ON CONFLICT(palette_id, hex) DO NOTHING
                """, (str(swatch), str(key), value, position + len(added), str(asset_id))).rowcount:
                    added.append(swatch)
            if added and not isinstance(target, NewPalette):
                _advance(db, key)
                revision += 1
            undo = UndoBatch(self.library.id, key, revision, tuple(added)) if added else None
            return CollectionResult(_catalog(db, key), len(added), len(colors) - len(added), undo)

    def undo(self, batch: UndoBatch) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = str(batch.palette_id)
            if not db.execute(
                "SELECT 1 FROM saved_palettes WHERE id = ? AND revision = ?", (key, batch.revision)
            ).fetchone():
                raise PaletteChanged(_STALE)
            tail = db.execute("""
                SELECT id FROM saved_swatches WHERE palette_id = ? ORDER BY position DESC LIMIT ?
            """, (key, len(batch.swatch_ids)))
            if tuple(UUID(row[0]) for row in tail) != batch.swatch_ids[::-1]:
                raise PaletteChanged(_STALE)
            for swatch_id in batch.swatch_ids:
                if not db.execute(
                    "DELETE FROM saved_swatches WHERE palette_id = ? AND id = ?", (key, str(swatch_id))
                ).rowcount:
                    raise PaletteChanged(_STALE)
            _advance(db, batch.palette_id)
            return _catalog(db, batch.palette_id)

    def create_group(self, name: str, preferred: UUID | None) -> PaletteCatalog:
        with self._connect(write=True) as db:
            _check_group_name(db, name)
            _group_id(db, name, create=True)
            return _catalog(db, preferred)

    def rename_group(
        self, group: str, name: str, preferred: UUID | None, *, expected_id: UUID | None = None,
    ) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = _group_id(db, group, expected_id=expected_id)
            _check_group_name(db, name, key)
            if db.execute("""
                UPDATE palette_groups SET name = ?, name_key = ? WHERE id = ? AND name <> ?
            """, (name, name.casefold(), key, name)).rowcount:
                db.execute("""
                    UPDATE saved_palettes SET revision = revision + 1, updated_at = ? WHERE group_id = ?
                """, (datetime.now(UTC).isoformat(), key))
            return _catalog(db, preferred)

    def dissolve_group(
        self, group: str, preferred: UUID | None, *, expected_id: UUID | None = None,
    ) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = _group_id(db, group, expected_id=expected_id)
            if db.execute("SELECT 1 FROM saved_palettes WHERE group_id = ?", (key,)).fetchone():
                destination = _group_id(db, UNGROUPED)
                conflict = db.execute("""
                    SELECT p.name FROM saved_palettes p JOIN saved_palettes other ON p.name_key = other.name_key
                    WHERE p.group_id = ? AND other.group_id = ? LIMIT 1
                """, (key, destination)).fetchone()
                if conflict:
                    raise LibraryError(f"「未分组」已有同名调色盘「{conflict[0]}」，请先改名。")
                db.execute("""
                    UPDATE saved_palettes SET group_id = ?, revision = revision + 1, updated_at = ?
                    WHERE group_id = ?
                """, (destination, datetime.now(UTC).isoformat(), key))
            db.execute("DELETE FROM palette_groups WHERE id = ?", (key,))
            return _catalog(db, preferred)

    def create_palette(
        self, target: NewPalette, *, expected_group_id: UUID | None = None,
    ) -> PaletteCatalog:
        with self._connect(write=True) as db:
            return _catalog(db, _create(db, target, expected_group_id=expected_group_id))

    def update_palette(
        self, palette: PaletteTarget, target: NewPalette, *, expected_group_id: UUID | None = None,
    ) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = _checked_key(db, palette)
            group_id = _group_id(db, target.group, expected_id=expected_group_id)
            try:
                db.execute("""
                    UPDATE saved_palettes SET name = ?, name_key = ?, group_id = ?,
                        revision = revision + 1, updated_at = ?
                    WHERE id = ? AND (name <> ? OR group_id <> ?)
                """, (target.name, target.name.casefold(), group_id, datetime.now(UTC).isoformat(),
                      key, target.name, group_id))
            except sqlite3.IntegrityError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                    raise LibraryError("组内已有同名调色盘，请先改名。") from exc
                raise
            return _catalog(db, palette.id)

    def delete_palette(self, palette: PaletteTarget) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = _checked_key(db, palette)
            db.execute("DELETE FROM saved_palettes WHERE id = ?", (key,))
            return _catalog(db, None)

    def insert_color(
        self, palette: PaletteTarget, swatch: SavedSwatch, index: int | None,
    ) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = _checked_key(db, palette)
            if db.execute(
                "SELECT 1 FROM saved_swatches WHERE palette_id = ? AND hex = ?", (key, swatch.hex),
            ).fetchone():
                raise LibraryError(f"调色盘中已有 {swatch.hex}，未重复添加。")
            position = palette.count if index is None else index
            _shift(db, palette, position, palette.count - 1, 1)
            # A purge may have completed while the removed color was held in memory.
            db.execute("""
                INSERT INTO saved_swatches(id, palette_id, hex, name, position, asset_id)
                VALUES (?, ?, ?, ?, ?, (SELECT id FROM assets WHERE id = ? AND imported_at IS NOT NULL))
            """, (str(swatch.id), key, swatch.hex, swatch.name, position,
                  str(swatch.asset_id) if swatch.asset_id else None))
            _advance(db, palette.id)
            return _catalog(db, palette.id)

    def rename_color(self, palette: PaletteTarget, swatch_id: UUID, name: str) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = _checked_key(db, palette)
            _position(db, key, swatch_id)
            if db.execute("""
                UPDATE saved_swatches SET name = ? WHERE palette_id = ? AND id = ? AND name <> ?
            """, (name, key, str(swatch_id), name)).rowcount:
                _advance(db, palette.id)
            return _catalog(db, palette.id)

    def move_color(self, palette: PaletteTarget, swatch_id: UUID, index: int) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = _checked_key(db, palette)
            old = _position(db, key, swatch_id)
            if old != index:
                # Temporarily park the selected item just beyond the previous tail.
                place = "UPDATE saved_swatches SET position = ? WHERE palette_id = ? AND id = ?"
                db.execute(place, (palette.count, key, str(swatch_id)))
                if old < index:
                    _shift(db, palette, old + 1, index, -1)
                else:
                    _shift(db, palette, index, old - 1, 1)
                db.execute(place, (index, key, str(swatch_id)))
                _advance(db, palette.id)
            return _catalog(db, palette.id)

    def remove_color(self, palette: PaletteTarget, swatch_id: UUID) -> PaletteCatalog:
        with self._connect(write=True) as db:
            key = _checked_key(db, palette)
            old = _position(db, key, swatch_id)
            db.execute("DELETE FROM saved_swatches WHERE palette_id = ? AND id = ?", (key, str(swatch_id)))
            _shift(db, palette, old + 1, palette.count - 1, -1)
            _advance(db, palette.id)
            return _catalog(db, palette.id)
