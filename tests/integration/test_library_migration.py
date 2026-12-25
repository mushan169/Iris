import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.colors import hex_to_lab
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database import library as database
from iris.services import (
    AssetService, Board, BoardItem, BoardService, ColorSwatch, Embedding, EmbeddingService,
    FolderService, ImportService,
    LibraryService, MetadataService, ModelInfo, PaletteService,
)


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
        expected = {"library_metadata"}
        if version >= 2:
            expected.update(("assets", "file_operations"))
        if version >= 3:
            expected.update(("folders", "asset_folders"))
        if version >= 4:
            expected.update(("tags", "asset_tags"))
            columns = {row[1] for row in db.execute("PRAGMA table_info(assets)")}
            assert {"author", "note", "rating", "source_url"} <= columns
        if version >= 5:
            expected.add("purge_operations")
            assert "deleted_at" in columns
        if version >= 6:
            expected.update(("models", "jobs", "embeddings"))
        if version >= 7:
            expected.update(("palettes", "colors"))
        if version >= 8:
            expected.add("asset_hashes")
        if version >= 9:
            expected.update(("smart_folders", "boards", "board_items"))
            columns = {row[1] for row in db.execute("PRAGMA table_info(board_items)")}
            assert ("stretch_x" in columns) == ("stretch_y" in columns) == (version >= 12)
        if version >= 10:
            expected.add("import_targets")
        if version >= 13:
            expected.update(("palette_groups", "saved_palettes", "saved_swatches"))
        if version >= 14:
            expected.add("board_regions")
        assert names == expected
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_open_migrates_once_and_preserves_original_database(legacy_library: Library) -> None:
    root = legacy_library.root
    manifest = (root / "library.json").read_bytes()
    assert legacy_library.format_version == 1
    assert LibraryService().open(root) == legacy_library
    assert_schema(root / "library.db", legacy_library, database.SCHEMA_VERSION)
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


@pytest.mark.parametrize("damage", [
    "DROP TRIGGER cancel_trashed_jobs",
    "DROP TABLE embeddings",
    "ALTER TABLE models RENAME COLUMN revision TO version_name",
    "DROP TABLE palettes",
    "DROP TABLE colors",
    "ALTER TABLE palettes RENAME COLUMN color_count TO old_count",
    "ALTER TABLE colors RENAME COLUMN lab_l TO old_l",
    "DROP TABLE asset_hashes",
    "ALTER TABLE asset_hashes RENAME COLUMN digest TO old_digest",
    "ALTER TABLE asset_hashes RENAME COLUMN algorithm TO old_algorithm",
    "DROP TABLE smart_folders",
    "DROP TABLE boards",
    "DROP TABLE board_items",
    "ALTER TABLE smart_folders RENAME COLUMN rule_json TO old_rule",
    "ALTER TABLE boards RENAME COLUMN name TO old_name",
    "ALTER TABLE board_items RENAME COLUMN scale TO old_scale",
    "ALTER TABLE board_items RENAME COLUMN stretch_x TO old_stretch_x",
    "ALTER TABLE board_items RENAME COLUMN stretch_y TO old_stretch_y",
    "DROP TABLE import_targets",
    "ALTER TABLE import_targets RENAME COLUMN folder_id TO old_folder",
    "DROP TABLE palette_groups",
    "DROP TABLE saved_palettes",
    "DROP TABLE saved_swatches",
    "ALTER TABLE saved_palettes RENAME COLUMN group_id TO old_group",
    "ALTER TABLE saved_swatches RENAME COLUMN position TO old_position",
    "DROP TABLE board_regions",
    "ALTER TABLE board_regions RENAME COLUMN left_px TO old_left",
    "ALTER TABLE board_regions RENAME COLUMN bottom_px TO old_bottom",
])
def test_invalid_schema_is_not_silently_recreated(tmp_path: Path, damage: str) -> None:
    root = LibraryService().create(tmp_path / "invalid.irislib").root
    path = root / "library.db"
    with database.transaction(path, write=True) as db:
        db.execute(damage)
    before = path.read_bytes()
    with pytest.raises(LibraryError):
        LibraryService().open(root)
    assert path.read_bytes() == before
    assert not any((root / "backups").iterdir())


