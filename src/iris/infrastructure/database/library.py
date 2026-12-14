"""Schema v1 identifies the library independently of its location."""

import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

from iris.domain.library import LibraryError, UnsupportedVersionError

SCHEMA_VERSION = 1


def _configure(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")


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


def initial_database(library_id: UUID) -> bytes:
    """Build only the empty database in memory, ready for exclusive file creation."""
    with closing(sqlite3.connect(":memory:")) as connection:
        _configure(connection)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _migrate_0_to_1(connection, library_id)
        return connection.serialize()


def verify_database(path: Path, library_id: UUID) -> None:
    """Read a closed v1 database without creating SQLite side files."""
    uri = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        _configure(connection)
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise UnsupportedVersionError(f"不支持素材库数据库版本 {version}。")
        if connection.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
            raise LibraryError("素材库数据库完整性检查失败。")
        table = connection.execute(
            "SELECT type FROM sqlite_schema WHERE name = ?", ("library_metadata",)
        ).fetchone()
        if table != ("table",):
            raise LibraryError("数据库缺少素材库标识表。")
        identity = connection.execute("SELECT singleton, library_id FROM library_metadata")
        if identity.fetchmany(2) != [(1, str(library_id))]:
            raise LibraryError("数据库与素材库标识不一致。")
