"""SQLite connections, identity checks and versioned library migrations."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from iris.domain.library import LibraryError, UnsupportedVersionError

SCHEMA_VERSION = 14


def _configure(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA trusted_schema = OFF")


@contextmanager
def transaction(path: Path, *, write: bool, migrate: bool = False) -> Iterator[sqlite3.Connection]:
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
        if migrate:
            # Rebuild the parent table without firing ON DELETE on its children.
            # This connection is private to the upgrade and closed after commit.
            db.execute("PRAGMA foreign_keys = OFF")
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            if migrate and db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise LibraryError("升级后外键检查失败，已取消迁移。")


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


def _migrate_5_to_6(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE models (
            id TEXT PRIMARY KEY NOT NULL CHECK (length(id) = 64),
            provider TEXT NOT NULL,
            checkpoint TEXT NOT NULL,
            revision TEXT NOT NULL,
            weights_sha256 TEXT NOT NULL CHECK (length(weights_sha256) = 64),
            preprocessing_signature TEXT NOT NULL,
            dimension INTEGER NOT NULL CHECK (typeof(dimension) = 'integer' AND dimension > 0),
            supports_text INTEGER NOT NULL CHECK (supports_text IN (0, 1)),
            dtype TEXT NOT NULL CHECK (dtype = 'float32'),
            normalization TEXT NOT NULL CHECK (normalization = 'l2'),
            UNIQUE (id, dimension)
        )
    """)
    connection.execute("""
        CREATE TABLE jobs (
            id TEXT PRIMARY KEY NOT NULL,
            kind TEXT NOT NULL DEFAULT 'embedding' CHECK (kind = 'embedding'),
            asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
            model_id TEXT NOT NULL REFERENCES models(id),
            state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
            attempt INTEGER NOT NULL CHECK (typeof(attempt) = 'integer' AND attempt >= 0),
            error TEXT CHECK (error IN (
                'image_unavailable', 'encoding_failed', 'invalid_output', 'storage_failed', 'interrupted'
            )),
            updated_at TEXT NOT NULL,
            UNIQUE (asset_id, model_id),
            CHECK ((state = 'failed') = (error IS NOT NULL))
        )
    """)
    connection.execute("CREATE INDEX job_queue ON jobs(state, model_id, updated_at)")
    connection.execute("""
        CREATE TABLE embeddings (
            asset_id TEXT NOT NULL,
            model_id TEXT NOT NULL,
            dimension INTEGER NOT NULL,
            vector BLOB NOT NULL CHECK (typeof(vector) = 'blob' AND length(vector) = 4 * dimension),
            updated_at TEXT NOT NULL,
            PRIMARY KEY (asset_id, model_id),
            FOREIGN KEY (asset_id, model_id) REFERENCES jobs(asset_id, model_id) ON DELETE CASCADE,
            FOREIGN KEY (model_id, dimension) REFERENCES models(id, dimension)
        ) WITHOUT ROWID
    """)
    connection.execute("CREATE INDEX model_vectors ON embeddings(model_id, asset_id)")
    _create_trash_trigger(connection)
    connection.execute("PRAGMA user_version = 6")


def _create_trash_trigger(connection: sqlite3.Connection) -> None:
    # Invalidate work in the same transaction as soft deletion, even on immediate restore.
    connection.execute("""
        CREATE TRIGGER cancel_trashed_jobs AFTER UPDATE OF deleted_at ON assets
        WHEN NEW.deleted_at IS NOT NULL
        BEGIN
            UPDATE jobs SET state = 'cancelled', updated_at = NEW.deleted_at
            WHERE asset_id = NEW.id AND state IN ('queued', 'running');
        END
    """)


