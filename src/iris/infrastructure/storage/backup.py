"""Portable, hash-checked backups. Publish the entry point only after validation."""

import hashlib
import json
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO

from iris.domain.assets import ImageInfo
from iris.domain.backup import BackupReport, BackupTask
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.backup import inventory, snapshot
from iris.infrastructure.database.library import SCHEMA_VERSION, verify_database
from iris.infrastructure.storage.library import (
    DIRECTORIES, MAX_MANIFEST_BYTES, check_asset_file, check_directory_path, check_file,
    encoding_access, import_access, locked_library, parse_manifest, undo_creation,
    unique_fields, write_new,
)

MAX_INDEX_BYTES = 64 * 1024 * 1024
BLOCK_SIZE = 1024 * 1024
SNAPSHOT = "snapshot.db"
IDENTITY = "library.json"
INDEX = "backup.json"


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except FileNotFoundError as exc:
        raise LibraryError("目录、备份清单或核心文件缺失，请检查所选路径和文件完整性。") from exc
    except OSError as exc:
        raise LibraryError("读写失败，请检查文件占用、访问权限和磁盘空间。") from exc
    except (ValueError, TypeError, KeyError, RecursionError, sqlite3.Error) as exc:
        raise LibraryError("备份清单或数据库内容无效。") from exc


def _mkdir(path: Path, rollback: ExitStack) -> None:
    path.mkdir()
    rollback.callback(undo_creation, path, path.lstat())


@contextmanager
def _output(root: Path, source: Path, *, restore: bool) -> Iterator[ExitStack]:
    check_directory_path(root)
    if root.is_relative_to(source) or source.is_relative_to(root):
        raise LibraryError("来源和目标必须是互相独立的目录。")
    for parent in root.parents:
        if (parent.suffix.lower() in {".library", ".irislib"}
                or any(os.path.lexists(parent / item) for item in (
                    IDENTITY, "library.db", INDEX, ".iris-incomplete",
                ))
                or ((parent / "metadata.json").exists() and (parent / "images").exists())):
            raise LibraryError("不能在已有素材库或备份中写入，请另选独立目录。")
    if root.suffix.lower() == ".library":
        raise LibraryError("请选择独立目录，请勿使用 Eagle 库路径。")
    with ExitStack() as rollback:
        if not root.exists():
            _mkdir(root, rollback)
        if not root.is_dir() or any(root.iterdir()):
            raise LibraryError("目标目录非空，请选择新目录或空目录。不会覆盖已有文件。")
        for relative in DIRECTORIES if restore else ("assets",):
            _mkdir(root / relative, rollback)
        yield rollback
        rollback.pop_all()


def _read(path: Path, limit: int) -> bytes:
    check_asset_file(path)
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise LibraryError("清单文件过大。")
    return data


def _publish(root: Path, name: str, data: bytes, rollback: ExitStack, task: BackupTask) -> None:
    check_directory_path(root)
    pending = root / ".iris-incomplete"
    write_new(pending, data, rollback)
    if _read(pending, len(data)) != data:
        raise LibraryError("写入的清单校验失败。")
    task.check()
    # Windows rename refuses replacement. POSIX link preserves that guarantee.
    if os.name == "nt":
        pending.rename(root / name)
    else:
        os.link(pending, root / name)
        pending.unlink()


