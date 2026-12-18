"""Versioned, declarative filters. A deleted scope must never become a global query."""

import json
import sqlite3
from dataclasses import replace
from uuid import UUID

from iris.domain.assets import AssetQuery
from iris.domain.colors import ColorFilter
from iris.domain.library import LibraryError, UnsupportedVersionError
from iris.domain.smart_folders import SmartFolder
from iris.infrastructure.database.access import LibraryRepository

_VERSION = 1
_SCALAR_FIELDS = ("text", "field", "tag", "rating", "format", "orientation")
_SELECT = "SELECT id, name, name_key, revision, rule_version, rule_json FROM smart_folders"
_STALE = "智能文件夹已更改或删除，请刷新后重试。"


def create_smart_folder_tables(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE TABLE smart_folders (
            id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL CHECK(length(name) > 0),
            name_key TEXT NOT NULL UNIQUE,
            revision INTEGER NOT NULL CHECK(typeof(revision) = 'integer' AND revision > 0),
            rule_version INTEGER NOT NULL CHECK(typeof(rule_version) = 'integer' AND rule_version > 0),
            rule_json TEXT NOT NULL CHECK(typeof(rule_json) = 'text')
        ) WITHOUT ROWID
    """)


def _encode(smart: SmartFolder) -> str:
    # Keep the UUID even when the folder is deleted. ON DELETE SET NULL would
    # silently widen this saved query to all assets, including unrelated ones.
    # Keep this version's schema stable if the in-memory search gains options.
    color = smart.query.color
    query = {field: getattr(smart.query, field) for field in _SCALAR_FIELDS}
    query["color"] = {"hex": color.hex, "tolerance": color.tolerance} if color else None
    data = {"folder_id": str(smart.folder_id) if smart.folder_id else None, "query": query}
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("重复的规则字段。")
    return result


def _uuid(value: str) -> UUID:
    if not isinstance(value, str) or str(key := UUID(value)) != value:
        raise ValueError("无效的文件夹标识。")
    return key


def _decode(row: tuple | sqlite3.Row) -> SmartFolder:
    key, name, name_key, revision, version, raw = row
    if type(version) is not int or version != _VERSION:
        raise UnsupportedVersionError("不支持此智能文件夹规则版本。")
    try:
        if not isinstance(raw, str):
            raise ValueError
        data = json.loads(raw, object_pairs_hook=_unique_keys)
        if not isinstance(data, dict) or data.keys() != {"folder_id", "query"}:
            raise ValueError
        scope = _uuid(data["folder_id"]) if data["folder_id"] is not None else None
        query = data["query"]
        if not isinstance(query, dict) or query.keys() != {*_SCALAR_FIELDS, "color"}:
            raise ValueError
        color = query["color"]
        if color is not None:
            if not isinstance(color, dict) or color.keys() != {"hex", "tolerance"}:
                raise ValueError
            query["color"] = ColorFilter(**color)
        smart = SmartFolder(_uuid(key), name, AssetQuery(**query), scope, revision).validated()
        if smart.name != name or smart.name.casefold() != name_key:
            raise ValueError
        return smart
    except (LibraryError, ValueError, TypeError, RecursionError) as exc:
        raise LibraryError("智能文件夹名称或筛选条件损坏。") from exc


def verify_smart_folder_tables(db: sqlite3.Connection) -> None:
    for row in db.execute(_SELECT):
        _decode(row)


def _available(db: sqlite3.Connection, scope: UUID | None) -> bool:
    if scope is None:
        return True
    return db.execute("SELECT 1 FROM folders WHERE id = ?", (str(scope),)).fetchone() is not None


class SQLiteSmartFolderRepository(LibraryRepository):
    def list_folders(self) -> tuple[SmartFolder, ...]:
        with self._connect() as db:
            rules = tuple(_decode(row) for row in db.execute(_SELECT + " ORDER BY name_key"))
            if not any(rule.folder_id for rule in rules):
                return rules
            scopes = {row[0] for row in db.execute("SELECT id FROM folders")}
            return tuple(
                replace(rule, available=rule.folder_id is None or str(rule.folder_id) in scopes)
                for rule in rules
            )

    def get(self, folder_id: UUID) -> SmartFolder:
        with self._connect() as db:
            row = db.execute(_SELECT + " WHERE id = ?", (str(folder_id),)).fetchone()
            if row is None:
                raise LibraryError(_STALE)
            smart = _decode(row)
            return replace(smart, available=_available(db, smart.folder_id))

    def create(self, smart: SmartFolder) -> SmartFolder:
        return self._save(smart, create=True)

    def update(self, smart: SmartFolder) -> SmartFolder:
        return self._save(smart, create=False)

    def _save(self, smart: SmartFolder, *, create: bool) -> SmartFolder:
        revision = 1 if create else smart.revision + 1
        if revision >= 2**63:
            raise LibraryError("智能文件夹已达到版本上限。")
        values = (smart.name, smart.name.casefold(), _encode(smart), _VERSION, revision, str(smart.id))
        with self._connect(write=True) as db:
            if not _available(db, smart.folder_id):
                raise LibraryError("关联的普通文件夹不存在，请重新选择。")
            try:
                if create:
                    db.execute("""
                        INSERT INTO smart_folders(name, name_key, rule_json, rule_version, revision, id)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, values)
                else:
                    changed = db.execute("""
                        UPDATE smart_folders SET name = ?, name_key = ?, rule_json = ?,
                            rule_version = ?, revision = ?
                        WHERE id = ? AND revision = ? AND rule_version = ?
                    """, (*values, smart.revision, _VERSION))
                    if not changed.rowcount:
                        raise LibraryError(_STALE)
            except sqlite3.IntegrityError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                    raise LibraryError("已有同名智能文件夹。") from exc
                raise
        return replace(smart, revision=revision, available=True)

    def delete(self, smart_id: UUID, revision: int) -> None:
        with self._connect(write=True) as db:
            if not db.execute("""
                DELETE FROM smart_folders WHERE id = ? AND revision = ? AND rule_version = ?
            """, (str(smart_id), revision, _VERSION)).rowcount:
                raise LibraryError(_STALE)
