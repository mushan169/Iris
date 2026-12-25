"""Verified, immutable avatar copies next to the user's artist configuration."""

import hashlib
import os
import re
import struct
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from PIL import Image

from iris.domain.library import LibraryError
from iris.infrastructure.storage.library import check_directory_path, check_file, write_new
from iris.infrastructure.storage.resource_links import _check_path, _outside_library
from iris.infrastructure.thumbnails.cache import Raster

_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "BMP": "bmp"}
_MAX_BYTES = 10 * 1024 * 1024
_INVALID = "请选择可读取的静态 JPG、PNG、WebP 或 BMP 头像，最长边不超过 4096 像素。"


def valid_avatar_key(value: str) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}\.(?:jpg|png|webp|bmp)", value))


def _read(path: Path) -> bytes:
    try:
        check_directory_path(path)
        check_file(path)
        with path.open("rb") as stream:
            data = stream.read(_MAX_BYTES + 1)
    except (ValueError, OSError, LibraryError) as exc:
        raise LibraryError("头像文件缺失或路径无效。") from exc
    if len(data) > _MAX_BYTES:
        raise LibraryError("头像文件不能超过 10 MiB。")
    return data


def inspect_avatar(path: Path, *, expected: str = "") -> tuple[str, bytes, Raster]:
    """Read only once. Hash, preview and eventual copy must describe the same image."""
    data = _read(path)
    digest = hashlib.sha256(data).hexdigest()
    if expected and digest != expected:
        raise LibraryError("头像内容与清单不一致。")
    try:
        with Image.open(BytesIO(data), formats=list(_FORMATS)) as image:
            if max(image.size) > 4096 or getattr(image, "is_animated", False):
                raise LibraryError(_INVALID)
            key = f"{digest}.{_FORMATS[image.format]}"
            image.load()
            image.thumbnail((64, 64))
            with image.convert("RGBA") as preview:
                return key, data, Raster(preview.width, preview.height, preview.tobytes())
    except (OSError, ValueError, EOFError, SyntaxError, OverflowError, struct.error,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise LibraryError(_INVALID) from exc


class AvatarStore:
    def __init__(self, profile: Path | None) -> None:
        self._profile = profile
        self._memory: dict[str, bytes] = {}

    def read(self, key: str) -> bytes:
        if not valid_avatar_key(key):
            return b""
        if self._profile is None:
            return self._memory.get(key, b"")
        try:
            data = _read(self._profile.parent / "artist_avatars" / key)
        except LibraryError:
            return b""
        return data if hashlib.sha256(data).hexdigest() == key[:64] else b""

    def copy(self, source: Path, *, expected: str = "") -> str:
        key, data, _ = inspect_avatar(source, expected=expected)
        if self._profile is None:
            self._memory[key] = data
            return key
        dest = self._profile.parent / "artist_avatars" / key
        try:
            _check_path(self._profile)
            _outside_library(dest)
            check_directory_path(dest.parent)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if self.read(key):
                return key
            with ExitStack() as cleanup:
                temp = dest.with_name(f".iris-{uuid4().hex}.tmp")
                write_new(temp, data, cleanup)
                check_directory_path(dest.parent)
                check_file(temp)
                if os.path.lexists(dest):
                    check_file(dest)
                os.replace(temp, dest)
        except (OSError, ValueError) as exc:
            raise LibraryError("头像保存失败，请检查个人资料目录权限及磁盘空间。") from exc
        return key
