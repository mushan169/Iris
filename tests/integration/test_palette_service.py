"""Exercise palette persistence, incremental extraction and shared candidate filtering."""

import math
from collections.abc import Sequence
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.assets import AssetPage, AssetUnavailableError
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetQuery, AssetService, ColorFilter, ColorSwatch, Embedding, EmbeddingService,
    FolderService, ImageService, ImportService, LibraryService, MetadataPatch,
    MetadataService, ModelInfo, PaletteService, SearchService, TrashService,
)
from iris.services import colors as color_service


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "色彩.irislib")


def add(library: Library, name: str, main: str, accent: str | None = None) -> UUID:
    path = library.root.parent / f"{name}.png"
    with Image.new("RGBA", (40, 24), main) as image:
        if accent:
            image.paste(accent, (30, 0, 40, 24))
        image.save(path)
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation
    return result.operation.asset.id


def test_palette_round_trip_distinguishes_empty_from_pending(library: Library) -> None:
    key = add(library, "冷暖", "#002244", "#FF8800")
    transparent = add(library, "全透明", "#FF880000")
    palettes = PaletteService(library)
    assert palettes.get(key) is None and palettes.counts() == (0, 2)
    colors = palettes.extract(key)
    assert [(c.hex, c.weight) for c in colors] == [("#002244", 0.75), ("#FF8800", 0.25)]
    assert palettes.extract(transparent) == ()
    assert palettes.counts() == (2, 2)

    moved = library.root.rename(library.root.with_name("移动后.irislib"))
    reopened = LibraryService().open(moved)
    palettes = PaletteService(reopened)
    assert palettes.get(key) == colors and palettes.get(transparent) == ()
    assert not list(palettes.index_pending())
    query = AssetQuery(color=ColorFilter("#ff8800", 0))
    assert query.active
    with pytest.raises(ValueError):
        AssetQuery(color="#FF8800")
    hits = AssetService(reopened).list_assets(query=query)
    assert [item.id for item in hits.items] == [key]


def test_lab_distance_and_combined_filters_keep_distinct_pages(library: Library) -> None:
    mixed = add(library, "光影1", "#FF8800", "#FF0000")
    warm = add(library, "光影2", "#FF8800")
    cold = add(library, "光影3", "#0000FF")
    untagged = add(library, "光影4", "#FE0000")
    outside = add(library, "光影5", "#FF0000")
    palettes = PaletteService(library)
    assets = AssetService(library)
    query = AssetQuery(color=ColorFilter("#FF0000", 0))
    assert assets.list_assets(query=query).total == 0
    assert all(result.error is None for result in palettes.index_pending())
    assert {a.id for a in assets.list_assets(query=query).items} == {mixed, outside}

    orange, = palettes.get(warm)
    distance = math.dist(query.color.lab, orange.lab)
    assert 1 < distance < 100
    folders = FolderService(library)
    folder = folders.create("练习")
    folders.add_assets(folder.id, [mixed, warm, cold, untagged])
    MetadataService(library).update(
        [mixed, warm, cold, outside], MetadataPatch(add_tags=("光影",), rating=4),
    )

    def page(tolerance: float, offset: int) -> AssetPage:
        filters = AssetQuery(
            text="光影", tag="光影", rating=4, color=ColorFilter("#FF0000", tolerance),
        )
        return assets.list_assets(
            folder_id=folder.id, query=filters, order="name", offset=offset, limit=1,
        )

    assert page(distance - 0.001, 0).total == 1
    first, second, empty = (page(distance, i) for i in range(3))
    assert first.total == second.total == empty.total == 2
    assert first.items[0].id == mixed and second.items[0].id == warm and not empty.items


def test_cancel_then_resume_and_retry_tampered_original(library: Library) -> None:
    keys = [add(library, name, name) for name in ("red", "green", "blue")]
    palettes = PaletteService(library)
    stop = Event()
    work = palettes.index_pending(cancel=stop)
    done = next(work)
    assert done.error is None
    stop.set()
    assert not list(work) and palettes.counts() == (1, 3)
    assert not list(palettes.index_pending(cancel=stop))
    keys.remove(done.asset_id)
    bad, good = keys
    asset = AssetService(library).get_asset(bad)
    ImageService(library).thumbnail(bad)
    path = library.root / asset.image.relative_path
    original = path.read_bytes()
    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    results = {r.asset_id: r for r in palettes.index_pending()}
    assert results.keys() == {bad, good} and results[good].error is None
    assert results[bad].name == asset.image.name and results[bad].error
    assert str(library.root) not in results[bad].error
    assert palettes.get(bad) is None and palettes.counts() == (2, 3)
    path.write_bytes(original)
    retry, = palettes.index_pending()
    assert retry.asset_id == bad and retry.error is None
    assert palettes.counts() == (3, 3)
    assert path.read_bytes() == (library.root.parent / asset.image.name).read_bytes()


