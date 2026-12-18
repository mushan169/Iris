from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError
from iris.infrastructure.thumbnails import cache
from iris.services import AssetService, ImageService, ImportService, LibraryService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "素材.irislib")


def publish(library: Library, source: Path) -> Asset:
    result = ImportService(library).import_file(source)
    assert result.status == "imported" and result.operation
    return result.operation.asset


@pytest.fixture
def asset(library: Library, tmp_path: Path) -> Asset:
    source = tmp_path / "透明.png"
    Image.new("RGBA", (800, 400), (20, 60, 250, 90)).save(source)
    return publish(library, source)


def test_paging_is_stable_and_only_includes_published_assets(
    library: Library, tmp_path: Path
) -> None:
    service = AssetService(library)
    assert service.list_assets().total == 0
    for i, name in enumerate(["B", "a", "c", "pending", "failed"]):
        source = tmp_path / f"{name}.bmp"
        Image.new("RGB", (i + 1, 10)).save(source)
        if i < 3:
            publish(library, source)
        else:
            operation = service.prepare_import(source).operation
            if i == 4:
                service.fail_import(operation.id, "copy_failed")
    for order, names in [
        ("oldest", "Bac"), ("newest", "caB"), ("name", "aBc"), ("size", "caB"),
    ]:
        page = service.list_assets(order=order, limit=2)
        last = service.list_assets(order=order, offset=2, limit=2)
        assert page.total == last.total == 3
        assert [a.image.name for a in page.items + last.items] == [f"{n}.bmp" for n in names]
    assert not service.list_assets(offset=4).items
    for options in ({"limit": 0}, {"offset": -1}, {"order": "name; DELETE FROM assets"}):
        with pytest.raises(ValueError):
            service.list_assets(**options)
    assert service.list_assets().total == 3
    with pytest.raises(LibraryError):
        ImageService(library).preview(service.pending_imports()[0].asset.id)


def test_cache_preserves_alpha_and_does_not_decode_on_hit(
    library: Library, asset: Asset, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = ImageService(library)
    small = service.thumbnail(asset.id)
    assert (small.width, small.height) == (256, 128)
    assert small.rgba[3] == 90
    medium = service.thumbnail(asset.id, "medium")
    assert (medium.width, medium.height) == (512, 256)
    original = service.preview(asset.id)
    assert (original.width, original.height) == (800, 400)
    assert original.rgba[:4] == bytes([20, 60, 250, 90])
    monkeypatch.setattr(cache, "decode_verified", lambda *args: pytest.fail("unexpected decode"))
    assert service.thumbnail(asset.id) == small
    assert service.thumbnail(asset.id, "medium") == medium
    with pytest.raises(ValueError):
        service.thumbnail(asset.id, "../assets")


def test_deleted_cache_directories_and_damaged_png_are_rebuilt(
    library: Library, asset: Asset, tmp_path: Path
) -> None:
    service = ImageService(library)
    original = library.root / asset.image.relative_path
    before = original.read_bytes()
    expected = service.thumbnail(asset.id)
    folder = library.root / "thumbnails"
    (entry,) = folder.rglob("*.png")
    entry.write_bytes(b"corrupt")
    assert service.thumbnail(asset.id) == expected
    with Image.open(entry) as image:
        image.verify()
    folder.rename(tmp_path / "evicted")
    reopened = LibraryService().open(library.root)
    assert ImageService(reopened).thumbnail(asset.id) == expected
    assert entry.is_file() and original.read_bytes() == before


def test_orientation_and_preview_ignore_thumbnail(
    library: Library, tmp_path: Path
) -> None:
    photo = tmp_path / "旋转.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (900, 450)).save(photo, exif=exif)
    asset = publish(library, photo)
    images = ImageService(library)
    small = images.thumbnail(asset.id)
    assert (small.width, small.height) == (128, 256)
    full = images.preview(asset.id)
    assert (full.width, full.height) == (450, 900)
    path = library.root / asset.image.relative_path
    data = path.read_bytes()
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(LibraryError, match="内容已更改"):
        images.preview(asset.id)
    path.rename(tmp_path / "missing.jpg")
    with pytest.raises(LibraryError):
        images.thumbnail(asset.id)


def test_cache_write_error_still_returns_pixels(
    library: Library, asset: Asset, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: object) -> None:
        raise OSError("cache full")

    monkeypatch.setattr(Path, "replace", fail)
    assert ImageService(library).thumbnail(asset.id).width == 256
    assert not list((library.root / "thumbnails").rglob("*.tmp"))


def test_concurrent_cache_misses_leave_one_valid_entry(library: Library, asset: Asset) -> None:
    with ThreadPoolExecutor(max_workers=4) as pool:
        images = list(pool.map(ImageService(library).thumbnail, [asset.id] * 4))
    assert len(set(images)) == 1
    (path,) = [p for p in (library.root / "thumbnails").rglob("*") if p.is_file()]
    with Image.open(path) as image:
        image.verify()


def test_stale_library_cannot_write_to_replacement(
    library: Library, asset: Asset, tmp_path: Path
) -> None:
    library.root.rename(tmp_path / "old")
    LibraryService().create(library.root)
    with pytest.raises(LibraryError):
        ImageService(library).thumbnail(asset.id)
    assert not list((library.root / "thumbnails").rglob("*.png"))
