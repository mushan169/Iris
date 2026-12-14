import hashlib
from pathlib import Path
from typing import BinaryIO

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from iris.domain.assets import InvalidImageError
from iris.infrastructure.storage.images import inspect_image


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP", "BMP"])
def test_inspect_uses_content_and_preserves_source(tmp_path: Path, image_format: str) -> None:
    source = tmp_path / "参考 #1.dat"
    size = (720, 540) if image_format == "BMP" else (19, 23)
    Image.new("RGB", size, "purple").save(source, format=image_format)
    original = source.read_bytes()
    modified = source.stat().st_mtime_ns

    info = inspect_image(source)

    assert info.name == source.name
    assert info.format == image_format
    assert (info.width, info.height) == size
    assert info.byte_size == len(original)
    assert info.sha256 == hashlib.sha256(original).hexdigest()
    assert source.read_bytes() == original
    assert source.stat().st_mtime_ns == modified


def test_digest_depends_on_file_bytes_including_metadata(tmp_path: Path) -> None:
    image = Image.new("RGB", (8, 8), "green")
    original = tmp_path / "sketch.png"
    renamed = tmp_path / "renamed.jpg"
    annotated = tmp_path / "annotated.png"
    image.save(original)
    renamed.write_bytes(original.read_bytes())
    metadata = PngInfo()
    metadata.add_text("Comment", "Iris")
    image.save(annotated, pnginfo=metadata)

    first = inspect_image(original)
    copy = inspect_image(renamed)
    assert copy.format == "PNG"
    assert copy.sha256 == first.sha256
    assert inspect_image(annotated).sha256 != first.sha256


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP", "BMP"])
def test_rejects_truncated_images(tmp_path: Path, image_format: str) -> None:
    source = tmp_path / "truncated.png"
    Image.new("RGB", (16, 16), "red").save(source, format=image_format)
    source.write_bytes(source.read_bytes()[:-1])
    with pytest.raises(InvalidImageError):
        inspect_image(source)


@pytest.mark.parametrize("image_format", ["PNG", "WEBP"])
def test_rejects_animation(tmp_path: Path, image_format: str) -> None:
    source = tmp_path / "animated.png"
    first = Image.new("RGB", (16, 16), "green")
    second = Image.new("RGB", (16, 16), "red")
    first.save(source, format=image_format, save_all=True, append_images=[second])
    with pytest.raises(InvalidImageError):
        inspect_image(source)


def test_rejects_unsupported_and_unreadable_inputs(tmp_path: Path) -> None:
    unsupported = tmp_path / "disguised.jpg"
    Image.new("RGB", (4, 4)).save(unsupported, format="GIF")
    corrupt = tmp_path / "corrupt.png"
    corrupt.write_bytes(b"not an image")
    for source in (unsupported, corrupt, tmp_path, tmp_path / "missing.png"):
        with pytest.raises(InvalidImageError):
            inspect_image(source)


def test_rejects_source_modified_during_inspection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "changing.png"
    Image.new("RGB", (8, 8)).save(source)
    file_digest = hashlib.file_digest

    def concurrent_write(stream: BinaryIO, digest: str) -> object:
        result = file_digest(stream, digest)
        with source.open("ab") as writer:
            writer.write(b"changed")
        return result

    monkeypatch.setattr(hashlib, "file_digest", concurrent_write)
    with pytest.raises(InvalidImageError, match="变化"):
        inspect_image(source)


def test_rejects_pixel_count_above_pillow_warning_threshold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "oversized.png"
    Image.new("RGB", (14, 12)).save(source)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 128)
    with pytest.warns(Image.DecompressionBombWarning), pytest.raises(InvalidImageError, match="像素"):
        inspect_image(source)
