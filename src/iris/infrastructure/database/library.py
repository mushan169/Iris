"""SQLite connections, identity checks and versioned library migrations."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from iris.domain.library import LibraryError, UnsupportedVersionError

SCHEMA_VERSION = 2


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


def initial_database(library_id: UUID) -> bytes:
    """Build only the empty database in memory, ready for exclusive file creation."""
    with closing(sqlite3.connect(":memory:")) as connection:
        _configure(connection)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _migrate_0_to_1(connection, library_id)
            _migrate_1_to_2(connection)
        return connection.serialize()


def check_identity(db: sqlite3.Connection, library_id: UUID, *, allow_v1: bool = False) -> int:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version != SCHEMA_VERSION and not (allow_v1 and version == 1):
        raise UnsupportedVersionError(f"不支持素材库数据库版本 {version}。")
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
    if "library_metadata" not in tables:
        raise LibraryError("数据库缺少素材库标识表。")
    identity = db.execute("SELECT singleton, library_id FROM library_metadata")
    if identity.fetchmany(2) != [(1, str(library_id))]:
        raise LibraryError("数据库与素材库标识不一致。")
    if version == 2 and not {"assets", "file_operations"} <= tables:
        raise LibraryError("素材库缺少资产表或操作日志表。")
    return version


def _backup_v1(path: Path) -> None:
    backup = path.parent / "backups" / f"library-v1-{uuid4().hex}.db"
    backup.touch(exist_ok=False)
    # The migration holds a reserved write lock. Read its pre-migration snapshot
    # through a separate connection so backup() never waits on its own writer.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(backup.as_uri() + "?mode=rw", uri=True)) as target:
            source.backup(target)


def verify_database(path: Path, library_id: UUID) -> None:
    """Verify first, then upgrade only a known, matching v1 database."""
    with transaction(path, write=False) as db:
        version = check_identity(db, library_id, allow_v1=True)
        if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
            raise LibraryError("素材库数据库完整性检查失败。")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise LibraryError("素材库数据库外键检查失败。")
    if version == 1:
        with transaction(path, write=True) as db:
            if check_identity(db, library_id, allow_v1=True) == 1:
                _backup_v1(path)
                _migrate_1_to_2(db)
