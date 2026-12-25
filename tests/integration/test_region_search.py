"""Search verified upright crops against the unchanged whole-image index."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import Mock
from uuid import UUID

import pytest
from PIL import Image

from iris.domain.assets import AssetUnavailableError, InvalidImageError
from iris.domain.library import Library, LibraryError
from iris.services import (
    AssetQuery, AssetService, ColorFilter, ColorRange, Embedding, EmbeddingService, FolderService,
    ImageRegion, ImageService, ImportService, LibraryService, MetadataPatch, MetadataService,
    ModelInfo, PaletteService, RegionQuery, SearchHit, SearchService, TrashService, ai, search,
)
from iris.services.ai import AISettings, AISession

MODEL = ModelInfo(
    provider="test", checkpoint="patch", revision="r1", weights_sha256="d" * 64,
    preprocessing_signature="rgba", dimension=3, supports_text=False,
)
SLEEVE = ImageRegion(8, 2, 12, 5)


class Encoder:
    def __init__(self, model: ModelInfo = MODEL) -> None:
        self.model = model
        self.inputs: list[tuple[tuple[int, int], bytes]] = []

    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def model_info(self) -> ModelInfo:
        return self.model

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        image, = images
        assert image.mode == "RGBA"
        self.inputs.append((image.size, image.tobytes()))
        return (Embedding.from_values(self.model, "image", image.getpixel((0, 0))[:3]),)


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Library, UUID]:
    library = LibraryService().create(tmp_path / "练习.irislib")
    path = tmp_path / "衣袖.png"
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGBA", (12, 7), "blue") as upright:
        upright.paste("red", (8, 2, 12, 5))
        upright.putpixel((11, 4), (100, 30, 15, 128))
        upright.putpixel((1, 1), (255, 0, 0, 0))
        with upright.crop((8, 2, 12, 5)) as control:
            control.save(tmp_path / "独立裁片.png")
        with upright.transpose(Image.Transpose.ROTATE_90) as stored:
            stored.save(path, exif=exif)
    return library, ImportService(library).import_file(path).operation.asset.id


def add_indexed(library: Library, color: str, *, accent: bool = False) -> UUID:
    path = library.root.parent / f"{color}.png"
    with Image.new("RGB", (10, 6), color) as image:
        if accent:
            image.paste("blue", (8, 0, 10, 6))
        image.save(path)
    asset_id = ImportService(library).import_file(path).operation.asset.id
    index = EmbeddingService(library)
    index.run(index.enqueue(asset_id, MODEL), Encoder())
    return asset_id


@pytest.mark.parametrize("indexed", [True, False])
def test_region_matches_separate_crop_even_if_original_already_indexed(
    sample: tuple[Library, UUID], tmp_path: Path, indexed: bool,
) -> None:
    library, key = sample
    red = add_indexed(library, "red")
    blue = add_indexed(library, "blue")
    index = EmbeddingService(library)
    if indexed:
        index.run(index.enqueue(key, MODEL), Encoder())
    palette = PaletteService(library).ensure(key)
    original = library.root / AssetService(library).get_asset(key).image.relative_path
    database = library.root / "library.db"
    before = database.read_bytes()
    service = SearchService(library)
    encoder = Encoder()
    hits = service.by_region(key, SLEEVE, encoder)
    control = service.by_file(tmp_path / "独立裁片.png", encoder)
    assert hits == tuple(hit for hit in control if hit.asset_id != key)
    assert [(hit.asset_id, hit.score) for hit in hits] == [(red, 1), (blue, 0)]
    crop, reference = encoder.inputs
    assert crop == reference and crop[0] == (4, 3)
    assert service.by_asset(key, encoder, top_k=1)[0].asset_id == blue
    assert service.by_region(key, SLEEVE, Encoder(replace(MODEL, revision="r2"))) == ()
    assert (index.get(key, MODEL) is not None) is indexed
    assert PaletteService(library).get(key) == palette
    assert database.read_bytes() == before
    assert original.read_bytes() == (tmp_path / "衣袖.png").read_bytes()
    assert AssetService(library).list_assets().total == 3


def test_filters_apply_to_whole_images_before_top_k(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    red = add_indexed(library, "red")
    orange = add_indexed(library, "#CC9900", accent=True)
    folders = FolderService(library)
    scope = folders.create("配色")
    folders.add_assets(scope.id, [orange])
    metadata = MetadataService(library)
    metadata.update([orange], MetadataPatch(add_tags=("逆光",), rating=4))
    PaletteService(library).ensure(orange)
    query = AssetQuery(tag="逆光", rating=4, color_ranges=(
        ColorRange(ColorFilter("#CC9900", 0), .8, .8),
        ColorRange(ColorFilter("#0000FF", 0), .2, .2),
    ))
    service, encoder = SearchService(library), Encoder()
    assert service.by_region(key, SLEEVE, encoder, top_k=1)[0].asset_id == red
    hit, = service.by_region(key, SLEEVE, encoder, query=query, folder_id=scope.id, top_k=1)
    assert hit.asset_id == orange and hit.score == pytest.approx(.8)
    assert not service.by_region(key, SLEEVE, encoder, query=AssetQuery(color=ColorFilter("#FFFF00")))
    assert not service.by_region(key, SLEEVE, encoder, query=query, folder_id=folders.create("空").id)
    metadata.update([orange], MetadataPatch(rating=3))
    assert not service.by_region(key, SLEEVE, encoder, query=query)
    TrashService(library).move_to_trash([red])
    assert service.by_region(key, SLEEVE, encoder) == (hit,)


def test_invalid_pixels_and_tampered_original_never_reach_encoder(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service, encoder = SearchService(library), Encoder()
    with pytest.raises(ValueError, match="返回数量"):
        service.by_region(key, SLEEVE, encoder, top_k=True)
    with pytest.raises(ValueError, match="选区"):
        service.by_region(key, ImageRegion(0, 0, 7, 12), encoder)
    with pytest.raises(InvalidImageError, match="没有可见像素"):
        service.by_region(key, ImageRegion(1, 1, 2, 2), encoder)
    original = library.root / AssetService(library).get_asset(key).image.relative_path
    original.write_bytes(b"!" + original.read_bytes()[1:])
    with pytest.raises(InvalidImageError, match="原图"):
        service.by_region(key, SLEEVE, encoder)
    assert not encoder.inputs


def test_source_rechecked_after_encoding(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    copy = ImportService(library).duplicate_asset(key).operation.asset.id
    index = EmbeddingService(library)
    for source in (key, copy):
        index.run(index.enqueue(source, MODEL), Encoder())
    service = SearchService(library)
    # A separately imported copy shares the digest, but remains a valid candidate.
    assert service.by_region(key, ImageRegion(0, 0, 1, 1), Encoder()) == (SearchHit(copy, 1),)

    class MoveDuringSearch(Encoder):
        def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
            TrashService(library).move_to_trash([key])
            return super().encode_images(images)

    with pytest.raises(AssetUnavailableError):
        service.by_region(key, SLEEVE, MoveDuringSearch())
    encoder = Encoder()
    with pytest.raises(AssetUnavailableError):
        service.by_region(key, SLEEVE, encoder)
    assert not encoder.inputs


@pytest.mark.parametrize("stage", ["read", "encode", "candidates", "rank"])
def test_cancel_stops_at_stage_boundary(
    sample: tuple[Library, UUID], monkeypatch: pytest.MonkeyPatch, stage: str,
) -> None:
    library, key = sample
    add_indexed(library, "red")
    stop = Event()
    encoder, service = Encoder(), SearchService(library)
    stages = {
        "read": (ImageService, "region"), "encode": (encoder, "encode_images"),
        "candidates": (service._repository, "candidates"), "rank": (search, "rank"),
    }
    calls: list[str] = []
    for name, (obj, attr) in stages.items():
        def wrapped(
            *args: object, fn: Callable[..., object] = getattr(obj, attr), action: str = name,
            **kwargs: object,
        ) -> object:
            calls.append(action)
            result = fn(*args, **kwargs)
            if action == stage:
                stop.set()
            return result
        monkeypatch.setattr(obj, attr, wrapped)
    assert service.by_region(key, SLEEVE, encoder, cancel=stop) == ()
    assert calls == list(stages)[:list(stages).index(stage) + 1]


def test_session_missing_model_cancel_and_indexed_source(
    sample: tuple[Library, UUID], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    library, key = sample
    red = add_indexed(library, "red")
    add_indexed(library, "blue")
    index = EmbeddingService(library)
    index.run(index.enqueue(key, MODEL), Encoder())
    session = AISession(tmp_path / "missing")
    stop = Event()

    def run() -> tuple[SearchHit, ...]:
        return session.search(
            library, AISettings(device="cpu"), RegionQuery(key, SLEEVE), top_k=1,
            query=AssetQuery(), folder_id=None, cancel=stop,
        )

    stop.set()
    assert run() == ()
    stop.clear()
    with pytest.raises(LibraryError, match="models"):
        run()
    assert not (tmp_path / "missing").exists()
    encoder = Encoder()
    monkeypatch.setattr(ai, "LocalClipEncoder", Mock(return_value=encoder))
    monkeypatch.setattr(ai, "local_model_info", Mock(return_value=MODEL))
    try:
        hit, = run()
        assert hit.asset_id == red and encoder.inputs[0][0] == (4, 3)
    finally:
        session.close()
