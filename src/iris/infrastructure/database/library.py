"""SQLite connections, identity checks and versioned library migrations."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from iris.domain.library import LibraryError, UnsupportedVersionError

SCHEMA_VERSION = 5


def _configure(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA trusted_schema = OFF")


@contextmanager
def transaction(path: Path, *, write: bool) -> Iterator[sqlite3.Connection]:
    # SQLite file format §1.3.3. Even mode=ro can create WAL/SHM sidecars.
    with path.open("rb") as stream:
        header = stream.read(20)
    if not header.startswith(b"SQLite format 3\0"):
        raise LibraryError("素材库数据库文件头无效。")
    if header[18:20] != b"\x01\x01":
        raise UnsupportedVersionError("当前仅支持使用回滚日志的 SQLite 素材库。")
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(f"{path.as_uri()}?mode={mode}", uri=True)) as db:
        _configure(db)
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db


def _migrate_0_to_1(connection: sqlite3.Connection, library_id: UUID) -> None:
    connection.execute(
        """
        CREATE TABLE library_metadata (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            library_id TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "INSERT INTO library_metadata (singleton, library_id) VALUES (1, ?)",
        (str(library_id),),
    )
    connection.execute("PRAGMA user_version = 1")


def _migrate_1_to_2(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE assets (
            id TEXT PRIMARY KEY NOT NULL,
            sha256 TEXT NOT NULL UNIQUE
                CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
            relative_path TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            format TEXT NOT NULL CHECK (format IN ('JPEG', 'PNG', 'WEBP', 'BMP')),
            width INTEGER NOT NULL CHECK (width > 0),
            height INTEGER NOT NULL CHECK (height > 0),
            byte_size INTEGER NOT NULL CHECK (byte_size > 0),
            created_at TEXT NOT NULL,
            imported_at TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE file_operations (
            id TEXT PRIMARY KEY NOT NULL,
            kind TEXT NOT NULL CHECK (kind = 'import'),
            asset_id TEXT NOT NULL REFERENCES assets(id),
            staged_path TEXT NOT NULL UNIQUE,
            target_path TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'completed', 'failed')),
            error TEXT,
            updated_at TEXT NOT NULL,
            CHECK ((state = 'failed') = (error IS NOT NULL))
        )
        """
    )
    connection.execute(
        """
        CREATE UNIQUE INDEX active_import ON file_operations(asset_id)
        WHERE state IN ('pending', 'completed')
        """
    )
    connection.execute("PRAGMA user_version = 2")


def _migrate_2_to_3(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE folders (
            id TEXT PRIMARY KEY NOT NULL CHECK (id <> ''),
            parent_id TEXT REFERENCES folders(id) ON DELETE RESTRICT,
            name TEXT NOT NULL CHECK (length(name) > 0),
            name_key TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            CHECK (parent_id <> id)
        )
    """)
    # NULL parents must also share a unique namespace. Empty IDs are forbidden.
    connection.execute("""
        CREATE UNIQUE INDEX folder_sibling ON folders(coalesce(parent_id, ''), name_key)
    """)
    connection.execute("CREATE INDEX folder_children ON folders(parent_id)")
    # Foreign keys alone allow a cycle inside one multi-row INSERT.
    for trigger, event in (("folder_insert", "INSERT"), ("folder_move", "UPDATE OF parent_id")):
        connection.execute(f"""
            CREATE TRIGGER {trigger} BEFORE {event} ON folders
            WHEN NEW.parent_id IS NOT NULL
            BEGIN
                SELECT RAISE(ABORT, 'folder cycle') WHERE NEW.id IN (
                    WITH RECURSIVE ancestors(id) AS (
                        SELECT NEW.parent_id
                        UNION
                        SELECT f.parent_id FROM folders f JOIN ancestors a ON f.id = a.id
                    )
                    SELECT id FROM ancestors
                );
            END
        """)
    connection.execute("""
        CREATE TABLE asset_folders (
            asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
            folder_id TEXT NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
            PRIMARY KEY (asset_id, folder_id)
        ) WITHOUT ROWID
    """)
    connection.execute("CREATE INDEX folder_assets ON asset_folders(folder_id, asset_id)")
    connection.execute("PRAGMA user_version = 3")


def _migrate_3_to_4(connection: sqlite3.Connection) -> None:
    connection.execute("""
        ALTER TABLE assets ADD COLUMN rating INTEGER NOT NULL DEFAULT 0
        CHECK (typeof(rating) = 'integer' AND rating BETWEEN 0 AND 5)
    """)
    connection.execute("ALTER TABLE assets ADD COLUMN author TEXT NOT NULL DEFAULT ''")
    connection.execute("ALTER TABLE assets ADD COLUMN note TEXT NOT NULL DEFAULT ''")
    connection.execute("ALTER TABLE assets ADD COLUMN source_url TEXT NOT NULL DEFAULT ''")
    connection.execute("""
        CREATE TABLE tags (
            id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL CHECK (length(name) > 0),
            name_key TEXT NOT NULL UNIQUE CHECK (length(name_key) > 0)
        )
    """)
    connection.execute("""
        CREATE TABLE asset_tags (
            asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
            tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
            source TEXT NOT NULL DEFAULT 'manual',
            PRIMARY KEY (asset_id, tag_id)
        ) WITHOUT ROWID
    """)
    connection.execute("CREATE INDEX tag_assets ON asset_tags(tag_id, asset_id)")
    connection.execute("PRAGMA user_version = 4")


