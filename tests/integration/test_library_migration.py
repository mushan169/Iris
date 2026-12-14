import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from iris.domain.library import Library, LibraryError
from iris.infrastructure.database import library as database
from iris.services import LibraryService


@pytest.fixture
def legacy_library(tmp_path: Path) -> Library:
    library = LibraryService().create(tmp_path / "旧版参考图.irislib")
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            database._migrate_0_to_1(db, library.id)
        (library.root / "library.db").write_bytes(db.serialize())
    return library


def assert_schema(path: Path, library: Library, version: int) -> None:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db, db:
        db.execute("BEGIN")
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA user_version").fetchone() == (version,)
        rows = db.execute("SELECT library_id FROM library_metadata").fetchall()
        assert rows == [(str(library.id),)]
        tables = db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
        names = {row[0] for row in tables}
        if version == 1:
            assert names == {"library_metadata"}
        else:
            assert {"assets", "file_operations"} <= names


def test_open_migrates_once_and_preserves_original_database(legacy_library: Library) -> None:
    root = legacy_library.root
    manifest = (root / "library.json").read_bytes()
    assert legacy_library.format_version == 1
    assert LibraryService().open(root) == legacy_library
    assert_schema(root / "library.db", legacy_library, 2)
    (backup,) = (root / "backups").glob("*.db")
    assert_schema(backup, legacy_library, 1)

    assert LibraryService().open(root) == legacy_library
    assert list((root / "backups").glob("*.db")) == [backup]
    assert (root / "library.json").read_bytes() == manifest


def test_open_rejects_mismatched_identity_before_migration(legacy_library: Library) -> None:
    root = legacy_library.root
    path = root / "library.json"
    fields = json.loads(path.read_bytes())
    fields["id"] = str(uuid4())
    manifest = json.dumps(fields).encode("utf-8")
    path.write_bytes(manifest)
    original = (root / "library.db").read_bytes()

    with pytest.raises(LibraryError):
        LibraryService().open(root)
    assert (root / "library.db").read_bytes() == original
    assert path.read_bytes() == manifest
    assert not any((root / "backups").iterdir())


def test_failed_migration_rolls_back_and_retries_with_new_backup(
    legacy_library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = legacy_library.root
    backups = root / "backups"
    migrate = database._migrate_1_to_2

    def fail_after_ddl(connection: sqlite3.Connection) -> None:
        (backup,) = backups.glob("*.db")
        assert_schema(backup, legacy_library, 1)
        migrate(connection)
        assert connection.in_transaction
        raise sqlite3.OperationalError("simulated migration failure")

    with monkeypatch.context() as patch:
        patch.setattr(database, "_migrate_1_to_2", fail_after_ddl)
        with pytest.raises(LibraryError):
            LibraryService().open(root)
    assert_schema(root / "library.db", legacy_library, 1)
    (first_backup,) = backups.glob("*.db")
    original = first_backup.read_bytes()

    assert LibraryService().open(root) == legacy_library
    assert_schema(root / "library.db", legacy_library, 2)
    assert first_backup.read_bytes() == original
    (second_backup,) = set(backups.glob("*.db")) - {first_backup}
    assert_schema(second_backup, legacy_library, 1)