def _migrate_6_to_7(connection: sqlite3.Connection) -> None:
    # A completed transparent image has a palette with zero colors. Absence means pending.
    connection.execute("""
        CREATE TABLE palettes (
            asset_id TEXT PRIMARY KEY NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
            color_count INTEGER NOT NULL
                CHECK (typeof(color_count) = 'integer' AND color_count BETWEEN 0 AND 5)
        ) WITHOUT ROWID
    """)
    connection.execute("""
        CREATE TABLE colors (
            asset_id TEXT NOT NULL REFERENCES palettes(asset_id) ON DELETE CASCADE,
            rank INTEGER NOT NULL CHECK (typeof(rank) = 'integer' AND rank BETWEEN 1 AND 5),
            lab_l REAL NOT NULL CHECK (lab_l BETWEEN 0 AND 100),
            lab_a REAL NOT NULL CHECK (lab_a BETWEEN -128 AND 128),
            lab_b REAL NOT NULL CHECK (lab_b BETWEEN -128 AND 128),
            hex TEXT NOT NULL CHECK (hex GLOB '#[0-9A-F][0-9A-F][0-9A-F][0-9A-F][0-9A-F][0-9A-F]'),
            weight REAL NOT NULL CHECK (weight > 0 AND weight <= 1),
            PRIMARY KEY (asset_id, rank),
            UNIQUE (asset_id, hex)
        ) WITHOUT ROWID
    """)
    connection.execute("PRAGMA user_version = 7")


def _migrate_7_to_8(connection: sqlite3.Connection) -> None:
    # A perceptual hash can match many assets. Only the asset ID is unique.
    connection.execute("""
        CREATE TABLE asset_hashes (
            asset_id TEXT PRIMARY KEY NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
            algorithm TEXT NOT NULL CHECK (typeof(algorithm) = 'text' AND length(algorithm) > 0),
            digest BLOB NOT NULL CHECK (typeof(digest) = 'blob' AND length(digest) = 8)
        ) WITHOUT ROWID
    """)
    connection.execute("PRAGMA user_version = 8")


def _migrate_8_to_9(connection: sqlite3.Connection) -> None:
    from iris.infrastructure.database.boards import create_board_tables
    from iris.infrastructure.database.smart_folders import create_smart_folder_tables

    create_smart_folder_tables(connection)
    create_board_tables(connection)
    connection.execute("PRAGMA user_version = 9")


def _migrate_9_to_10(connection: sqlite3.Connection) -> None:
    # A removed folder must leave its UUID behind for recovery and explicit reassignment.
    connection.execute("""
        CREATE TABLE import_targets (
            operation_id TEXT PRIMARY KEY NOT NULL REFERENCES file_operations(id) ON DELETE CASCADE,
            folder_id TEXT NOT NULL CHECK (typeof(folder_id) = 'text' AND length(folder_id) = 36)
        ) WITHOUT ROWID
    """)
    connection.execute("PRAGMA user_version = 10")


def _migrate_10_to_11(connection: sqlite3.Connection) -> None:
    # Existing originals keep their exact paths. Only an explicitly requested copy
    # can have the same digest, with a separate UUID-qualified original.
    connection.execute("""
        CREATE TABLE assets_v11 (
            id TEXT PRIMARY KEY NOT NULL,
            sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
            relative_path TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            format TEXT NOT NULL CHECK (format IN ('JPEG', 'PNG', 'WEBP', 'BMP')),
            width INTEGER NOT NULL CHECK (width > 0),
            height INTEGER NOT NULL CHECK (height > 0),
            byte_size INTEGER NOT NULL CHECK (byte_size > 0),
            created_at TEXT NOT NULL,
            imported_at TEXT,
            rating INTEGER NOT NULL DEFAULT 0 CHECK (typeof(rating) = 'integer' AND rating BETWEEN 0 AND 5),
            author TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            deleted_at TEXT CHECK (deleted_at IS NULL OR imported_at IS NOT NULL)
        )
    """)
    connection.execute("""
        INSERT INTO assets_v11 SELECT id, sha256, relative_path, name, format, width, height,
            byte_size, created_at, imported_at, rating, author, note, source_url, deleted_at
        FROM assets
    """)
    connection.execute("DROP TABLE assets")
    connection.execute("ALTER TABLE assets_v11 RENAME TO assets")
    connection.execute("CREATE INDEX asset_digest ON assets(sha256)")
    connection.execute("CREATE INDEX trashed_assets ON assets(deleted_at) WHERE deleted_at IS NOT NULL")
    _create_trash_trigger(connection)
    connection.execute("PRAGMA user_version = 11")


