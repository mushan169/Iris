"""M7-02 queries over real imported PNGs, including the shared asset and ranking filters."""

import math
from dataclasses import replace
from pathlib import Path
from unittest.mock import create_autospec
from uuid import UUID

import pytest
from PIL import Image

from iris.ai import ImageEncoder
from iris.domain.library import Library, LibraryError
from iris.services import (
    AssetQuery, AssetService, ColorFilter, ColorRange, Embedding, EmbeddingService,
    FolderService, ImportService, LibraryService, MetadataPatch, MetadataService, ModelInfo,
    PaletteService, SearchService, SmartFolderService, TrashService,
)

BLUE = "#0000FF"
ORANGE = "#FF8800"
WHITE = "#FFFFFF"


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "配色.irislib")


def add(library: Library, name: str, *bands: tuple[str, int], index: bool = True) -> UUID:
    path = library.root.parent / f"{name}.png"
    with Image.new("RGBA", (sum(width for _, width in bands), 8)) as image:
        left = 0
        for code, width in bands:
            image.paste(code, (left, 0, left + width, image.height))
            left += width
        image.save(path)
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation
    key = result.operation.asset.id
    if index:
        PaletteService(library).extract(key)
    return key


def exact(code: str, low: float = 0, high: float = 1) -> ColorRange:
    return ColorRange(ColorFilter(code, 0), low, high)


def test_color_query_contract() -> None:
    blue, orange = exact(BLUE), exact(ORANGE)
    assert not AssetQuery().active
    assert AssetQuery(color_ranges=(blue, orange)).active
    for invalid in (None, (blue,), (blue,) * 6, (blue, orange.color), [blue, orange]):
        with pytest.raises(ValueError):
            AssetQuery(color_ranges=invalid)
    with pytest.raises(ValueError):
        AssetQuery(color=blue.color, color_ranges=(blue, orange))
    with pytest.raises(ValueError):
        AssetQuery(color_ranges=(exact(BLUE, 0.7), exact(ORANGE, 0.2), exact(WHITE, 0.11)))


def test_r23_swapped_coverage_single_color_and_third_condition(library: Library) -> None:
    assets = AssetService(library)
    pair = (exact(BLUE, 0.7, 0.9), exact(ORANGE, 0.1, 0.3))
    blue_main = AssetQuery(color_ranges=pair)
    orange_main = AssetQuery(color_ranges=(exact(BLUE, 0.1, 0.3), exact(ORANGE, 0.7, 0.9)))
    empty = assets.list_assets(query=blue_main)
    assert not empty.items and empty.total == empty.pending == 0
    a = add(library, "A", (BLUE, 80), (ORANGE, 20))
    b = add(library, "B", (BLUE, 20), (ORANGE, 80))
    add(library, "C", (BLUE, 100))
    for query, key in ((blue_main, a), (orange_main, b)):
        page = assets.list_assets(query=query)
        hit, = page.items
        assert hit.id == key and page.total == 1 and page.pending == 0
        legacy, = PaletteService(library).search_pair(*query.color_ranges).items
        assert (legacy.asset_id, legacy.first, legacy.second) == (hit.id, *hit.matched_colors)
    single = assets.list_assets(query=AssetQuery(color=ColorFilter(ORANGE, 0)))
    assert {item.id for item in single.items} == {a, b}
    assert all(item.matched_colors == () for item in single.items)

    d = add(library, "D", (BLUE, 75), (ORANGE, 20), (WHITE, 5), ("#00000000", 100))
    assert {item.id for item in assets.list_assets(query=blue_main).items} == {a, d}
    triple = AssetQuery(color_ranges=(*pair, exact(WHITE, 0.05, 0.10)))
    hit, = assets.list_assets(query=triple).items
    assert hit.id == d
    assert [(c.hex, c.weight) for c in hit.matched_colors] == [
        (BLUE, 0.75), (ORANGE, 0.2), (WHITE, 0.05),
    ]
    excluded = AssetQuery(color_ranges=(*pair, exact(WHITE, math.nextafter(0.05, 1))))
    assert assets.list_assets(query=excluded).total == 0


def test_four_and_five_colors_keep_query_order_and_absolute_weights(library: Library) -> None:
    bands = ((BLUE, 40), (ORANGE, 25), (WHITE, 20), ("#00FF00", 10), ("#000000", 5))
    key = add(library, "五色", *bands)
    assets = AssetService(library)
    for count in (4, 5):
        expected = [(code, width / 100) for code, width in reversed(bands[:count])]
        query = AssetQuery(color_ranges=tuple(exact(code, w, w) for code, w in expected))
        hit, = assets.list_assets(query=query).items
        assert hit.id == key
        assert [(c.hex, c.weight) for c in hit.matched_colors] == expected
    absent = replace(query, color_ranges=(exact("#000000", 0, 0), *query.color_ranges[1:]))
    assert assets.list_assets(query=absent).total == 0