@pytest.mark.parametrize(
    "step", [
        "_migrate_1_to_2", "_migrate_2_to_3", "_migrate_3_to_4", "_migrate_4_to_5",
        "_migrate_5_to_6", "_migrate_6_to_7", "_migrate_7_to_8", "_migrate_8_to_9",
        "_migrate_9_to_10", "_migrate_10_to_11", "_migrate_11_to_12", "_migrate_12_to_13",
        "_migrate_13_to_14",
    ]
)
def test_failed_migration_rolls_back_and_retries_with_new_backup(
    legacy_library: Library, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    root = legacy_library.root
    backups = root / "backups"
    migrate = getattr(database, step)

    def fail_after_ddl(connection: sqlite3.Connection) -> None:
        (backup,) = backups.glob("*.db")
        assert_schema(backup, legacy_library, 1)
        migrate(connection)
        assert connection.in_transaction
        raise sqlite3.OperationalError("simulated migration failure")

    with monkeypatch.context() as patch:
        patch.setattr(database, step, fail_after_ddl)
        with pytest.raises(LibraryError):
            LibraryService().open(root)
    assert_schema(root / "library.db", legacy_library, 1)
    (first_backup,) = backups.glob("*.db")
    original = first_backup.read_bytes()

    assert LibraryService().open(root) == legacy_library
    assert_schema(root / "library.db", legacy_library, database.SCHEMA_VERSION)
    assert first_backup.read_bytes() == original
    (second_backup,) = set(backups.glob("*.db")) - {first_backup}
    assert_schema(second_backup, legacy_library, 1)


def seed_v6_vector(db: sqlite3.Connection, asset_id: UUID, timestamp: str) -> Embedding:
    model = ModelInfo(
        provider="test", checkpoint="rgb", revision="1", weights_sha256="0" * 64,
        preprocessing_signature="rgb", dimension=3,
    )
    vector = Embedding.from_values(model, "image", [0, 1, 1])
    db.execute("""
        INSERT INTO models(id, provider, checkpoint, revision, weights_sha256,
                           preprocessing_signature, dimension, supports_text, dtype, normalization)
        VALUES (:id, :provider, :checkpoint, :revision, :weights_sha256,
                :preprocessing_signature, :dimension, :supports_text, :dtype, :normalization)
    """, {"id": model.id, **asdict(model)})
    db.execute("""
        INSERT INTO jobs(id, asset_id, model_id, state, attempt, updated_at)
        VALUES (?, ?, ?, 'completed', 1, ?)
    """, (str(uuid4()), str(asset_id), model.id, timestamp))
    db.execute("""
        INSERT INTO embeddings(asset_id, model_id, dimension, vector, updated_at)
        VALUES (?, ?, ?, ?, ?)
    """, (str(asset_id), model.id, model.dimension, vector.data, timestamp))
    return vector


@pytest.mark.parametrize("version", range(2, database.SCHEMA_VERSION))
def test_upgrade_preserves_imported_image_and_backup(
    legacy_library: Library, tmp_path: Path, version: int
) -> None:
    root = legacy_library.root
    source = tmp_path / "速写.png"
    Image.new("RGB", (24, 36), "teal").save(source)
    image = AssetService.inspect(source)
    target = root / image.relative_path
    target.parent.mkdir()
    target.write_bytes(source.read_bytes())
    asset_id, operation_id = uuid4(), uuid4()
    folder_id = uuid4()
    timestamp = "2026-12-15T06:00:00+00:00"
    with database.transaction(root / "library.db", write=True, migrate=version >= 11) as db:
        database._migrate_1_to_2(db)
        db.execute(
            "INSERT INTO assets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(asset_id), image.sha256, image.relative_path.as_posix(), image.name, image.format,
             image.width, image.height, image.byte_size, timestamp, timestamp),
        )
        db.execute(
            "INSERT INTO file_operations VALUES (?, 'import', ?, ?, ?, 'completed', NULL, ?)",
            (str(operation_id), str(asset_id), f"staging/{operation_id}.part",
             image.relative_path.as_posix(), timestamp),
        )
        if version >= 3:
            database._migrate_2_to_3(db)
            db.execute(
                "INSERT INTO folders(id, name, name_key) VALUES (?, '人物', '人物')",
                (str(folder_id),),
            )
            db.execute("INSERT INTO asset_folders VALUES (?, ?)", (str(asset_id), str(folder_id)))
        if version >= 4:
            database._migrate_3_to_4(db)
            tag_id = str(uuid4())
            db.execute("UPDATE assets SET rating = 4, author = '青山'")
            db.execute("INSERT INTO tags(id, name, name_key) VALUES (?, '速写', '速写')", (tag_id,))
            db.execute(
                "INSERT INTO asset_tags(asset_id, tag_id) VALUES (?, ?)", (str(asset_id), tag_id)
            )

        if version >= 5:
            database._migrate_4_to_5(db)
        if version >= 6:
            database._migrate_5_to_6(db)
            vector = seed_v6_vector(db, asset_id, timestamp)
        if version >= 7:
            database._migrate_6_to_7(db)
            teal = ColorSwatch("#008080", hex_to_lab("#008080"), 1.0)
            db.execute("INSERT INTO palettes(asset_id, color_count) VALUES (?, 1)", (str(asset_id),))
            db.execute("""
                INSERT INTO colors(asset_id, rank, lab_l, lab_a, lab_b, hex, weight)
                VALUES (?, 1, ?, ?, ?, ?, ?)
            """, (str(asset_id), *teal.lab, teal.hex, teal.weight))
        if version >= 8:
            database._migrate_7_to_8(db)
            db.execute("INSERT INTO asset_hashes(asset_id, algorithm, digest) VALUES (?, ?, ?)",
                       (str(asset_id), "test-v1", bytes(range(8))))

        if version >= 9:
            database._migrate_8_to_9(db)
            board_id, item_id = uuid4(), uuid4()
            db.execute("INSERT INTO boards VALUES (?, '光影', '光影', 3, ?)", (str(board_id), timestamp))
            db.execute("INSERT INTO board_items VALUES (?, ?, ?, -2, 7, 1.75, -33, 0)",
                       (str(item_id), str(board_id), str(asset_id)))
        if version >= 10:
            database._migrate_9_to_10(db)
        if version >= 11:
            database._migrate_10_to_11(db)
        if version >= 12:
            database._migrate_11_to_12(db)
        if version >= 13:
            database._migrate_12_to_13(db)
            db.execute("UPDATE board_items SET stretch_x = -1.25, stretch_y = 2.0")

    library = LibraryService().open(root)
    assert_schema(root / "library.db", library, database.SCHEMA_VERSION)
    with database.transaction(root / "library.db", write=False) as db:
        hashes = db.execute("SELECT asset_id, algorithm, digest FROM asset_hashes").fetchall()
        assert hashes == ([(str(asset_id), "test-v1", bytes(range(8)))] if version >= 8 else [])
        assert not db.execute("SELECT 1 FROM smart_folders LIMIT 1").fetchall()
        assert not db.execute("SELECT 1 FROM board_regions LIMIT 1").fetchall()
    if version >= 9:
        item = BoardItem(item_id, asset_id, -2, 7, 1.75, -33, 0,
                         stretch_x=-1.25 if version >= 13 else 1.0, stretch_y=2.0 if version >= 13 else 1.0)
        assert BoardService(library).get(board_id) == Board(board_id, "光影", 3, (item,))
    else:
        assert BoardService(library).list_boards() == ()
    if version >= 7:
        assert PaletteService(library).get(asset_id) == (teal,)
    else:
        assert PaletteService(library).counts() == (0, 1)
    if version >= 6:
        assert EmbeddingService(library).get(asset_id, vector.model) == vector
    (backup,) = (root / "backups").glob(f"library-v{version}-*.db")
    assert_schema(backup, library, version)
    with database.transaction(backup, write=False) as db:
        assert db.execute("SELECT id FROM assets").fetchall() == [(str(asset_id),)]
    asset = AssetService(library).get_operation(operation_id).asset
    assert asset.id == asset_id and asset.image == image and asset.deleted_at is None
    metadata = MetadataService(library).read([asset_id])
    if version >= 4:
        assert metadata.rating == 4 and metadata.tags == ("速写",) and metadata.author == "青山"
    else:
        assert metadata.rating == 0 and metadata.tags == () and metadata.author == ""
    assert metadata.source_url == metadata.note == ""
    if version >= 3:
        assert AssetService(library).list_assets(folder_id=folder_id).items == (asset,)
    folders = FolderService(library)
    folders.add_assets(folders.create("人体").id, [asset_id])
    reopened = FolderService(LibraryService().open(root)).list_folders()
    assert len(reopened) == (1 if version == 2 else 2)
    assert all(folder.asset_count == 1 for folder in reopened)
    assert target.read_bytes() == source.read_bytes()
    assert list((root / "backups").iterdir()) == [backup]


def test_hash_schema_validates_algorithm_and_eight_byte_blob(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "感知哈希.irislib")
    path = tmp_path / "样本.png"
    with Image.new("RGB", (30, 20), "teal") as image:
        image.save(path)
    result = ImportService(library).import_file(path)
    assert result.operation
    key = str(result.operation.asset.id)
    insert = "INSERT INTO asset_hashes(asset_id, algorithm, digest) VALUES (?, ?, ?)"
    with database.transaction(library.root / "library.db", write=True) as db:
        for values in (
            (key, "", bytes(8)), (key, "v1", "12345678"), (key, "v1", bytes(7)),
            (key, "v1", bytes(9)), (str(uuid4()), "v1", bytes(8)),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(insert, values)
        digest = bytes.fromhex("ff00123456789abc")
        db.execute(insert, (key, "v1", digest))
        assert db.execute("SELECT digest FROM asset_hashes").fetchone() == (digest,)
