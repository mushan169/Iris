"""On-disk layout and ownership checks for a local Iris library."""

import json
import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

from iris.domain.backup import BackupTask
from iris.domain.library import Library, LibraryError, LibraryUpgrade
from iris.infrastructure.database.backup import pending_files
from iris.infrastructure.database.library import (
    SCHEMA_VERSION, initial_database, inspect_database, transaction, upgrade_database, verify_database,
)

DIRECTORIES = (
    "assets",
    "thumbnails",
    "thumbnails/small",
    "thumbnails/medium",
    "indexes",
    "staging",
    "backups",
)
MAX_MANIFEST_BYTES = 64 * 1024


def check_directory_path(root: Path) -> None:
    if not root.is_absolute() or ".." in root.parts:
        raise LibraryError("素材库根目录无效。")
    if root.drive.startswith(("\\\\?\\", "\\\\.\\")):
        raise LibraryError("请选择普通文件系统目录。")
    for path in (*reversed(root.parents), root):
        if os.name == "nt" and (
            path.is_reserved() or ":" in path.name or path.name.endswith((".", " "))
        ):
            raise LibraryError("素材库路径含有无效的 Windows 文件名。")
        if path.is_symlink() or path.is_junction():
            raise LibraryError("素材库路径不能经过符号链接或目录联接。")


