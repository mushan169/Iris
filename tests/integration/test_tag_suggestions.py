"""Local tag ranking and explicit, additive confirmation in a temporary library."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from threading import Event
from uuid import UUID

import pytest
from PIL import Image

from iris.ai.checkpoints import CHINESE_CLIP, CLIP, Checkpoint
from iris.ai.tag_prompts import TAG_NAMES, TAG_PROMPTS
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetService, Embedding, EmbeddingService, ImportService, LibraryService,
    MetadataPatch, MetadataService, ModelInfo, TrashService,
)
from iris.services import ai
from iris.services.ai import AISettings, AISession, DeviceUnavailableError
from iris.services.suggestions import TagSuggestion, TagSuggestionService

MODEL = ModelInfo(
    provider="test", checkpoint=CHINESE_CLIP.repo, revision="one", weights_sha256="a" * 64,
    preprocessing_signature="rgba", dimension=2,
)


class Encoder:
    def __init__(self) -> None:
        self.model = MODEL
        self.images = 0
        self.batches: list[tuple[str, ...]] = []
        self.on_text: Callable[[], None] | None = None
        self.unloaded = False

    def load(self) -> None:
        self.unloaded = False

    def unload(self) -> None:
        self.unloaded = True

    def model_info(self) -> ModelInfo:
        return self.model

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        self.images += len(images)
        return tuple(Embedding.from_values(self.model, "image", i.getpixel((0, 0))[:2]) for i in images)

    def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        self.batches.append(tuple(texts))
        if self.on_text:
            self.on_text()
            self.on_text = None
        vectors = []
        for text in texts:
            if "帆船" in text or "sailboat" in text:
                values = [1, 0]
            elif "灯塔" in text or "lighthouse" in text:
                values = [3, 4]
            else:
                values = [0, 1]
            vectors.append(Embedding.from_values(self.model, "text", values))
        return tuple(vectors)


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Library, UUID]:
    library = LibraryService().create(tmp_path / "插画.irislib")
    path = tmp_path / "绘画.png"
    with Image.new("RGB", (12, 8), "red") as image:
        image.save(path)
    result = ImportService(library).import_file(path)
    assert result.operation and result.status == "imported"
    return library, result.operation.asset.id


def test_vocabulary_scores_and_existing_tags_are_read_only(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service, encoder = TagSuggestionService(), Encoder()
    metadata = MetadataService(library)
    metadata.update([key], MetadataPatch(add_tags=("手工标注",), author="作者", rating=5))
    db = library.root / "library.db"
    before = db.read_bytes()
    suggestions = service.suggest(library, key, encoder)
    assert db.read_bytes() == before
    assert not EmbeddingService(library).list_models()
    assert len(set(TAG_NAMES)) == len(TAG_NAMES) == 48
    assert len(suggestions) == 8
    assert suggestions[0] == TagSuggestion("帆船", 1.0)
    assert suggestions[1].name == "灯塔" and suggestions[1].score == pytest.approx(.6)
    tied = sorted(set(TAG_NAMES) - {"帆船", "灯塔"})
    assert [s.name for s in suggestions[2:]] == tied[:6]
    assert [p for batch in encoder.batches for p in batch] == [zh for _, zh, _ in TAG_PROMPTS]
    assert max(map(len, encoder.batches)) <= 8
    batches = len(encoder.batches)
    metadata.update([key], MetadataPatch(add_tags=("帆船",)))
    assert service.suggest(library, key, encoder)[0] == suggestions[1]
    assert len(encoder.batches) == batches
    metadata.update([key], MetadataPatch(add_tags=TAG_NAMES))
    assert service.suggest(library, key, encoder) == ()


def test_vector_reuse_and_model_language_isolation(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service, encoder = TagSuggestionService(), Encoder()
    job, = EmbeddingService(library).index_pending(encoder)
    assert job.state == "completed" and encoder.images == 1
    service.suggest(library, key, encoder)
    assert encoder.images == 1
    encoder.batches.clear()
    service.suggest(library, key, encoder, language="en")
    assert [p for batch in encoder.batches for p in batch] == [en for _, _, en in TAG_PROMPTS]
    encoder.batches.clear()
    encoder.model = replace(MODEL, revision="two")
    service.suggest(library, key, encoder, language="en")
    assert encoder.images == 2 and encoder.batches
    assert EmbeddingService(library).list_models() == (MODEL,)


def test_confirmation_is_required_and_checks_the_whole_selection(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = MetadataService(library)
    with pytest.raises(LibraryError, match="确认"):
        service.add_suggested_tags(key, ("帆船",))
    for invalid in ((), ("帆船", "词表之外"), ("",)):
        with pytest.raises(LibraryError):
            service.add_suggested_tags(key, invalid, confirmed=True)
    TrashService(library).move_to_trash([key])
    with pytest.raises(LibraryError, match="不可用"):
        service.add_suggested_tags(key, ("帆船",), confirmed=True)
    assert not service.list_tags()


def test_confirmed_tags_preserve_manual_edits_and_source_after_move(
    sample: tuple[Library, UUID], tmp_path: Path,
) -> None:
    library, key = sample
    names = tuple(tag.name for tag in TagSuggestionService().suggest(library, key, Encoder())[:2])
    service = MetadataService(library)
    service.update([key], MetadataPatch(add_tags=(names[0], "手绘"), rating=4, note="保留"))
    assert service.add_suggested_tags(key, (*names, " 灯塔 "), confirmed=True) == 1
    assert service.add_suggested_tags(key, names, confirmed=True) == 0
    moved = LibraryService().open(library.root.rename(tmp_path / "迁移.irislib"))
    saved = MetadataService(moved).read([key])
    assert set(saved.tags) == {"手绘", "帆船", "灯塔"} and (saved.rating, saved.note) == (4, "保留")
    with transaction(moved.root / "library.db", write=False) as db:
        assert dict(db.execute("""
            SELECT t.name, a.source FROM asset_tags a JOIN tags t ON t.id = a.tag_id
            WHERE a.asset_id = ?
        """, (str(key),))) == {"手绘": "manual", "帆船": "manual", "灯塔": "ai_confirmed"}


def test_confirmation_rolls_back_new_tag_and_link_together(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = MetadataService(library)
    service.update([key], MetadataPatch(add_tags=("草图",)))
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("""
            CREATE TRIGGER fail_second BEFORE INSERT ON asset_tags
            WHEN (SELECT name FROM tags WHERE id = NEW.tag_id) = '灯塔'
            BEGIN SELECT RAISE(ABORT, 'injected failure'); END
        """)
    with pytest.raises(LibraryError):
        service.add_suggested_tags(key, ("帆船", "灯塔"), confirmed=True)
    assert service.read([key]).tags == service.list_tags() == ("草图",)


def test_unindexed_original_must_verify(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    asset = AssetService(library).get_asset(key)
    assert asset is not None
    path = library.root / asset.image.relative_path
    data = path.read_bytes()
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    encoder = Encoder()
    with pytest.raises(LibraryError):
        TagSuggestionService().suggest(library, key, encoder)
    assert not encoder.batches and not encoder.images


def test_final_snapshot_excludes_new_labels_and_rejects_trashed_assets(
    sample: tuple[Library, UUID],
) -> None:
    library, key = sample
    service, encoder = TagSuggestionService(), Encoder()
    encoder.on_text = lambda: MetadataService(library).update([key], MetadataPatch(add_tags=("帆船",)))
    assert service.suggest(library, key, encoder)[0].name == "灯塔"
    encoder.on_text = lambda: TrashService(library).move_to_trash([key])
    with pytest.raises(LibraryError):
        service.suggest(library, key, encoder, language="en")
    with pytest.raises(LibraryError):
        service.suggest(library, key, encoder)
    assert encoder.images == 2


@pytest.mark.parametrize("fault", ["image", "count", "modality", "version", "change"])
def test_reject_wrong_output_and_allow_retry(
    sample: tuple[Library, UUID], monkeypatch: pytest.MonkeyPatch, fault: str,
) -> None:
    library, key = sample
    service, encoder = TagSuggestionService(), Encoder()
    original = encoder.encode_texts

    def invalid(texts: Sequence[str]) -> tuple[Embedding, ...]:
        rows = original(texts)
        if fault == "count":
            return rows[:-1]
        if fault == "modality":
            return (replace(rows[0], modality="image"), *rows[1:])
        if fault == "change":
            encoder.model = replace(MODEL, revision="two")
            return rows
        return (replace(rows[0], model=replace(MODEL, revision="two")), *rows[1:])

    with monkeypatch.context() as patch:
        if fault == "image":
            patch.setattr(encoder, "encode_images", lambda _: (Embedding.from_values(MODEL, "text", [1, 0]),))
        else:
            patch.setattr(encoder, "encode_texts", invalid)
        with pytest.raises(LibraryError, match="不匹配"):
            service.suggest(library, key, encoder)
    encoder.model = MODEL
    assert service.suggest(library, key, encoder)[0].name == "帆船"


def test_cancel_does_not_publish_partial_vocabulary(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service, encoder, stop = TagSuggestionService(), Encoder(), Event()
    stop.set()
    assert AISession(library.root / "无模型").suggest_tags(library, AISettings(), key, cancel=stop) == ()
    stop.clear()
    encoder.on_text = stop.set
    assert service.suggest(library, key, encoder, cancel=stop) == ()
    assert len(encoder.batches) == 1
    stop.clear()
    assert service.suggest(library, key, encoder, cancel=stop)
    assert encoder.batches[0] == encoder.batches[1]
    assert sum(map(len, encoder.batches[1:])) == len(TAG_NAMES)


def test_session_releases_oom_and_switches_model(
    sample: tuple[Library, UUID], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    library, key = sample
    session = AISession(tmp_path / "missing")
    with pytest.raises(LibraryError, match="缺失"):
        session.suggest_tags(library, AISettings(), key)
    encoders = []

    def oom() -> None:
        raise RuntimeError("CUDA out of memory private path")

    def create(snapshot: Checkpoint, root: Path, *, device: str) -> Encoder:
        encoder = Encoder()
        encoder.model = replace(MODEL, checkpoint=snapshot.repo)
        if device == "cuda":
            encoder.on_text = oom
        encoders.append(encoder)
        return encoder

    monkeypatch.setattr(ai, "local_model_info", lambda snapshot, root: replace(MODEL, checkpoint=snapshot.repo))
    monkeypatch.setattr(ai, "cuda_available", lambda: True)
    monkeypatch.setattr(ai, "LocalClipEncoder", create)
    with pytest.raises(DeviceUnavailableError, match="CPU") as fault:
        session.suggest_tags(library, AISettings(), key)
    assert "private" not in str(fault.value)
    assert encoders[0].unloaded and session.active_device == ""
    for model, index in (("chinese", 1), ("clip", 2)):
        assert session.suggest_tags(library, AISettings(model=model, device="cpu"), key)
        assert encoders[-1].batches[0][0] == TAG_PROMPTS[0][index]
    assert encoders[-1].model.checkpoint == CLIP.repo and encoders[-2].unloaded
    session.close()
    assert encoders[-1].unloaded
