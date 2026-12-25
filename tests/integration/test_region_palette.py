"""Check temporary region palettes against known upright pixels in disposable libraries."""

from hashlib import sha256
from pathlib import Path

import pytest
from PIL import Image

from iris.domain.assets import AssetUnavailableError, InvalidImageError
from iris.services import (
    AssetService, ImageRegion, ImportService, LibraryService, PaletteService, TrashService, colors,
)


@pytest.mark.parametrize("orientation, inverse", [
    (1, None), (2, Image.Transpose.FLIP_LEFT_RIGHT), (3, Image.Transpose.ROTATE_180),
    (4, Image.Transpose.FLIP_TOP_BOTTOM), (5, Image.Transpose.TRANSPOSE),
    (6, Image.Transpose.ROTATE_90), (7, Image.Transpose.TRANSVERSE),
    (8, Image.Transpose.ROTATE_270),
])
def test_region_uses_upright_original_only(
    tmp_path: Path, orientation: int, inverse: Image.Transpose | None, monkeypatch: pytest.MonkeyPatch,
) -> None:
    library = LibraryService().create(tmp_path / "练习.irislib")
    source = tmp_path / "衣袖.png"
    exif = Image.Exif()
    exif[274] = orientation
    with Image.new("RGBA", (13, 7), "blue") as upright:
        upright.paste("red", (9, 3, 13, 7))
        upright.putpixel((9, 3), (0, 255, 0, 128))
        upright.putpixel((12, 6), (0, 0, 255, 0))
        expected = [upright.getpixel((x, y)) for y in range(3, 7) for x in range(9, 13)]
        with (upright.copy() if inverse is None else upright.transpose(inverse)) as stored:
            stored.save(source, exif=exif)
    original = source.read_bytes()
    asset = ImportService(library).import_file(source).operation.asset
    palettes = PaletteService(library)
    region = ImageRegion(9, 3, 13, 7)
    analyze = colors.extract_palette

    def check_crop(image: Image.Image) -> tuple[colors.ColorSwatch, ...]:
        assert image.size == (4, 4)
        assert [image.getpixel((x, y)) for y in range(4) for x in range(4)] == expected
        return analyze(image)

    with monkeypatch.context() as patch:
        patch.setattr(colors, "extract_palette", check_crop)
        red, green = palettes.extract_region(asset.id, region)
    assert (red.hex, green.hex) == ("#FF0000", "#00FF00")
    assert green.weight == pytest.approx(128 / (14 * 255 + 128))
    assert palettes.get(asset.id) is None and palettes.counts() == (0, 1)
    whole = palettes.ensure(asset.id)
    assert whole[0].hex == "#0000FF"
    assert palettes.extract_region(asset.id, ImageRegion(0, 0, 13, 7)) == whole
    assert palettes.extract_region(asset.id, ImageRegion(12, 6, 13, 7)) == ()
    assert palettes.extract_region(asset.id, ImageRegion(11, 6, 12, 7))[0].hex == "#FF0000"
    assert palettes.get(asset.id) == whole and palettes.counts() == (1, 1)
    assert AssetService(library).list_assets().total == 1
    assert source.read_bytes() == (library.root / asset.image.relative_path).read_bytes() == original
    assert sha256(original).hexdigest() == asset.image.sha256


@pytest.mark.parametrize("box", [
    (-1, 0, 3, 4), (0, -1, 3, 4), (0, 0, 0, 1), (0, 0, 1, 0),
    (5, 0, 4, 1), (0, 2, 1, 1), (0.5, 0, 2, 1), (False, 0, 2, 1),
])
def test_reject_invalid_pixel_box(box: tuple[int, int, int, int]) -> None:
    with pytest.raises(ValueError, match="选区"):
        ImageRegion(*box)


def test_region_rejects_padding_hidden_and_tampered_original(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "临时库")
    source = tmp_path / "蓝色.png"
    with Image.new("RGB", (9, 4), "blue") as image:
        image.save(source)
    asset = ImportService(library).import_file(source).operation.asset
    palettes = PaletteService(library)
    region = ImageRegion(0, 0, 2, 3)
    for invalid in (ImageRegion(0, 0, 10, 4), ImageRegion(0, 0, 9, 5), None):
        with pytest.raises(ValueError, match="选区"):
            palettes.extract_region(asset.id, invalid)
    whole = palettes.ensure(asset.id)
    trash = TrashService(library)
    trash.move_to_trash([asset.id])
    with pytest.raises(AssetUnavailableError):
        palettes.extract_region(asset.id, region)
    trash.restore([asset.id])
    original = library.root / asset.image.relative_path
    original.write_bytes(b"!" + original.read_bytes()[1:])
    with pytest.raises(InvalidImageError, match="原图"):
        palettes.extract_region(asset.id, region)
    assert palettes.get(asset.id) == whole