def _migrate_11_to_12(connection: sqlite3.Connection) -> None:
    for axis in ("stretch_x", "stretch_y"):
        connection.execute(f"""
            ALTER TABLE board_items ADD COLUMN {axis} REAL NOT NULL DEFAULT 1.0
                CHECK (typeof({axis}) = 'real' AND abs({axis}) BETWEEN 0.05 AND 20)
        """)
    connection.execute("PRAGMA user_version = 12")


def _migrate_12_to_13(connection: sqlite3.Connection) -> None:
    from iris.infrastructure.database.saved_palettes import create_palette_tables

    create_palette_tables(connection)
    connection.execute("PRAGMA user_version = 13")


def _migrate_13_to_14(connection: sqlite3.Connection) -> None:
    from iris.infrastructure.database.boards import create_region_table

    create_region_table(connection)
    connection.execute("PRAGMA user_version = 14")


def _upgrade(connection: sqlite3.Connection, version: int) -> None:
    if version == 1:
        _migrate_1_to_2(connection)
    if version <= 2:
        _migrate_2_to_3(connection)
    if version <= 3:
        _migrate_3_to_4(connection)
    if version <= 4:
        _migrate_4_to_5(connection)
    if version <= 5:
        _migrate_5_to_6(connection)
    if version <= 6:
        _migrate_6_to_7(connection)
    if version <= 7:
        _migrate_7_to_8(connection)
    if version <= 8:
        _migrate_8_to_9(connection)
    if version <= 9:
        _migrate_9_to_10(connection)
    if version <= 10:
        _migrate_10_to_11(connection)
    if version <= 11:
        _migrate_11_to_12(connection)
    if version <= 12:
        _migrate_12_to_13(connection)
    if version <= 13:
        _migrate_13_to_14(connection)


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
    if version != SCHEMA_VERSION and not (allow_upgrade and 1 <= version < SCHEMA_VERSION):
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
    if version >= 6 and not {"models", "jobs", "embeddings"} <= tables:
        raise LibraryError("素材库缺少模型、任务或向量表。")
    if version >= 6 and ("trigger", "cancel_trashed_jobs") not in objects:
        raise LibraryError("素材库缺少回收站任务保护。")
    if version >= 7 and not {"palettes", "colors"} <= tables:
        raise LibraryError("素材库缺少色板或主色表。")
    if version >= 8 and "asset_hashes" not in tables:
        raise LibraryError("素材库缺少感知哈希表。")
    if version >= 9 and not {"smart_folders", "boards", "board_items"} <= tables:
        raise LibraryError("素材库缺少智能文件夹或参考板数据表。")
    if version >= 10 and "import_targets" not in tables:
        raise LibraryError("素材库缺少导入目标记录表。")
    if version >= 13 and not {"palette_groups", "saved_palettes", "saved_swatches"} <= tables:
        raise LibraryError("素材库缺少个人调色盘数据表。")
    if version >= 14 and "board_regions" not in tables:
        raise LibraryError("素材库缺少参考板选区数据表。")
    return version


def _backup(path: Path, version: int, on_backup: Callable[[Path], None] | None) -> None:
    backup = path.parent / "backups" / f"library-v{version}-{uuid4().hex}.db"
    backup.touch(exist_ok=False)
    if on_backup is not None:
        on_backup(backup)
    # The migration holds a reserved write lock. Read its pre-migration snapshot
    # through a separate connection so backup() never waits on its own writer.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(backup.as_uri() + "?mode=rw", uri=True)) as target:
            source.backup(target)