def test_trash_during_extraction_prevents_publication_and_import_waits_for_next_run(
    library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = add(library, "现有", "#000000")
    palettes = PaletteService(library)
    trash = TrashService(library)
    extract = color_service.extract_palette

    def during_extraction(image: Image.Image) -> tuple[ColorSwatch, ...]:
        colors = extract(image)
        trash.move_to_trash([key])
        add(library, "稍后", "#FFFFFF")
        return colors

    with monkeypatch.context() as patch:
        patch.setattr(color_service, "extract_palette", during_extraction)
        assert not list(palettes.index_pending())
    assert palettes.counts() == (0, 1)
    trash.restore([key])
    assert palettes.get(key) is None
    assert {result.name for result in palettes.index_pending()} == {"现有.png", "稍后.png"}
    assert palettes.counts() == (2, 2)


def test_unpublished_and_trashed_assets_are_hidden_until_restored(library: Library) -> None:
    palettes = PaletteService(library)
    source = library.root.parent / "暂存.png"
    Image.new("RGB", (4, 2), "white").save(source)
    assets = AssetService(library)
    unpublished = assets.prepare_import(source).operation.asset.id
    key = add(library, "夜景", "#000044")
    colors = palettes.extract(key)
    trash = TrashService(library)
    trash.move_to_trash([key])
    query = AssetQuery(color=ColorFilter("#000044", 0))
    assert assets.list_assets(query=query).total == 0
    assert palettes.counts() == (0, 0) and not list(palettes.index_pending())
    for hidden in (unpublished, key, uuid4()):
        with pytest.raises(AssetUnavailableError):
            palettes.get(hidden)
        with pytest.raises(AssetUnavailableError):
            palettes.extract(hidden)
    trash.restore([key])
    assert palettes.get(key) == colors and palettes.counts() == (1, 1)
    assert assets.list_assets(query=query).total == 1
    trash.move_to_trash([key])
    trash.delete_permanently([key], confirmed=True)
    with transaction(library.root / "library.db", write=False) as db:
        assert not db.execute("SELECT 1 FROM palettes").fetchall()
        assert not db.execute("SELECT 1 FROM colors").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_second_swatch_failure_rolls_back_creation_and_replacement(library: Library) -> None:
    existing = add(library, "旧", "#FF0000", "#0000FF")
    fresh = add(library, "新", "#00FF00", "#0000FF")
    palettes = PaletteService(library)
    before = palettes.extract(existing)
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("""
            CREATE TRIGGER reject_blue BEFORE INSERT ON colors WHEN NEW.hex = '#0000FF'
            BEGIN SELECT RAISE(ABORT, 'simulated write error'); END
        """)
    for key in (fresh, existing):
        with pytest.raises(LibraryError):
            palettes.extract(key)
    assert palettes.counts() == (1, 2)
    assert palettes.get(fresh) is None and palettes.get(existing) == before
    green = AssetQuery(color=ColorFilter("#00FF00"))
    assert AssetService(library).list_assets(query=green).total == 0


def test_incomplete_cached_palette_can_be_rebuilt(library: Library) -> None:
    key = add(library, "色块", "#00FF00", "#FF00FF")
    palettes = PaletteService(library)
    expected = palettes.extract(key)
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("DELETE FROM colors WHERE asset_id = ? AND rank = 2", (str(key),))
    with pytest.raises(LibraryError):
        palettes.get(key)
    assert palettes.ensure(key) == palettes.get(key) == expected


class PixelEncoder:
    """Rank red before blue for the same reference without any model dependencies."""

    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def model_info(self) -> ModelInfo:
        return ModelInfo(
            provider="test", checkpoint="rgb", revision="1", weights_sha256="a" * 64,
            preprocessing_signature="rgba", dimension=3,
        )

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        return tuple(
            Embedding.from_values(self.model_info(), "image", image.getpixel((0, 0))[:3])
            for image in images
        )

    def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        return tuple(Embedding.from_values(self.model_info(), "text", (1, 0, 0)) for _ in texts)


def test_color_is_applied_before_semantic_top_k(library: Library) -> None:
    red = add(library, "红", "#FF0000")
    blue = add(library, "蓝", "#0000FF")
    encoder = PixelEncoder()
    assert len(list(EmbeddingService(library).index_pending(encoder))) == 2
    search = SearchService(library)
    query = AssetQuery(color=ColorFilter("#0000FF", 0))
    assert search.by_text("红", encoder, top_k=1)[0].asset_id == red
    assert search.by_text("红", encoder, query=query) == ()
    assert len(list(PaletteService(library).index_pending())) == 2
    hit, = search.by_text("红", encoder, query=query, top_k=1)
    assert hit.asset_id == blue
    assert search.by_asset(red, encoder.model_info(), query=query) == (hit,)
    near_blue = AssetQuery(color=ColorFilter("#0010FF"))
    assert search.by_file(library.root.parent / "红.png", encoder, query=near_blue, top_k=1) == (hit,)
