"""Atomic per-user website and artist files. Export never replaces an existing file."""

import os
from contextlib import ExitStack
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from iris.domain.library import LibraryError
from iris.infrastructure.storage.library import _lock_file, check_directory_path, check_file, write_new

MAX_BYTES = 4 * 1024 * 1024
_CHANGED = "个人资料已被其他窗口修改，请刷新后重试。"


def _check_path(path: Path) -> None:
    if (not isinstance(path, Path) or not path.is_absolute() or path.suffix.lower() != ".json"
            or PureWindowsPath(path.name).is_reserved() or any(c in '<>:"/\\|?*' for c in path.name)):
        raise LibraryError("请选择有效的 .json 文件。")
    check_directory_path(path.parent)


def _outside_library(path: Path) -> None:
    for parent in path.parents:
        if (parent.suffix.lower() in {".library", ".irislib"}
                or any(os.path.lexists(parent / marker) for marker in (
                    "library.json", "library.db", "backup.json", ".iris-incomplete",
                ))
                or ((parent / "metadata.json").exists() and (parent / "images").exists())):
            raise LibraryError("请在素材库和备份目录外保存个人资料。")


def read_links(path: Path, *, missing_ok: bool = False) -> bytes | None:
    try:
        _check_path(path)
        check_file(path)
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except FileNotFoundError as exc:
        if missing_ok:
            return None
        raise LibraryError("找不到个人资料文件，请重新选择。") from exc
    except (OSError, ValueError) as exc:
        raise LibraryError("无法读取个人资料，请检查文件和目录权限。") from exc
    if len(raw) > MAX_BYTES:
        raise LibraryError("个人资料超过 4 MiB，请缩小文件后重试。")
    return raw


def write_links(path: Path, data: bytes, *, previous: bytes | None = None, export: bool = False) -> None:
    """Check the last loaded bytes under a stable lock shared across Iris sessions."""
    if len(data) > MAX_BYTES:
        raise LibraryError("个人资料超过 4 MiB，请减少关联或缩短备注。")
    try:
        _check_path(path)
        _outside_library(path)
        with ExitStack() as cleanup:
            if not export:
                path.parent.mkdir(parents=True, exist_ok=True)
                # A lock on the JSON itself would be lost after os.replace().
                lock = path.with_suffix(".json.lock")
                if os.path.lexists(lock):
                    check_file(lock)
                stream = cleanup.enter_context(lock.open("ab"))
                _lock_file(stream.fileno())
            temp = path.with_name(f".iris-{uuid4().hex}.tmp")
            write_new(temp, data, cleanup)
            _check_path(path)
            _outside_library(path)
            check_file(temp)
            if not export and read_links(path, missing_ok=True) != previous:
                raise LibraryError(_CHANGED)
            if not export and previous is not None:
                os.replace(temp, path)
            elif os.name == "nt":
                temp.rename(path)
            else:
                os.link(temp, path)
    except FileExistsError as exc:
        raise LibraryError("同名文件已存在，请换一个文件名。" if export else _CHANGED) from exc
    except (OSError, ValueError) as exc:
        raise LibraryError("个人资料保存失败，请检查目录权限、文件占用和剩余空间。") from exc