def inspect_database(path: Path, library_id: UUID, *, full: bool = False) -> int:
    """Validate without modifying even a database from an older library."""
    with transaction(path, write=False) as db:
        version = check_identity(db, library_id, allow_upgrade=True)
        check = "PRAGMA integrity_check(1)" if full else "PRAGMA quick_check(1)"
        if db.execute(check).fetchone() != ("ok",):
            raise LibraryError("素材库数据库完整性检查失败。")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise LibraryError("素材库数据库外键检查失败。")
        if version >= 4:
            columns = {column[1] for column in db.execute("PRAGMA table_info(assets)")}
            if not {"rating", "author", "note", "source_url"} <= columns:
                raise LibraryError("素材库缺少素材信息字段。")
            if version >= 5 and "deleted_at" not in columns:
                raise LibraryError("素材库缺少回收站字段。")
        if version >= 6:
            db.execute("""
                SELECT id, provider, checkpoint, revision, weights_sha256, preprocessing_signature,
                       dimension, supports_text, dtype, normalization FROM models LIMIT 0
            """)
            db.execute("SELECT id, kind, asset_id, model_id, state, attempt, error, updated_at FROM jobs LIMIT 0")
            db.execute("SELECT asset_id, model_id, dimension, vector, updated_at FROM embeddings LIMIT 0")
        if version >= 7:
            db.execute("SELECT asset_id, color_count FROM palettes LIMIT 0")
            db.execute("SELECT asset_id, rank, lab_l, lab_a, lab_b, hex, weight FROM colors LIMIT 0")
        if version >= 8:
            db.execute("SELECT asset_id, algorithm, digest FROM asset_hashes LIMIT 0")
        if version >= 9:
            from iris.infrastructure.database.boards import verify_board_tables
            from iris.infrastructure.database.smart_folders import verify_smart_folder_tables

            verify_smart_folder_tables(db)
            verify_board_tables(db, with_stretch=version >= 12, with_regions=version >= 14)
        if version >= 13:
            from iris.infrastructure.database.saved_palettes import verify_palette_tables

            verify_palette_tables(db)
        if version >= 11:
            if db.execute("PRAGMA index_info(asset_digest)").fetchall() != [(0, 1, "sha256")]:
                raise LibraryError("素材库缺少内容摘要索引。")
        if version >= 10:
            for folder_id, state in db.execute("""
                SELECT t.folder_id, o.state FROM import_targets t
                JOIN file_operations o ON o.id = t.operation_id
            """):
                if state == "failed" or not isinstance(folder_id, str) or str(UUID(folder_id)) != folder_id:
                    raise LibraryError("导入目标记录无效。")
        if version >= 3 and db.execute("""
            WITH RECURSIVE tree(id) AS (
                SELECT id FROM folders WHERE parent_id IS NULL
                UNION ALL
                SELECT f.id FROM folders f JOIN tree t ON f.parent_id = t.id
            )
            SELECT (SELECT count(*) FROM tree) <> (SELECT count(*) FROM folders)
        """).fetchone()[0]:
            raise LibraryError("素材库的文件夹层级存在循环。")
    return version


def verify_database(
    path: Path, library_id: UUID, *, on_backup: Callable[[Path], None] | None = None,
) -> None:
    """Back up the verified original once, even across multiple migration steps."""
    version = inspect_database(path, library_id)
    if version < SCHEMA_VERSION:
        upgrade_database(path, library_id, version, on_backup=on_backup)


def upgrade_database(
    path: Path, library_id: UUID, version: int, *, on_backup: Callable[[Path], None] | None = None,
) -> None:
    """Recheck the inspected source version inside the migration transaction."""
    with transaction(path, write=True, migrate=True) as db:
        if not 1 <= version < SCHEMA_VERSION or check_identity(db, library_id, allow_upgrade=True) != version:
            raise LibraryError("数据库版本已变化，请重新打开素材库。")
        _backup(path, version, on_backup)
        _upgrade(db, version)
