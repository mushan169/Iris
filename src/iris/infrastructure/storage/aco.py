"""Publish complete ACO files outside managed libraries and backups."""

import hashlib
import os
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.library import check_directory_path, check_file, write_new

_CHANGED = "目标文件已变化，请重新确认保存位置。"


@dataclass(frozen=True, slots=True)
class _Destination:
    path: Path
    device: int
    inode: int
    size: int
    modified: int
    digest: bytes


class AcoExistsError(LibraryError):
    """The user must confirm replacement or pick another filename."""

    def __init__(self, destination: _Destination) -> None:
        super().__init__("同名文件已存在，请确认覆盖或另选文件名。")
        self.destination = destination


def _check_location(library: Library, path: Path) -> None:
    check_directory_path(path.parent)
    if not path.parent.is_dir():
        raise LibraryError("导出目录不存在，请重新选择。")
    if path.is_relative_to(library.root):
        raise LibraryError("请在素材库外保存调色盘。")
    for parent in path.parents:
        if (parent.suffix.lower() in {".library", ".irislib"}
                or any(os.path.lexists(parent / name) for name in (
                    "library.json", "library.db", "backup.json", ".iris-incomplete",
                ))
                or ((parent / "metadata.json").exists() and (parent / "images").exists())):
            raise LibraryError("导出位置在素材库或备份内，请另选目录。")


def _existing(path: Path) -> _Destination | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise LibraryError("只能替换独立的普通 ACO 文件，不能覆盖目录或链接。")
    # A sync client may preserve the timestamp and length of a changed file.
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise LibraryError(_CHANGED)
        digest = hashlib.file_digest(stream, "sha256").digest()
    after = path.lstat()
    if (not os.path.samestat(info, after) or after.st_nlink != 1
            or info.st_mtime_ns != after.st_mtime_ns or info.st_size != after.st_size):
        raise LibraryError(_CHANGED)
    return _Destination(path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, digest)


def _publish_new(library: Library, temporary: Path, path: Path) -> None:
    """Never replace an unconfirmed file created during the write."""
    try:
        if os.name == "nt":
            temporary.rename(path)
        else:
            os.link(temporary, path)
    except FileExistsError as exc:
        _check_location(library, path)
        if appeared := _existing(path):
            raise AcoExistsError(appeared) from exc
        raise LibraryError(_CHANGED) from exc


def publish_aco(
    library: Library, path: Path, data: bytes, *, overwrite: bool, existing: AcoExistsError | None = None,
) -> Path:
    if not isinstance(path, Path) or not path.is_absolute() or ".." in path.parts:
        raise LibraryError("请选择完整的 ACO 文件路径。")
    if not path.suffix and path.name and not path.name.endswith((" ", ".")):
        path = path.with_name(path.name + ".aco")
    if (path.suffix.lower() != ".aco" or PureWindowsPath(path.name).is_reserved()
            or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in path.name)):
        raise LibraryError("请输入有效的 .aco 文件名。")
    try:
        _check_location(library, path)
        before = _existing(path)
        if existing is not None and (
            before is None or not isinstance(existing, AcoExistsError) or existing.destination != before
        ):
            raise LibraryError(_CHANGED)
        if before is not None and overwrite is not True:
            raise AcoExistsError(before)
        temporary = path.with_name(f".iris-{uuid4().hex}.tmp")
        with ExitStack() as cleanup:
            # write_new flushes and fsyncs, and registers identity-checked cleanup.
            write_new(temporary, data, cleanup)
            _check_location(library, path)
            check_file(temporary)
            if temporary.read_bytes() != data:
                raise LibraryError("导出文件校验失败，请另选目录重试。")
            if before is not None:
                if _existing(path) != before:
                    raise LibraryError(_CHANGED)
                os.replace(temporary, path)
            else:
                _publish_new(library, temporary, path)
        return path
    except (OSError, ValueError) as exc:
        raise LibraryError("无法保存 ACO 文件，请检查文件占用、目录权限或磁盘空间。") from exc
