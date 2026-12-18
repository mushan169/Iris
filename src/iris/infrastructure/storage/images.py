"""Read-only validation and byte-level fingerprints of import candidates."""

import hashlib
import os
import struct
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps

from iris.domain.assets import SUPPORTED_FORMATS, ImageInfo, InvalidImageError

PNG_IEND_CRC = b"\xae\x42\x60\x82"


def decode_verified(path: Path, info: ImageInfo, edge: int | None = None) -> Image.Image:
    """Decode a previously inspected original or reference with identical orientation."""
    try:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != info.sha256:
                raise InvalidImageError("原图内容已更改，请检查图片。")
            stream.seek(0)
            with Image.open(stream, formats=(info.format,)) as image:
                if Image.MAX_IMAGE_PIXELS and image.width * image.height > Image.MAX_IMAGE_PIXELS:
                    raise InvalidImageError("图片像素数超过安全解码上限。")
                if image.size != (info.width, info.height):
                    raise InvalidImageError("原图尺寸与记录不一致。")
                if edge:
                    image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
                ImageOps.exif_transpose(image, in_place=True)
                return image.convert("RGBA")
    except (OSError, ValueError, EOFError, SyntaxError, OverflowError, struct.error,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise InvalidImageError("无法读取图片，请检查原图是否缺失或损坏。") from exc


def _decode_image(stream: BinaryIO) -> tuple[str, int, int]:
    with Image.open(stream, formats=SUPPORTED_FORMATS) as image:
        if image.format not in SUPPORTED_FORMATS or getattr(image, "n_frames", 1) != 1:
            raise InvalidImageError("仅支持静态 JPEG、PNG、WebP 和 BMP 图片。")
        limit = Image.MAX_IMAGE_PIXELS
        if limit is not None and image.width * image.height > limit:
            raise InvalidImageError("图片像素数超过安全解码上限。")
        if image.format == "PNG":
            # Pillow verifies PNG chunks up to IEND but leaves its checksum unread.
            image.verify()
            if stream.read(4) != PNG_IEND_CRC:
                raise InvalidImageError("PNG 结束块缺失或损坏。")
            stream.seek(0)
            with Image.open(stream, formats=("PNG",)) as png:
                png.load()
        else:
            image.load()
        return image.format, image.width, image.height


def inspect_image(source: Path) -> ImageInfo:
    """Verify a single static image and hash the original bytes on the same handle."""
    try:
        if not source.is_file():
            raise InvalidImageError("请选择可读取的图片文件。")
        with source.open("rb") as stream:
            before = os.fstat(stream.fileno())
            image_format, width, height = _decode_image(stream)
            stream.seek(0)
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            after = source.stat()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise InvalidImageError("图片像素数超过安全解码上限。") from exc
    except (OSError, ValueError, EOFError, SyntaxError, OverflowError, struct.error) as exc:
        raise InvalidImageError("图片无法读取、格式不支持或内容损坏。") from exc

    if (
        not os.path.samestat(before, after)
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
    ):
        raise InvalidImageError("检查期间源文件已变化，请重试。")
    return ImageInfo(
        name=source.name,
        sha256=digest,
        format=image_format,
        width=width,
        height=height,
        byte_size=before.st_size,
    )
