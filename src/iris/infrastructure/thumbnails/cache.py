"""Decode verified originals, retaining only replaceable PNGs on disk."""

import os
import struct
from contextlib import suppress
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import uuid4

from PIL import Image, PngImagePlugin

from iris.domain.assets import ImageInfo
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.images import decode_verified
from iris.infrastructure.storage.library import (
    check_asset_file,
    check_directory_path,
    library_access,
    undo_creation,
)

ThumbnailSize = Literal["small", "medium"]
_EDGES = {"small": 256, "medium": 512}
_DECODE_ERRORS = (
    OSError, ValueError, EOFError, SyntaxError, OverflowError, struct.error,
    Image.DecompressionBombError, Image.DecompressionBombWarning,
)


@dataclass(frozen=True, slots=True)
class Raster:
    width: int
    height: int
    rgba: bytes


def render_region(crop: Image.Image, size: ThumbnailSize) -> Raster:
    """Resize an owned upright RGBA crop without using the whole-image cache key."""
    if size not in _EDGES:
        raise ValueError("无效的缩略图尺寸。")
    edge = _EDGES[size]
    crop.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    return Raster(crop.width, crop.height, crop.tobytes())


def _cached(path: Path, digest: str, edge: int) -> Image.Image | None:
    if not os.path.lexists(path):
        return None
    check_asset_file(path)
    try:
        with path.open("rb") as stream:
            data = stream.read(2 * 1024 * 1024 + 1)
        if len(data) > 2 * 1024 * 1024:
            return None
        with Image.open(BytesIO(data), formats=("PNG",)) as image:
            if (
                image.info.get("Iris") != digest
                or max(image.size) > edge
                or image.mode != "RGBA"
            ):
                return None
            image.verify()
        with Image.open(BytesIO(data), formats=("PNG",)) as image:
            return image.copy()
    except _DECODE_ERRORS:
        return None


def discard_thumbnails(library: Library, info: ImageInfo) -> None:
    """Leave unrecognized files and unavailable caches alone."""
    for size, edge in _EDGES.items():
        path = library.root / "thumbnails" / size / info.sha256[:2] / f"{info.sha256}.png"
        with suppress(OSError, LibraryError):
            with library_access(library.root) as current:
                if current.id != library.id:
                    return
                check_asset_file(path)
                original = path.lstat()
                if _cached(path, info.sha256, edge) is not None:
                    check_asset_file(path)
                    undo_creation(path, original)


def _store(library: Library, path: Path, info: ImageInfo, image: Image.Image) -> None:
    """Publish a complete cache entry only if this is still the original library."""
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Iris", info.sha256)
    buffer = BytesIO()
    image.save(buffer, "PNG", pnginfo=metadata)
    temp = path.with_name(f"{uuid4().hex}.tmp")
    created = None
    try:
        with library_access(library.root) as current:
            if current.id != library.id:
                raise LibraryError("素材库已被替换，请重新打开。")
            # A concurrent purge may have removed the original during decoding.
            check_asset_file(library.root / info.relative_path)
            check_directory_path(path.parent)
            path.parent.mkdir(parents=True, exist_ok=True)
            with temp.open("xb") as stream:
                created = os.fstat(stream.fileno())
                stream.write(buffer.getbuffer())
            check_asset_file(temp)
            if not os.path.samestat(created, temp.lstat()):
                raise LibraryError("缩略图临时文件已被替换。")
            if os.path.lexists(path):
                check_asset_file(path)
            temp.replace(path)
            created = None
    except OSError:
        # A full disk or a read-only cache should not block in-memory viewing.
        pass
    finally:
        if created is not None:
            check_directory_path(temp.parent)
            undo_creation(temp, created)


def render(library: Library, info: ImageInfo, size: ThumbnailSize | None) -> Raster:
    if size is not None and size not in _EDGES:
        raise ValueError("无效的缩略图尺寸。")
    original = library.root / info.relative_path
    try:
        check_asset_file(original)
        if original.stat().st_size != info.byte_size:
            raise LibraryError("原图大小与记录不一致。")
        if size is None:
            image = decode_verified(original, info)
        else:
            path = library.root / "thumbnails" / size / info.sha256[:2] / f"{info.sha256}.png"
            check_directory_path(path.parent)
            image = _cached(path, info.sha256, _EDGES[size])
            if image is None:
                image = decode_verified(original, info, _EDGES[size])
                image.info.clear()
                _store(library, path, info, image)
        return Raster(image.width, image.height, image.tobytes())
    except _DECODE_ERRORS as exc:
        raise LibraryError("无法读取图片，请检查原图是否缺失或损坏。") from exc
