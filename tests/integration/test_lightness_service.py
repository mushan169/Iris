"""Read-only lightness studies of oriented originals and saved board placements."""

from concurrent.futures import CancelledError
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.assets import Asset, AssetUnavailableError, InvalidImageError
from iris.domain.colors import hex_to_lab
from iris.domain.library import Library
from iris.services import (
    Board, BoardItem, BoardService, ImageRegion, ImageService, ImportService, LibraryService,
    LightnessResult, PaletteService, Raster, TrashService,
)

DETAIL = ImageRegion(3, 0, 6, 3)


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Library, Asset]:
    library = LibraryService().create(tmp_path / "明度练习.irislib")
    source = tmp_path / "灰条.png"
    # Upright, the left half is black. The right half has one pixel per grid cell.
    with Image.new("RGBA", (6, 3), "black") as upright:
        for i, value in enumerate((0, 64, 128, 192, 255, 128)):
            upright.putpixel((3 + i % 3, i // 3), (value, value, value, 255))
        upright.putpixel((3, 2), (255, 255, 255, 128))
        upright.putpixel((5, 2), (255, 255, 255, 0))
        exif = Image.Exif()
        exif[274] = 6
        with upright.transpose(Image.Transpose.ROTATE_90) as stored:
            stored.save(source, exif=exif)
    result = ImportService(library).import_file(source)
    assert result.operation is not None
    return library, result.operation.asset


def snapshot(root: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_whole_and_saved_detail_use_upright_pixels_without_changing_library(
    sample: tuple[Library, Asset], tmp_path: Path,
) -> None:
    library, asset = sample
    assert (asset.image.width, asset.image.height) == (3, 6)
    images = ImageService(library)
    palettes = PaletteService(library)
    boards = BoardService(library)
    palette = palettes.ensure(asset.id)
    thumbnail = images.thumbnail(asset.id)
    item = BoardItem(uuid4(), asset.id, 17, 31, 2, 45, 0, stretch_x=-1.3, stretch_y=.6, region=DETAIL)
    board = boards.save(Board(uuid4(), "光影", 0, (item,)))
    detail, = boards.get(board.id).items
    assert detail.asset_id is not None and detail.region == DETAIL
    before = snapshot(tmp_path)

    light_mass = 2 * 255 + 128
    mass = 5 * 255 + light_mass
    full_mass = mass + 9 * 255
    dark, middle, light = (hex_to_lab(code)[0] for code in ("#404040", "#808080", "#C0C0C0"))
    total = (dark + 2 * middle + light) * 255 + 100 * (255 + 128)
    whole = images.lightness(asset.id)
    assert isinstance(whole, LightnessResult)
    assert (whole.image.width, whole.image.height) == (6, 3)
    assert whole.stats.areas == pytest.approx((12 * 255 / full_mass, 2 * 255 / full_mass, light_mass / full_mass))
    assert whole.stats.mean == pytest.approx(total / full_mass)
    assert whole.stats.grid[0::3] == (0, 0, 0)
    assert images.lightness(asset.id, region=ImageRegion(0, 0, 6, 3)) == whole
    for mode, codes in (
        ("gray", (0, 64, 128, 192, 255, 128)),
        ("three", (0, 0, 119, 255, 255, 119)),
        ("five", (0, 59, 119, 185, 255, 119)),
    ):
        result = images.lightness(detail.asset_id, mode, region=detail.region)
        opaque = b"".join(bytes((v, v, v, 255)) for v in codes)
        assert result.image == Raster(3, 3, opaque + bytes.fromhex("ffffff80 000000ff 00000000"))
        stats = result.stats
        assert stats.areas == pytest.approx((3 * 255 / mass, 2 * 255 / mass, light_mass / mass))
        assert stats.grid[:8] == pytest.approx((0, dark, middle, light, 100, middle, 100, 0))
        assert stats.grid[8] is None
        assert stats.mean == pytest.approx(total / mass)

    assert snapshot(tmp_path) == before
    assert palettes.get(asset.id) == palette and images.thumbnail(asset.id) == thumbnail
    assert boards.get(board.id) == board


def test_transparent_corner_has_no_data_and_does_not_populate_caches(
    sample: tuple[Library, Asset], tmp_path: Path,
) -> None:
    library, asset = sample
    before = snapshot(tmp_path)
    result = ImageService(library).lightness(asset.id, "five", region=ImageRegion(5, 2, 6, 3))
    assert result.image == Raster(1, 1, bytes(4))
    assert result.stats.mean is None and result.stats.areas is None
    assert result.stats.grid == (None,) * 9
    assert snapshot(tmp_path) == before
    assert PaletteService(library).counts() == (0, 1)


@pytest.mark.parametrize("region", [None, DETAIL])
def test_missing_and_tampered_source_never_fall_back_to_cached_pixels(
    sample: tuple[Library, Asset], region: ImageRegion | None,
) -> None:
    library, asset = sample
    images, trash = ImageService(library), TrashService(library)
    images.thumbnail(asset.id)
    expected = images.lightness(asset.id, region=region)
    trash.move_to_trash([asset.id])
    with pytest.raises(AssetUnavailableError):
        images.lightness(asset.id, region=region)
    trash.restore([asset.id])
    assert images.lightness(asset.id, region=region) == expected
    path = library.root / asset.image.relative_path
    path.write_bytes(b"!" + path.read_bytes()[1:])
    with pytest.raises(InvalidImageError):
        images.lightness(asset.id, region=region)


def test_reject_out_of_bounds_and_cancel_before_reading_original(
    sample: tuple[Library, Asset], monkeypatch: pytest.MonkeyPatch,
) -> None:
    library, asset = sample
    images = ImageService(library)
    with pytest.raises(ValueError, match="选区"):
        images.lightness(asset.id, region=ImageRegion(0, 0, 3, 6))
    stop = Event()
    stop.set()
    monkeypatch.setattr(images, "_info", lambda key: pytest.fail("Cancelled analysis read the source"))
    for region in (None, DETAIL):
        with pytest.raises(CancelledError):
            images.lightness(asset.id, region=region, cancel=stop)