def _migrate_4_to_5(connection: sqlite3.Connection) -> None:
    connection.execute("""
        ALTER TABLE assets ADD COLUMN deleted_at TEXT
        CHECK (deleted_at IS NULL OR imported_at IS NOT NULL)
    """)
    connection.execute("""
        CREATE INDEX trashed_assets ON assets(deleted_at) WHERE deleted_at IS NOT NULL
    """)
    # A pending purge must identify the exact trash entry it was confirmed for.
    connection.execute("""
        CREATE TABLE purge_operations (
            asset_id TEXT PRIMARY KEY NOT NULL REFERENCES assets(id) ON DELETE RESTRICT,
            sha256 TEXT NOT NULL,
            deleted_at TEXT NOT NULL,
            confirmed_at TEXT NOT NULL
        )
    """)
    connection.execute("PRAGMA user_version = 5")


def _upgrade(connection: sqlite3.Connection, version: int) -> None:
    if version == 1:
        _migrate_1_to_2(connection)
    if version <= 2:
        _migrate_2_to_3(connection)
    if version <= 3:
        _migrate_3_to_4(connection)
    if version <= 4:
        _migrate_4_to_5(connection)


def initial_database(library_id: UUID) -> bytes:
    """Build only the empty database in memory, ready for exclusive file creation."""
    with closing(sqlite3.connect(":memory:")) as connection:
        _configure(connection)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _migrate_0_to_1(connection, library_id)
            _upgrade(connection, 1)
        return connection.serialize()


def check_identity(db: sqlite3.Connection, library_id: UUID, *, allow_upgrade: bool = False) -> int:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version != SCHEMA_VERSION and not (allow_upgrade and version in (1, 2, 3, 4)):
        raise UnsupportedVersionError(f"不支持素材库数据库版本 {version}。")
    schema = db.execute("SELECT type, name FROM sqlite_schema WHERE type IN ('table', 'trigger')")
    objects = set(schema)
    tables = {name for kind, name in objects if kind == "table"}
    if "library_metadata" not in tables:
        raise LibraryError("数据库缺少素材库标识表。")
    identity = db.execute("SELECT singleton, library_id FROM library_metadata")
    if identity.fetchmany(2) != [(1, str(library_id))]:
        raise LibraryError("数据库与素材库标识不一致。")
    if version >= 2 and not {"assets", "file_operations"} <= tables:
        raise LibraryError("素材库缺少资产表或操作日志表。")
    if version >= 3 and not {"folders", "asset_folders"} <= tables:
        raise LibraryError("素材库缺少文件夹表或归类关系表。")
    if version >= 3 and not {("trigger", "folder_insert"), ("trigger", "folder_move")} <= objects:
        raise LibraryError("素材库缺少文件夹循环检查。")
    if version >= 4 and not {"tags", "asset_tags"} <= tables:
        raise LibraryError("素材库缺少标签或标签关联表。")
    if version >= 5 and "purge_operations" not in tables:
        raise LibraryError("素材库缺少永久删除操作记录表。")
    return version


def _backup(path: Path, version: int) -> None:
    backup = path.parent / "backups" / f"library-v{version}-{uuid4().hex}.db"
    backup.touch(exist_ok=False)
    # The migration holds a reserved write lock. Read its pre-migration snapshot
    # through a separate connection so backup() never waits on its own writer.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(backup.as_uri() + "?mode=rw", uri=True)) as target:
            source.backup(target)


def verify_database(path: Path, library_id: UUID) -> None:
    """Back up the verified original once, even across multiple migration steps."""
    with transaction(path, write=False) as db:
        version = check_identity(db, library_id, allow_upgrade=True)
        if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
            raise LibraryError("素材库数据库完整性检查失败。")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise LibraryError("素材库数据库外键检查失败。")
        if version >= 4:
            columns = {column[1] for column in db.execute("PRAGMA table_info(assets)")}
            if not {"rating", "author", "note", "source_url"} <= columns:
                raise LibraryError("素材库缺少素材信息字段。")
            if version >= 5 and "deleted_at" not in columns:
                raise LibraryError("素材库缺少回收站字段。")
        if version >= 3 and db.execute("""
            WITH RECURSIVE tree(id) AS (
                SELECT id FROM folders WHERE parent_id IS NULL
                UNION ALL
                SELECT f.id FROM folders f JOIN tree t ON f.parent_id = t.id
            )
            SELECT (SELECT count(*) FROM tree) <> (SELECT count(*) FROM folders)
        """).fetchone()[0]:
            raise LibraryError("素材库的文件夹层级存在循环。")
    if version < SCHEMA_VERSION:
        with transaction(path, write=True) as db:
            if check_identity(db, library_id, allow_upgrade=True) != version:
                raise LibraryError("数据库版本已变化，请重新打开素材库。")
            _backup(path, version)
            _upgrade(db, version)
