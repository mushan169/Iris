"""On-disk layout and ownership checks for a local Iris library."""

import json
import os
import sqlite3
import stat
from contextlib import ExitStack, suppress
from pathlib import Path
from uuid import UUID

from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import initial_database, verify_database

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


def _check_root(root: Path) -> None:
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


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise LibraryError("素材库标识文件包含重复字段。")
    return fields


def _read_manifest(root: Path) -> Library:
    with (root / "library.json").open("rb") as stream:
        data = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(data) > MAX_MANIFEST_BYTES:
        raise LibraryError("素材库标识文件过大。")
    try:
        fields = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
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


def _undo_creation(path: Path, created: os.stat_result) -> None:
    # Leave replaced files and non-empty directories for the owner to inspect.
    with suppress(OSError):
        if not os.path.samestat(path.lstat(), created):
            return
        if stat.S_ISDIR(created.st_mode):
            path.rmdir()
        else:
            path.unlink()


def _write_new(path: Path, data: bytes, rollback: ExitStack) -> None:
    with path.open("xb") as stream:
        rollback.callback(_undo_creation, path, os.fstat(stream.fileno()))
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


class LocalLibraryStore:
    def create(self, library: Library) -> None:
        root = library.root
        try:
            _check_root(root)
            manifest = _manifest_bytes(library)
            with ExitStack() as rollback:
                if not root.exists():
                    root.mkdir(parents=True)
                    rollback.callback(_undo_creation, root, root.lstat())
                if not root.is_dir() or any(root.iterdir()):
                    raise LibraryError("请选择空目录或尚未创建的目录。")

                # Exclusive mkdir of the first directory also arbitrates concurrent creators.
                for relative in DIRECTORIES:
                    path = root / relative
                    path.mkdir()
                    rollback.callback(_undo_creation, path, path.lstat())
                _write_new(root / "library.db", initial_database(library.id), rollback)
                _write_new(root / "library.json", manifest, rollback)
                rollback.pop_all()
        except (OSError, ValueError, sqlite3.Error) as exc:
            raise LibraryError("创建素材库失败，请检查目录、写入权限和磁盘空间。") from exc

    def load(self, root: Path) -> Library:
        try:
            _check_root(root)
            for relative in DIRECTORIES:
                path = root / relative
                if path.is_symlink() or path.is_junction() or not path.is_dir():
                    raise LibraryError(f"素材库目录缺失或不安全：{relative}。")
            for filename in ("library.json", "library.db"):
                info = (root / filename).lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise LibraryError(f"素材库文件必须为独立的普通文件：{filename}。")

            library = _read_manifest(root)
            for suffix in ("-journal", "-wal", "-shm"):
                sidecar = root / ("library.db" + suffix)
                if sidecar.exists() or sidecar.is_symlink():
                    raise LibraryError("数据库存在事务或共享文件，请先确认素材库已正常关闭。")
            verify_database(root / "library.db", library.id)
            return library
        except (OSError, ValueError, sqlite3.Error) as exc:
            raise LibraryError("无法读取素材库，请检查文件完整性和读取权限。") from exc