def _digest(path: Path, task: BackupTask, writer: BinaryIO | None = None) -> str:
    check_asset_file(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(BLOCK_SIZE):
            task.check()
            digest.update(block)
            if writer is not None:
                writer.write(block)
    return digest.hexdigest()


def _transfer(
    source: Path, digest: str, task: BackupTask, target: Path | None, rollback: ExitStack,
) -> None:
    if target is None:
        actual = _digest(source, task)
    else:
        check_directory_path(target.parent)
        with target.open("xb") as writer:
            rollback.callback(undo_creation, target, os.fstat(writer.fileno()))
            actual = _digest(source, task, writer)
            writer.flush()
            os.fsync(writer.fileno())
        if _digest(target, task) != digest:
            raise LibraryError(f"复制校验失败：{source.name}。")
    if actual != digest:
        raise LibraryError(f"SHA-256 校验失败：{source.name}。")


def _originals(
    source: Path, originals: dict[str, ImageInfo], task: BackupTask,
    target: Path | None, rollback: ExitStack,
) -> None:
    stage = "正在校验原图" if target is None else "正在复制并校验原图"
    task.progress(stage, 0, len(originals))
    _check_assets(source, originals, task)

    created: set[Path] = set()
    for i, (relative, image) in enumerate(originals.items(), 1):
        task.check()
        path = source / relative
        check_asset_file(path)
        if path.stat().st_size != image.byte_size:
            raise LibraryError(f"原图大小不匹配：{path.name}。")
        output = target / relative if target is not None else None
        if output is not None and output.parent not in created:
            check_directory_path(output.parent.parent)
            _mkdir(output.parent, rollback)
            created.add(output.parent)
        _transfer(path, image.sha256, task, output, rollback)
        if i % max(1, len(originals) // 500) == 0 or i == len(originals):
            task.progress(stage, i, len(originals))
    if target is not None:
        _check_assets(target, originals, task)


def _check_assets(source: Path, originals: dict[str, ImageInfo], task: BackupTask) -> None:
    assets = source / "assets"
    check_directory_path(assets)
    count = 0
    for folder in assets.iterdir():
        task.check()
        check_directory_path(folder)
        if not re.fullmatch("[0-9a-f]{2}", folder.name) or not folder.is_dir():
            raise LibraryError("原图目录含有未知文件或子目录。")
        for file in folder.iterdir():
            if file.relative_to(source).as_posix() not in originals:
                raise LibraryError("存在未登记的原图，请检查素材库完整性。")
            count += 1
    if count != len(originals):
        raise LibraryError("素材原图缺失，请检查文件完整性。")


def _check_backup_root(root: Path, *, published: bool) -> None:
    expected = {IDENTITY, SNAPSHOT, "assets"}
    if published:
        expected.add(INDEX)
    if {item.name for item in root.iterdir()} != expected:
        raise LibraryError("备份文件缺失或包含未知文件。")


def _index(
    library: Library, identity: bytes, schema: int, db_hash: str, originals: dict[str, ImageInfo],
) -> dict:
    return {
        "format_version": 1, "library_id": str(library.id), "schema_version": schema,
        "files": {
            IDENTITY: hashlib.sha256(identity).hexdigest(), SNAPSHOT: db_hash,
            **{path: image.sha256 for path, image in originals.items()},
        },
    }


def _serialize(index: dict) -> bytes:
    data = (json.dumps(index, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(data) > MAX_INDEX_BYTES:
        raise LibraryError("备份清单超过 64 MiB，当前版本无法处理。")
    return data


def _report(
    root: Path, library: Library, originals: dict[str, ImageInfo], schema: int,
) -> BackupReport:
    return BackupReport(
        root, library.id, library.name, len(originals),
        sum(image.byte_size for image in originals.values()), schema,
    )


class LocalBackupStore:
    def create(self, library: Library, destination: Path, task: BackupTask) -> BackupReport:
        task.progress("正在准备备份")
        with (
            _errors(), import_access(library, wait=False), encoding_access(library),
            locked_library(library.root) as (current, identity),
        ):
            if current.id != library.id:
                raise LibraryError("素材库已被替换，请重新打开。")
            return self.create_locked(current, identity, destination, task, SCHEMA_VERSION)

    def create_locked(
        self, current: Library, identity: bytes, destination: Path, task: BackupTask, version: int,
    ) -> BackupReport:
        """Caller holds import, encoding and manifest locks, including during a desktop upgrade."""
        with _errors(), _output(destination, current.root, restore=False) as rollback:
            db = destination / SNAPSHOT
            write_new(destination / IDENTITY, identity, rollback)
            write_new(db, b"", rollback)
            snapshot(current, db, task, expected_version=version)
            schema, originals = inventory(db, current.id, task)
            _originals(current.root, originals, task, destination, rollback)
            if _read(destination / IDENTITY, MAX_MANIFEST_BYTES) != identity:
                raise LibraryError("备份的素材库标识校验失败。")
            data = _index(current, identity, schema, _digest(db, task), originals)
            _check_backup_root(destination, published=False)
            _publish(destination, INDEX, _serialize(data), rollback, task)
            return _report(destination, current, originals, schema)

    def read(self, source: Path, destination: Path | None, task: BackupTask) -> BackupReport:
        task.progress("正在校验备份清单")
        with _errors(), ExitStack() as stack:
            raw = _read(source / INDEX, MAX_INDEX_BYTES)
            index = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
            if not isinstance(index, dict) or index.get("format_version") != 1:
                raise LibraryError("不支持的备份格式版本。")
            _check_backup_root(source, published=True)
            identity = _read(source / IDENTITY, MAX_MANIFEST_BYTES)
            library = parse_manifest(source, identity)
            files = index["files"]
            if not isinstance(files, dict) or files.get(IDENTITY) != hashlib.sha256(identity).hexdigest():
                raise LibraryError("素材库标识文件校验失败。")
            db = source / SNAPSHOT
            rollback = stack
            copy = None
            if destination is not None:
                rollback = stack.enter_context(_output(destination, source, restore=True))
                copy = destination / "library.db"
            task.progress("正在校验数据库快照")
            _transfer(db, files[SNAPSHOT], task, copy, rollback)
            schema, originals = inventory(copy or db, library.id, task)
            # Only paths generated from validated image hashes can reach the filesystem.
            expected = _index(library, identity, schema, files[SNAPSHOT], originals)
            if _serialize(index) != _serialize(expected):
                raise LibraryError("备份清单与数据库记录不一致。")
            _originals(source, originals, task, destination, rollback)
            if destination is not None and copy is not None:
                if schema < SCHEMA_VERSION:
                    task.progress("正在升级恢复副本")

                    def track_migration_backup(path: Path) -> None:
                        rollback.callback(undo_creation, path, path.lstat())

                    verify_database(copy, library.id, on_backup=track_migration_backup)
                    schema, migrated = inventory(copy, library.id, task)
                    if schema != SCHEMA_VERSION or migrated != originals:
                        raise LibraryError("升级后素材记录校验失败。")
                _publish(destination, IDENTITY, identity, rollback, task)
            return _report(destination or source, library, originals, schema)
