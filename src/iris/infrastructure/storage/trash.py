"""Check original ownership and content before restoring or unlinking a trash entry."""

import hashlib
import os
from pathlib import Path

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.library import (
    check_asset_file,
    check_directory_path,
    library_access,
)


def _check_unchanged(path: Path, expected: os.stat_result) -> None:
    check_asset_file(path)
    current = path.lstat()
    if (
        not os.path.samestat(current, expected)
        or current.st_size != expected.st_size
        or current.st_mtime_ns != expected.st_mtime_ns
        or current.st_ctime_ns != expected.st_ctime_ns
    ):
        raise LibraryError("库内原图已被替换或修改，操作已停止。")


def verify_original(library: Library, asset: Asset) -> os.stat_result:
    path = library.root / asset.image.relative_path
    try:
        check_asset_file(path)
        # Compare timestamps from the same API. Windows fstat and lstat can
        # report different ctime values for a file renamed after staging.
        before = path.lstat()
        with path.open("rb") as stream:
            if (
                not os.path.samestat(before, os.fstat(stream.fileno()))
                or before.st_size != asset.image.byte_size
                or hashlib.file_digest(stream, "sha256").hexdigest() != asset.image.sha256
            ):
                raise LibraryError("库内原图与登记的内容不一致，操作已取消。")
        _check_unchanged(path, before)
        return before
    except OSError as exc:
        raise LibraryError("无法校验库内原图，请检查文件是否缺失或被占用。") from exc


def remove_original(library: Library, asset: Asset, verified: os.stat_result) -> None:
    with library_access(library.root) as current:
        if current.id != library.id:
            raise LibraryError("素材库已被替换，请重新打开。")
        path = library.root / asset.image.relative_path
        _check_unchanged(path, verified)
        path.unlink()


def original_present(library: Library, asset: Asset) -> bool:
    """Only a missing leaf in an intact hash directory can finish a pending purge."""
    path = library.root / asset.image.relative_path
    check_directory_path(path.parent)
    try:
        check_asset_file(path)
    except FileNotFoundError:
        if not path.parent.is_dir():
            raise LibraryError("原图目录缺失，请检查素材库后重新打开。")
        return False
    return True
