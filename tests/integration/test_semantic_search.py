"""Incremental indexing, read-only queries and metadata filtering in real temporary libraries."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest
from PIL import Image

from iris.domain.assets import InvalidImageError
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetQuery, AssetService, Embedding, EmbeddingProgress, EmbeddingService, FolderService,
    ImportService, LibraryService, MetadataPatch, MetadataService, ModelInfo, SearchService,
    TrashService,
)

MODEL = ModelInfo(
    provider="test", checkpoint="colors", revision="r1", weights_sha256="c" * 64,
    preprocessing_signature="rgba", dimension=2,
)
OTHER = replace(MODEL, preprocessing_signature="other")


class Encoder:
    def __init__(self, model: ModelInfo = MODEL) -> None:
        self.model = model
        self.images: list[tuple[int, int]] = []

    def load(self) -> None:
        pass

    def unload(self) -> None:
        pass

    def model_info(self) -> ModelInfo:
        return self.model

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        image, = images
        assert image.mode == "RGBA"
        self.images.append(image.size)
        r, g, _, _ = image.getpixel((0, 0))
        return (Embedding.from_values(self.model, "image", (r - 100, g)),)

    def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        text, = texts
        assert text in ("红色", "red")
        return (Embedding.from_values(self.model, "text", (1, 0)),)


def add_image(library: Library, name: str, red: int, green: int = 0) -> UUID:
    source = library.root.parent / name
    Image.new("RGB", (30, 20), (red, green, 0)).save(source)
    result = ImportService(library).import_file(source)
    assert result.status == "imported" and result.operation
    return result.operation.asset.id


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Library, list[UUID]]:
    library = LibraryService().create(tmp_path / "绘画.irislib")
    keys = [
        add_image(library, f"参考{i}.png", r, g)
        for i, (r, g) in enumerate(((200, 0), (130, 40), (100, 50), (50, 0)))
    ]
    return library, keys


def test_incremental_resume_new_import_and_space_isolation(sample: tuple[Library, list[UUID]]) -> None:
    library, keys = sample
    service = EmbeddingService(library)
    encoder = Encoder()
    queued = service.enqueue(keys[-1], MODEL)
    first, = service.index_pending(encoder, limit=1)
    assert first.id == queued.id and first.state == "completed"
    assert service.progress(MODEL) == EmbeddingProgress(unindexed=3, completed=1)
    reopened = LibraryService().open(library.root)
    service = EmbeddingService(reopened)
    assert {j.asset_id for j in service.index_pending(encoder)} == set(keys[:-1])
    MetadataService(library).update(keys, MetadataPatch(rating=4))
    assert not list(service.index_pending(encoder))
    assert len(encoder.images) == 4 and service.job(keys[-1], MODEL) == first
    new = add_image(library, "新图.png", 160, 10)
    added, = service.index_pending(encoder)
    assert added.asset_id == new and len(encoder.images) == 5
    other = Encoder(OTHER)
    search = SearchService(library)
    assert search.by_text("red", other) == ()
    assert service.list_models() == (MODEL,)
    service.enqueue(keys[-1], OTHER)
    assert len(list(service.index_pending(other, limit=1))) == 1
    assert [h.asset_id for h in search.by_text("red", other)] == [keys[-1]]
    assert search.by_text("red", encoder)[0].asset_id == keys[0]
    assert service.progress(OTHER) == EmbeddingProgress(unindexed=4, completed=1)


def test_snapshot_skips_hidden_and_deferred_work(sample: tuple[Library, list[UUID]], tmp_path: Path) -> None:
    library, keys = sample
    pending = tmp_path / "未发布.png"
    Image.new("RGB", (10, 20), "blue").save(pending)
    AssetService(library).prepare_import(pending)
    service = EmbeddingService(library)
    encoder = Encoder()
    cancelled = service.cancel(service.enqueue(keys[1], MODEL))
    trash = TrashService(library)
    trash.move_to_trash([keys[2]])
    service.enqueue(keys[0], MODEL)
    jobs = service.index_pending(encoder)
    assert next(jobs).asset_id == keys[0]
    trash.move_to_trash([keys[3]])
    trash.restore([keys[2]])
    later = add_image(library, "稍后.png", 101)
    assert list(jobs) == []
    assert service.job(keys[1], MODEL) == cancelled
    assert {j.asset_id for j in service.index_pending(encoder)} == {keys[2], later}
    assert len(encoder.images) == 3
    assert service.progress(MODEL) == EmbeddingProgress(completed=3, cancelled=1)


def test_bad_original_isolated_and_retry_explicit(sample: tuple[Library, list[UUID]]) -> None:
    library, keys = sample
    service = EmbeddingService(library)
    encoder = Encoder()
    original = library.root / AssetService(library).get_asset(keys[0]).image.relative_path
    missing = original.rename(original.with_suffix(".missing"))
    service.enqueue(keys[0], MODEL)
    first, *others = service.index_pending(encoder)
    assert first.state == "failed" and first.error == "image_unavailable"
    assert [j.state for j in others] == ["completed"] * 3
    missing.rename(original)
    assert not list(service.index_pending(encoder))
    assert SearchService(library).by_text("red", encoder)[0].asset_id == keys[1]
    service.retry(first)
    done, = service.index_pending(encoder)
    assert done.asset_id == keys[0] and done.attempt == 2 and done.state == "completed"


def test_model_failure_stops_without_consuming_other_attempts(
    sample: tuple[Library, list[UUID]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    library, _ = sample
    service = EmbeddingService(library)
    encoder = Encoder()
    monkeypatch.setattr(encoder, "encode_images", lambda images: ())
    with pytest.raises(LibraryError):
        list(service.index_pending(encoder))
    assert service.progress(MODEL) == EmbeddingProgress(unindexed=3, failed=1)
    for limit in (False, -1, 0, 1.5, 2**63):
        with pytest.raises(ValueError):
            list(service.index_pending(encoder, limit=limit))


def test_filter_before_top_k_and_live_metadata(sample: tuple[Library, list[UUID]]) -> None:
    library, keys = sample
    encoder = Encoder()
    index = EmbeddingService(library)
    search = SearchService(library)
    assert len(list(index.index_pending(encoder))) == 4
    hits = search.by_text("  红色  ", encoder, top_k=100)
    assert [hit.asset_id for hit in hits] == keys
    assert [hit.score for hit in hits] == pytest.approx([1.0, 0.6, 0, -1.0])
    folders = FolderService(library)
    parent = folders.create("参考")
    child = folders.create("子目录", parent_id=parent.id)
    folders.add_assets(parent.id, keys[1:])
    folders.add_assets(child.id, [keys[0]])
    metadata = MetadataService(library)
    metadata.update(keys, MetadataPatch(note="100%_绘画", add_tags=("Warm", "光影")))
    metadata.update([keys[0], *keys[2:]], MetadataPatch(rating=4))
    query = AssetQuery(
        text="%_绘画", field="note", tag="WARM", rating=4, format="PNG", orientation="landscape",
    )
    assert search.by_text("red", encoder, query=query, folder_id=parent.id, top_k=1) == hits[2:3]
    assert search.by_asset(keys[0], MODEL, query=query, folder_id=parent.id) == hits[2:]
    assert search.by_text("red", encoder, query=AssetQuery(text="' OR 1=1 --")) == ()
    assert search.by_text("red", encoder, query=AssetQuery(orientation="portrait")) == ()
    metadata.update([keys[2]], MetadataPatch(remove_tags=("Warm",)))
    assert search.by_text("red", encoder, query=query, folder_id=parent.id) == hits[3:]
    assert len(encoder.images) == 4


def test_reference_visibility_self_exclusion_and_read_only_queries(
    sample: tuple[Library, list[UUID]], tmp_path: Path,
) -> None:
    library, keys = sample
    index = EmbeddingService(library)
    encoder = Encoder()
    search = SearchService(library)
    index.enqueue(keys[0], MODEL)
    assert len(list(index.index_pending(encoder, limit=3))) == 3
    all_hits = search.by_text("red", encoder)
    assert search.by_asset(keys[0], MODEL) == all_hits[1:]
    assert search.by_asset(keys[0], encoder, exclude_self=False) == all_hits
    assert len(encoder.images) == 3
    unindexed, = [key for key in keys if index.job(key, MODEL) is None]
    with pytest.raises(LibraryError, match="尚未索引"):
        search.by_asset(unindexed, MODEL)
    source = tmp_path / "参考0.png"
    data = source.read_bytes()
    before = (library.root / "library.db").read_bytes()
    assert len(search.by_asset(unindexed, encoder)) == 3
    assert search.by_file(source, encoder) == all_hits
    assert search.by_file(source, encoder, exclude_self=True, top_k=1) == all_hits[1:2]
    assert source.read_bytes() == data
    assert (library.root / "library.db").read_bytes() == before
    trash = TrashService(library)
    trash.move_to_trash([keys[0]])
    assert search.by_file(source, encoder) == all_hits[1:]
    with pytest.raises(LibraryError):
        search.by_asset(keys[0], encoder)
    trash.restore([keys[0]])
    assert search.by_asset(keys[0], MODEL, exclude_self=False) == all_hits
    trash.move_to_trash([keys[0]])
    trash.delete_permanently([keys[0]], confirmed=True)
    assert search.by_text("红色", encoder) == all_hits[1:]


def test_external_exif_and_unsafe_input(sample: tuple[Library, list[UUID]], tmp_path: Path) -> None:
    library, keys = sample
    encoder = Encoder()
    search = SearchService(library)
    source = tmp_path / "旋转.png"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGBA", (13, 7), "red").save(source, exif=exif)
    assert search.by_file(source, encoder) == ()
    assert encoder.images == [(7, 13)]
    assert EmbeddingService(library).list_models() == ()
    assert AssetService(library).list_assets().total == 4
    original = library.root / AssetService(library).get_asset(keys[0]).image.relative_path
    source.write_bytes(source.read_bytes()[:-5])
    for bad in (source, tmp_path, tmp_path / "不存在.jpg", original):
        with pytest.raises(InvalidImageError):
            search.by_file(bad, encoder)
    assert encoder.images == [(7, 13)]


def test_invalid_queries_and_inconsistent_models(
    sample: tuple[Library, list[UUID]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    library, _ = sample
    search = SearchService(library)
    encoder = Encoder()
    for text in ("", "   ", "\0"):
        with pytest.raises(ValueError):
            search.by_text(text, encoder)
    with pytest.raises(LibraryError, match="不支持文本"):
        search.by_text("red", Encoder(replace(MODEL, supports_text=False)))
    for invalid in [(), (Embedding.from_values(OTHER, "text", [1, 0]),),
                    (Embedding.from_values(MODEL, "image", [1, 0]),)]:
        monkeypatch.setattr(encoder, "encode_texts", lambda texts: invalid)
        with pytest.raises(LibraryError):
            search.by_text("red", encoder)


def test_corruption_only_affects_selected_candidates(sample: tuple[Library, list[UUID]]) -> None:
    library, keys = sample
    encoder = Encoder()
    assert len(list(EmbeddingService(library).index_pending(encoder))) == 4
    search = SearchService(library)
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("UPDATE embeddings SET vector = ? WHERE asset_id = ?", (bytes(8), str(keys[0])))
    with pytest.raises(LibraryError, match="归一化"):
        search.by_text("red", encoder)
    assert search.by_text("red", encoder, query=AssetQuery(text="参考1"))[0].asset_id == keys[1]
    assert AssetService(library).list_assets().total == 4


def test_reference_trashed_during_inference_cannot_publish_results(
    sample: tuple[Library, list[UUID]],
) -> None:
    library, keys = sample
    index = EmbeddingService(library)
    index.run(index.enqueue(keys[0], MODEL), Encoder())

    class TrashDuringQuery(Encoder):
        def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
            TrashService(library).move_to_trash([keys[1]])
            return super().encode_images(images)

    with pytest.raises(LibraryError, match="参考素材不可用"):
        SearchService(library).by_asset(keys[1], TrashDuringQuery())
    assert index.progress(MODEL) == EmbeddingProgress(unindexed=2, completed=1)


def test_stop_between_items_then_resume_without_overwriting_a_retry(
    sample: tuple[Library, list[UUID]],
) -> None:
    library, keys = sample
    index = EmbeddingService(library)
    index.enqueue(keys[0], MODEL)

    class RetryDuringEncoding(Encoder):
        def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
            if not self.images:
                active = index.job(keys[0], MODEL)
                assert active.state == "running"
                index.retry(index.cancel(active))
            return super().encode_images(images)

    jobs = index.index_pending(RetryDuringEncoding())
    assert next(jobs).asset_id in keys[1:]
    jobs.close()
    assert index.get(keys[0], MODEL) is None
    assert index.progress(MODEL) == EmbeddingProgress(unindexed=2, completed=1, queued=1)
    retried, = index.index_pending(Encoder(), limit=1)
    assert retried.asset_id == keys[0] and retried.attempt == 2


def test_invalid_top_k_rejected_before_image_access(sample: tuple[Library, list[UUID]]) -> None:
    library, keys = sample
    search = SearchService(library)
    encoder = Encoder()
    with pytest.raises(ValueError):
        search.by_asset(keys[0], encoder, top_k=True)
    with pytest.raises(ValueError):
        search.by_file("missing.png", encoder, top_k=0)
    with pytest.raises(ValueError):
        search.by_text("invalid", encoder, top_k=-1)
    assert not encoder.images