def _manifest_bytes(library: Library) -> bytes:
    fields = {
        "id": str(library.id),
        "name": library.name,
        "format_version": library.format_version,
    }
    data = (json.dumps(fields, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if len(data) > MAX_MANIFEST_BYTES:
        raise LibraryError("素材库名称过长。")
    return data


def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise LibraryError("清单文件包含重复字段。")
    return fields


def parse_manifest(root: Path, data: bytes) -> Library:
    if len(data) > MAX_MANIFEST_BYTES:
        raise LibraryError("素材库标识文件过大。")
    try:
        fields = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
        if not isinstance(fields, dict) or not isinstance(fields.get("id"), str):
            raise LibraryError("素材库标识文件缺少有效的 UUID。")
        return Library(
            root=root,
            id=UUID(fields["id"]),
            name=fields["name"],
            format_version=fields["format_version"],
        )
    except (ValueError, KeyError, RecursionError) as exc:
        raise LibraryError("无法解析素材库标识文件 library.json。") from exc


def undo_creation(path: Path, created: os.stat_result) -> None:
    # Leave replaced files and non-empty directories for the owner to inspect.
    with suppress(OSError):
        if not os.path.samestat(path.lstat(), created):
            return
        if stat.S_ISDIR(created.st_mode):
            path.rmdir()
        else:
            path.unlink()


def write_new(path: Path, data: bytes, rollback: ExitStack) -> None:
    with path.open("xb") as stream:
        rollback.callback(undo_creation, path, os.fstat(stream.fileno()))
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def check_file(path: Path) -> None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise LibraryError("素材库文件必须为独立的普通文件。")


class LibraryBusyError(LibraryError):
    """Another process or thread holds the requested library lock."""


def _lock_file(fd: int, *, wait: bool = True) -> None:
    """Hold an exclusive advisory lock until the descriptor is closed."""
    if os.name == "nt":
        import msvcrt
    else:
        import fcntl

    deadline = monotonic() + 5
    while True:
        try:
            if os.name == "nt":
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except (PermissionError, BlockingIOError) as exc:
            if not wait or monotonic() >= deadline:
                raise LibraryBusyError("素材库正忙，请稍后重试。") from exc
            sleep(0.01)


@contextmanager
def locked_library(root: Path) -> Iterator[tuple[Library, bytes]]:
    """Check sidecars only after any active Iris writer has closed its transaction."""
    check_directory_path(root)
    for relative in DIRECTORIES:
        path = root / relative
        if relative.split("/")[0] == "thumbnails" and not os.path.lexists(path):
            # Derived files can be evicted along with their directories.
            continue
        if path.is_symlink() or path.is_junction() or not path.is_dir():
            raise LibraryError(f"素材库目录缺失或不安全：{relative}。")
    for filename in ("library.json", "library.db"):
        check_file(root / filename)
    with (root / "library.json").open("rb") as stream:
        _lock_file(stream.fileno())
        for suffix in ("-journal", "-wal", "-shm"):
            sidecar = root / ("library.db" + suffix)
            if sidecar.exists() or sidecar.is_symlink():
                raise LibraryError("数据库存在事务或共享文件，请先确认素材库已正常关闭。")
        data = stream.read(MAX_MANIFEST_BYTES + 1)
        yield parse_manifest(root, data), data


@contextmanager
def library_access(root: Path) -> Iterator[Library]:
    with locked_library(root) as (library, _):
        yield library


@contextmanager
def _operation_access(library: Library, *, encoding: bool, wait: bool) -> Iterator[None]:
    """Independent locks for original publication and model inference."""
    root = library.root
    directory = root / "assets" if encoding else root
    check_directory_path(directory)
    manifest = root / "library.json"
    check_file(manifest)
    # Leave the short database lock available. Windows locks a separate byte
    # beyond the manifest, while flock can lock the directory itself on POSIX.
    fd = os.open(manifest if os.name == "nt" else directory, os.O_RDONLY)
    try:
        if os.name == "nt":
            os.lseek(fd, MAX_MANIFEST_BYTES + (2 if encoding else 1), os.SEEK_SET)
        _lock_file(fd, wait=wait)
        yield
    finally:
        os.close(fd)


@contextmanager
def import_access(library: Library, *, wait: bool = True) -> Iterator[None]:
    """Keep recovery and file publication mutually exclusive across processes."""
    with _operation_access(library, encoding=False, wait=wait):
        yield


@contextmanager
def encoding_access(library: Library) -> Iterator[None]:
    """Never reclaim an active encoder's work on a concurrent open."""
    try:
        with _operation_access(library, encoding=True, wait=False):
            yield
    except OSError as exc:
        raise LibraryError("无法取得素材库编码锁。") from exc


def check_asset_file(path: Path) -> None:
    """Check the generated hash directory and file before decoding an original."""
    check_directory_path(path.parent)
    check_file(path)


class LocalLibraryStore:
    def __init__(self, *, expected_id: UUID | None = None) -> None:
        self._expected_id = expected_id

    def create(self, library: Library) -> None:
        root = library.root
        try:
            check_directory_path(root)
            manifest = _manifest_bytes(library)
            with ExitStack() as rollback:
                if not root.exists():
                    root.mkdir(parents=True)
                    rollback.callback(undo_creation, root, root.lstat())
                if not root.is_dir() or any(root.iterdir()):
                    raise LibraryError("请选择空目录或尚未创建的目录。")

                # Exclusive mkdir of the first directory also arbitrates concurrent creators.
                for relative in DIRECTORIES:
                    path = root / relative
                    path.mkdir()
                    rollback.callback(undo_creation, path, path.lstat())
                write_new(root / "library.db", initial_database(library.id), rollback)
                write_new(root / "library.json", manifest, rollback)
                rollback.pop_all()
        except (OSError, ValueError, sqlite3.Error) as exc:
            raise LibraryError("创建素材库失败，请检查目录、写入权限和磁盘空间。") from exc

    @contextmanager
    def _access(self, root: Path) -> Iterator[tuple[Library, bytes]]:
        try:
            with locked_library(root) as (library, identity):
                # A removable drive letter may now point at another library.
                # Compare under the manifest lock before any database migration.
                if self._expected_id is not None and self._expected_id != library.id:
                    raise LibraryError("原路径下的素材库已更换。")
                yield library, identity
        except (OSError, ValueError, sqlite3.Error) as exc:
            raise LibraryError("无法读取素材库，请检查文件完整性和读取权限。") from exc

    def load(self, root: Path) -> Library:
        with self._access(root) as (library, _):
            verify_database(root / "library.db", library.id)
            return library

    def inspect(self, root: Path) -> Library | LibraryUpgrade:
        """Check a desktop selection without migrating or starting any recovery."""
        with self._access(root) as (library, _):
            path = root / "library.db"
            version = inspect_database(path, library.id)
            if version == SCHEMA_VERSION:
                return library
            with transaction(path, write=False) as db:
                return LibraryUpgrade(library, version, SCHEMA_VERSION, not pending_files(db, version))

    def upgrade(self, confirmed: LibraryUpgrade, backup: Path | None, task: BackupTask) -> Library:
        """Keep the source locked from revalidation through optional backup and migration."""
        from iris.infrastructure.storage.backup import LocalBackupStore

        library = confirmed.library
        path = library.root / "library.db"
        try:
            with (
                import_access(library, wait=False), encoding_access(library),
                self._access(library.root) as (current, identity),
            ):
                version = inspect_database(path, current.id)
                if (
                    current != library or confirmed.target_version != SCHEMA_VERSION
                    or confirmed.source_version != version or version == SCHEMA_VERSION
                ):
                    raise LibraryError("素材库或数据库版本已变化，请重新打开确认。")
                if backup is not None:
                    task.progress("正在准备升级前备份")
                    copies = LocalBackupStore()
                    report = copies.create_locked(current, identity, backup, task, version)
                    if report.schema_version != version or copies.read(backup, None, task) != report:
                        raise LibraryError("升级前备份与素材库不一致，已取消升级。")
                # Last cancellation checkpoint. Finish the atomic migration once it begins.
                task.progress("正在升级素材库")
                upgrade_database(path, current.id, version)
                return current
        except OSError as exc:
            raise LibraryError("无法锁定素材库，请检查文件完整性和读取权限。") from exc
