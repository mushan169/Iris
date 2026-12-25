import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

import pytest

from iris.domain.library import LibraryError, UnsupportedVersionError
from iris.services import LibraryService


@pytest.fixture
def library_root(tmp_path: Path) -> Path:
    root = tmp_path / "速写.irislib"
    LibraryService().create(root)
    return root


def snapshot(root: Path) -> dict[Path, bytes | None]:
    return {
        path.relative_to(root): path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


def test_create_and_reopen_library(tmp_path: Path) -> None:
    root = tmp_path / "绘画 #1 100%.irislib"
    library = LibraryService().create(root, name="构图与光影")

    assert library.root == root
    assert isinstance(library.id, UUID)
    assert library.name == "构图与光影"
    assert library.format_version == 1
    for folder in (
        "assets", "thumbnails/small", "thumbnails/medium", "indexes", "staging", "backups"
    ):
        assert (root / folder).is_dir()

    manifest = json.loads((root / "library.json").read_text(encoding="utf-8"))
    assert manifest["id"] == str(library.id)
    assert manifest["name"] == library.name
    assert manifest["format_version"] == 1
    uri = (root / "library.db").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (14,)
        rows = db.execute("SELECT library_id FROM library_metadata").fetchall()
        assert rows == [(str(library.id),)]
    assert LibraryService().open(root) == library


def test_move_library_preserves_identity_and_name(tmp_path: Path) -> None:
    root = tmp_path / "色彩.irislib"
    root.mkdir()
    original = LibraryService().create(root)
    moved = root.rename(tmp_path / "新位置.irislib")

    reopened = LibraryService().open(moved)
    assert reopened.root == moved
    assert reopened.id == original.id
    assert reopened.name == original.name == "色彩"
    assert not root.exists()


def test_duplicate_create_preserves_existing_library(library_root: Path) -> None:
    before = snapshot(library_root)
    with pytest.raises(LibraryError):
        LibraryService().create(library_root, name="新名称")
    assert snapshot(library_root) == before


def test_create_preserves_unrelated_files(tmp_path: Path) -> None:
    root = tmp_path / "资料.irislib"
    root.mkdir()
    (root / "笔记.txt").write_text("保留", encoding="utf-8")
    before = snapshot(root)
    with pytest.raises(LibraryError):
        LibraryService().create(root)
    assert snapshot(root) == before


@pytest.mark.parametrize("filename", ["library.json", "library.db"])
@pytest.mark.parametrize("missing", [True, False], ids=["missing", "corrupt"])
def test_open_rejects_incomplete_library(
    library_root: Path, filename: str, missing: bool
) -> None:
    path = library_root / filename
    if missing:
        path.unlink()
    else:
        path.write_bytes(b"invalid")
    before = snapshot(library_root)
    with pytest.raises(LibraryError):
        LibraryService().open(library_root)
    assert snapshot(library_root) == before


@pytest.mark.parametrize(
    "field,value", [("id", "invalid"), ("name", "  "), ("format_version", True)]
)
def test_open_validates_manifest_fields(
    library_root: Path, field: str, value: object
) -> None:
    path = library_root / "library.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest[field] = value
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(LibraryError):
        LibraryService().open(library_root)


@pytest.mark.parametrize("filename", ["library.json", "library.db"])
def test_open_rejects_future_version_without_writes(
    library_root: Path, filename: str
) -> None:
    path = library_root / filename
    if filename == "library.json":
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["format_version"] = 99
        path.write_text(json.dumps(manifest), encoding="utf-8")
    else:
        with closing(sqlite3.connect(path, autocommit=True)) as db:
            db.execute("PRAGMA user_version = 99")

    before = snapshot(library_root)
    with pytest.raises(UnsupportedVersionError):
        LibraryService().open(library_root)
    assert snapshot(library_root) == before


def test_open_rejects_database_from_another_library(
    library_root: Path, tmp_path: Path
) -> None:
    other = LibraryService().create(tmp_path / "其他.irislib")
    (library_root / "library.db").write_bytes((other.root / "library.db").read_bytes())
    before = snapshot(library_root)
    with pytest.raises(LibraryError):
        LibraryService().open(library_root)
    assert snapshot(library_root) == before


def test_duplicate_version_field_cannot_hide_an_unsupported_version(library_root: Path) -> None:
    path = library_root / "library.json"
    manifest = path.read_text(encoding="utf-8")
    ambiguous = manifest.replace("{", '{"format_version": 99,', 1)
    path.write_text(ambiguous, encoding="utf-8")
    with pytest.raises(LibraryError):
        LibraryService().open(library_root)
    assert path.read_text(encoding="utf-8") == ambiguous


def test_metadata_view_cannot_replace_the_identity_table(library_root: Path) -> None:
    with closing(sqlite3.connect(library_root / "library.db")) as db, db:
        db.execute("BEGIN")
        db.execute("ALTER TABLE library_metadata RENAME TO original")
        db.execute("CREATE VIEW library_metadata AS SELECT * FROM original")
    with pytest.raises(LibraryError):
        LibraryService().open(library_root)


def test_unknown_wal_database_does_not_create_sidecars(library_root: Path) -> None:
    with closing(sqlite3.connect(library_root / "library.db", autocommit=True)) as db:
        assert db.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        db.execute("PRAGMA user_version = 99")
    before = snapshot(library_root)
    with pytest.raises(UnsupportedVersionError):
        LibraryService().open(library_root)
    assert snapshot(library_root) == before