def test_five_overlapping_ranges_preserve_the_only_choices_for_later_slots(library: Library) -> None:
    reds = ("#FF0000", "#FE0000", "#FD0000", "#FC0000", "#FB0000")
    bands = tuple(zip(reds, (40, 25, 20, 10, 5), strict=True))
    key = add(library, "五种红", *bands)
    add(library, "只有四种红", *bands[:4], (BLUE, 5))
    distance = math.dist(exact(reds[0]).color.lab, exact(reds[4]).color.lab)
    broad = ColorRange(ColorFilter(reds[0], distance))
    # Ranks 1–3 are required at the end. Ranks 4 and 5 can match either of the first two.
    query = AssetQuery(color_ranges=(broad, broad, *(exact(code) for code in reds[:3])))
    assets = AssetService(library)
    page = assets.list_assets(query=query)
    hit, = page.items
    assert page.total == 1 and hit.id == key
    assert tuple(c.hex for c in hit.matched_colors) == reds[3:] + reds[:3]
    narrower = ColorRange(ColorFilter(reds[0], distance - 0.001))
    assert assets.list_assets(query=replace(
        query, color_ranges=(narrower, narrower, *query.color_ranges[2:]),
    )).total == 0


def test_scoped_pending_count_stable_pages_and_clear(library: Library) -> None:
    assets = AssetService(library)
    folders = FolderService(library)
    folder = folders.create("暖色")
    metadata = MetadataService(library)
    # Several rank assignments per matching asset. There must still be one result per ID.
    keys = [
        add(library, f"练习{i}", ("#FF0000", i + 3), ("#FE0000", 2), ("#FD0000", 1))
        for i in range(5)
    ]
    hits, outside, untagged = keys[:3], keys[3], keys[4]
    pending = add(library, "练习待提色", (BLUE, 10), index=False)
    other_pending = add(library, "练习库外组", (BLUE, 11), index=False)
    no_tag = add(library, "练习无标签", (BLUE, 12), index=False)
    no_text = add(library, "别的名字", (BLUE, 13), index=False)
    transparent = add(library, "练习透明", ("#00000000", 6))
    folders.add_assets(folder.id, [*hits, untagged, pending, no_tag, no_text, transparent])
    tagged = [*hits, outside, pending, other_pending, no_text, transparent]
    metadata.update(tagged, MetadataPatch(add_tags=("绘画", "绘画练习")))
    metadata.update([hits[1]], MetadataPatch(rating=5))
    filters = AssetQuery(text="练习", field="name", tag="绘画")
    red = ColorRange(ColorFilter("#FF0000", 5))
    query = replace(filters, color_ranges=(red,) * 3)
    for order in ("name", "newest", "oldest", "rating", "size"):
        cleared = assets.list_assets(query=filters, folder_id=folder.id, order=order)
        assert {a.id for a in cleared.items} == {*hits, pending, transparent}
        assert all(not a.matched_colors for a in cleared.items)
        expected = [a.id for a in cleared.items if a.id in hits]
        pages = [
            assets.list_assets(query=query, folder_id=folder.id, order=order, offset=i, limit=2)
            for i in (0, 2, 4)
        ]
        assert all(p.total == 3 and p.pending == 1 for p in pages)
        assert [len(p.items) for p in pages] == [2, 1, 0]
        assert [a.id for p in pages for a in p.items] == expected
    assert PaletteService(library).get(pending) is None
    assert assets.list_assets(query=query).pending == 2
    trash = TrashService(library)
    trash.move_to_trash([pending, hits[0]])
    page = assets.list_assets(query=query, folder_id=folder.id)
    assert page.total == 2 and page.pending == 0
    trash.restore([pending, hits[0]])
    assert assets.list_assets(query=query, folder_id=folder.id).pending == 1
    PaletteService(library).extract(pending)
    page = assets.list_assets(query=query, folder_id=folder.id)
    assert page.total == 3 and page.pending == 0


def test_smart_folders_do_not_save_partial_criteria(library: Library) -> None:
    service = SmartFolderService(library)
    rule = service.create("原规则", AssetQuery(text="蓝"))
    combined = replace(rule.query, color_ranges=(exact(BLUE), exact(ORANGE)))
    with pytest.raises(LibraryError):
        service.create("新规则", combined)
    with pytest.raises(LibraryError):
        service.update(replace(rule, query=combined))
    assert service.list_folders() == (rule,)


def test_color_ranges_filter_semantic_candidates_before_top_k(library: Library) -> None:
    reference = add(library, "参考", (WHITE, 10))
    near = add(library, "更相似但缺橙", (WHITE, 4), (BLUE, 6))
    first = add(library, "配色一", (BLUE, 5), (WHITE, 3), (ORANGE, 2))
    second = add(library, "配色二", (ORANGE, 6), (WHITE, 3), (BLUE, 1))
    model = ModelInfo(
        provider="test", checkpoint="rgb", revision="r1", weights_sha256="0" * 64,
        preprocessing_signature="first-pixel", dimension=3, supports_text=False,
    )
    encoder = create_autospec(ImageEncoder, instance=True)
    encoder.model_info.return_value = model
    encoder.encode_images.side_effect = lambda images: (
        Embedding.from_values(model, "image", images[0].getpixel((0, 0))[:3]),
    )
    assert len(list(EmbeddingService(library).index_pending(encoder))) == 4
    search = SearchService(library)
    query = AssetQuery(color_ranges=(exact(WHITE), exact(BLUE), exact(ORANGE)))
    assert search.by_asset(reference, model, top_k=1)[0].asset_id == near
    assert search.by_asset(reference, model, top_k=1, query=query)[0].asset_id == second
    result = AssetService(library).get_assets((second, near, first), color_ranges=query.color_ranges)
    assert [a.id for a in result] == [second, first]
    assert all(tuple(c.hex for c in a.matched_colors) == (WHITE, BLUE, ORANGE) for a in result)
