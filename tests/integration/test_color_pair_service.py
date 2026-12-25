"""Match two colors against real R13 palettes of synthetic images."""

import math
from pathlib import Path
from uuid import UUID

import pytest
from PIL import Image

from iris.domain.library import Library
from iris.services import (
    AssetQuery, AssetService, ColorFilter, ColorRange, ImportService, LibraryService,
    PaletteService, TrashService,
)

BLUE = ColorFilter("#0000FF", 0)
ORANGE = ColorFilter("#FF8800", 0)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "双色.irislib")


def add(library: Library, name: str, *bands: tuple[str, int]) -> UUID:
    path = library.root.parent / f"{name}.png"
    with Image.new("RGBA", (sum(width for _, width in bands), 8)) as image:
        left = 0
        for color, width in bands:
            image.paste(color, (left, 0, left + width, image.height))
            left += width
        image.save(path)
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation
    return result.operation.asset.id


def test_swapping_coverage_and_single_color_search(library: Library) -> None:
    a = add(library, "A", (BLUE.hex, 80), (ORANGE.hex, 20))
    b = add(library, "B", (BLUE.hex, 20), (ORANGE.hex, 80))
    add(library, "C", (BLUE.hex, 100))
    palettes = PaletteService(library)
    assert all(result.error is None for result in palettes.index_pending())

    for expected, blue, orange in (
        (a, ColorRange(BLUE, 0.7, 0.9), ColorRange(ORANGE, 0.1, 0.3)),
        (b, ColorRange(BLUE, 0.1, 0.3), ColorRange(ORANGE, 0.7, 0.9)),
    ):
        page = palettes.search_pair(blue, orange)
        assert page.total == 1 and page.pending == 0
        hit, = page.items
        assert hit.asset_id == expected
        assert (hit.first.hex, hit.second.hex) == (BLUE.hex, ORANGE.hex)

    single = AssetService(library).list_assets(query=AssetQuery(color=ORANGE))
    assert single.total == 2 and {item.id for item in single.items} == {a, b}


def test_closed_weight_bounds_use_whole_visible_image(library: Library) -> None:
    d = add(library, "D", (BLUE.hex, 75), (ORANGE.hex, 20), ("white", 5), ("#00000000", 100))
    palettes = PaletteService(library)
    palettes.extract(d)
    blue = ColorRange(BLUE, 0.75, 0.75)
    orange = ColorRange(ORANGE, 0.20, 0.20)
    hit, = palettes.search_pair(blue, orange).items
    assert (hit.asset_id, hit.first.weight, hit.second.weight) == (d, 0.75, 0.20)
    assert palettes.search_pair(ColorRange(BLUE, math.nextafter(0.75, 1)), orange).total == 0
    assert palettes.search_pair(blue, ColorRange(ORANGE, 0, math.nextafter(0.20, 0))).total == 0


def test_overlap_needs_distinct_swatches_and_a_complete_assignment(library: Library) -> None:
    red = ColorFilter("#FF0000", 0)
    warm = add(library, "暖色", (red.hex, 3), (ORANGE.hex, 1))
    add(library, "单色", (red.hex, 4))
    add(library, "只有红符合", (red.hex, 3), (BLUE.hex, 1))
    palettes = PaletteService(library)
    assert all(result.error is None for result in palettes.index_pending())

    # Only the second condition needs rank 1. The first must accept rank 2 at the ΔE boundary.
    near_red = ColorFilter("#FE0000")
    distance = math.dist(near_red.lab, ORANGE.lab)
    exact = ColorRange(red)
    broad = ColorRange(ColorFilter(near_red.hex, distance))
    page = palettes.search_pair(broad, exact)
    assert page.total == 1
    hit, = page.items
    assert (hit.asset_id, hit.first.hex, hit.second.hex) == (warm, ORANGE.hex, red.hex)
    narrower = ColorRange(ColorFilter(near_red.hex, distance - 0.001))
    assert palettes.search_pair(narrower, exact).total == 0


def test_multiple_assignments_yield_one_stable_hit_per_asset_before_paging(
    library: Library,
) -> None:
    for width in (3, 4, 5):
        add(library, str(width), ("#FF0000", width), ("#FE0000", 2), ("#FD0000", 1))
    palettes = PaletteService(library)
    assert all(result.error is None for result in palettes.index_pending())
    expected = AssetService(library).list_assets().items
    condition = ColorRange(ColorFilter("#FF0000", 5))
    for offset, asset in enumerate(expected):
        page = palettes.search_pair(condition, condition, offset=offset, limit=1)
        assert page.total == 3
        hit, = page.items
        assert hit.asset_id == asset.id
        assert (hit.first.hex, hit.second.hex) == ("#FF0000", "#FE0000")
    past_end = palettes.search_pair(condition, condition, offset=3, limit=1)
    assert past_end.items == () and past_end.total == 3


def test_pair_search_counts_only_visible_pending_and_never_extracts(library: Library) -> None:
    key = add(library, "待提色", (BLUE.hex, 4), (ORANGE.hex, 1))
    transparent = add(library, "透明", ("#0000FF00", 2), ("#FF880000", 2))
    source = library.root.parent / "未发布.png"
    with Image.new("RGB", (8, 8), "white") as image:
        image.save(source)
    AssetService(library).prepare_import(source)
    palettes = PaletteService(library)
    assert palettes.extract(transparent) == ()
    pair = ColorRange(BLUE, 0.8), ColorRange(ORANGE, 0.2)
    page = palettes.search_pair(*pair)
    assert page.items == () and page.total == 0 and page.pending == 1
    assert palettes.get(key) is None

    trash = TrashService(library)
    trash.move_to_trash([key])
    assert palettes.search_pair(*pair).pending == 0
    trash.restore([key])
    palettes.extract(key)
    trash.move_to_trash([key])
    assert palettes.search_pair(*pair).total == 0
    trash.restore([key])
    restored = palettes.search_pair(*pair)
    assert restored.total == 1 and restored.pending == 0 and restored.items[0].asset_id == key
