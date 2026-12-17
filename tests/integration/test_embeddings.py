"""Test the feature store, not retrieval quality. No model dependencies are needed."""

import sqlite3
import struct
import subprocess
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.ai import loaded_encoder
from iris.domain.embeddings import MAX_ATTEMPTS
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.infrastructure.storage.library import LibraryBusyError
from iris.services import (
    AssetService, Embedding, EmbeddingProgress, EmbeddingService, ImportService,
    LibraryService, MetadataPatch, MetadataService, ModelInfo, TrashService,
)

MODEL = ModelInfo(
    provider="test", checkpoint="image", revision="r1", weights_sha256="a" * 64,
    preprocessing_signature="rgb", dimension=2, supports_text=False,
)
OTHER = replace(MODEL, preprocessing_signature="crop")


class FakeEncoder:
    def __init__(self, model: ModelInfo = MODEL) -> None:
        self.info = model
        self.loaded = False

    def load(self) -> None:
        self.loaded = True

    def model_info(self) -> ModelInfo:
        assert self.loaded
        return self.info

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        assert self.loaded and len(images) == 1
        assert images[0].mode == "RGBA" and images[0].size == (48, 28)
        values = [3, 4] if self.info == MODEL else [-3, 4]
        return (Embedding.from_values(self.info, "image", values),)

    def unload(self) -> None:
        self.loaded = False


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Library, UUID]:
    library = LibraryService().create(tmp_path / "绘画.irislib")
    path = tmp_path / "暖色.png"
    Image.new("RGB", (48, 28), "orange").save(path)
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation
    return library, result.operation.asset.id


def test_versions_round_trip_through_move_and_reopen(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = EmbeddingService(library)
    assert service.list_models() == ()
    assert service.progress(MODEL) == EmbeddingProgress(unindexed=1)
    assert service.get(key, MODEL) is None and service.job(key, MODEL) is None
    for model in (MODEL, OTHER):
        assert service.progress(model) == EmbeddingProgress(unindexed=1)
        job = service.enqueue(key, model)
        assert service.enqueue(key, model) == job and job.attempt == 0
        with loaded_encoder(FakeEncoder(model)) as encoder:
            done = service.run(job, encoder)
            assert done.state == "completed" and done.attempt == 1 and done.error is None
            with pytest.raises(LibraryError):
                service.run(job, encoder)
        assert not encoder.loaded and done == service.enqueue(key, model)
        assert service.progress(model) == EmbeddingProgress(completed=1)
        with pytest.raises(LibraryError):
            service.retry(done)
    moved = library.root.rename(library.root.with_name("已移动"))
    service = EmbeddingService(LibraryService().open(moved))
    assert set(service.list_models()) == {MODEL, OTHER}
    for model, value in ((MODEL, 0.6), (OTHER, -0.6)):
        assert service.get(key, model).data == struct.pack("<ff", value, 0.8)
    with transaction(moved / "library.db", write=False) as db:
        assert db.execute("SELECT count(*) FROM embeddings").fetchone() == (2,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_queue_is_concurrent_idempotent_and_visible_only(
    sample: tuple[Library, UUID], tmp_path: Path
) -> None:
    library, key = sample
    service = EmbeddingService(library)
    path = tmp_path / "未完成.png"
    Image.new("RGB", (3, 4), "red").save(path)
    pending = AssetService(library).prepare_import(path).operation.asset.id
    for unavailable in [pending, uuid4()]:
        with pytest.raises(LibraryError):
            service.enqueue(unavailable, OTHER)
    assert service.list_models() == ()
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = list(pool.map(lambda _: service.enqueue(key, MODEL), range(8)))
    assert len(set(jobs)) == 1
    assert service.progress(MODEL) == EmbeddingProgress(queued=1)
    assert service.job(key, MODEL) == jobs[0]
    with loaded_encoder(FakeEncoder(OTHER)) as encoder, pytest.raises(LibraryError):
        service.run(jobs[0], encoder)
    assert service.job(key, MODEL) == jobs[0]
    cancelled = service.cancel(jobs[0])
    assert cancelled.state == "cancelled"
    new = service.retry(cancelled)
    assert new.id != jobs[0].id and new.attempt == 0
    with pytest.raises(LibraryError):
        service.cancel(jobs[0])


@pytest.mark.parametrize("fault", ["text", "space", "missing", "extra", "swap", "error"])
def test_invalid_result_never_publishes_and_can_retry(
    sample: tuple[Library, UUID], fault: str
) -> None:
    library, key = sample
    service = EmbeddingService(library)
    model = replace(MODEL, supports_text=True)

    class FaultyEncoder(FakeEncoder):
        healthy = False

        def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
            return (Embedding.from_values(model, "text", [1, 0]),)

        def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
            if self.healthy:
                return super().encode_images(images)
            if fault == "error":
                raise RuntimeError("secret source path")
            if fault == "missing":
                return ()
            if fault == "space":
                return (Embedding.from_values(OTHER, "image", [1, 0]),)
            if fault == "text":
                return self.encode_texts(["a"])
            result = super().encode_images(images)
            if fault == "extra":
                return result * 2
            self.info = OTHER
            return result

    job = service.enqueue(key, model)
    with loaded_encoder(FaultyEncoder(model)) as encoder, pytest.raises(LibraryError):
        service.run(job, encoder)
    failed = service.job(key, model)
    assert failed.state == "failed" and failed.attempt == 1
    assert failed.error == ("encoding_failed" if fault == "error" else "invalid_output")
    assert service.get(key, model) is None
    assert service.progress(model) == EmbeddingProgress(failed=1)
    again = service.retry(failed)
    assert again.attempt == 1 and again.error is None and again.id != failed.id
    with loaded_encoder(FaultyEncoder(model)) as encoder:
        # Use the correct output for this attempt.
        encoder.healthy = True
        completed = service.run(again, encoder)
    assert completed.attempt == 2 and completed.state == "completed"


def test_bounded_retries_on_missing_original(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = EmbeddingService(library)
    asset = AssetService(library).get_asset(key)
    path = library.root / asset.image.relative_path
    path.rename(path.with_suffix(".missing"))
    job = service.enqueue(key, MODEL)
    with loaded_encoder(FakeEncoder()) as encoder:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            with pytest.raises(LibraryError):
                service.run(job, encoder)
            failed = service.job(key, MODEL)
            assert failed.error == "image_unavailable" and failed.attempt == attempt
            if attempt < MAX_ATTEMPTS:
                job = service.retry(failed)
    with pytest.raises(LibraryError, match="上限"):
        service.retry(failed)
    assert service.enqueue(key, MODEL) == failed
    assert AssetService(library).get_asset(key) == asset


def test_trash_isolation_and_purge_cascade(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = EmbeddingService(library)
    trash = TrashService(library)
    with loaded_encoder(FakeEncoder()) as encoder:
        service.run(service.enqueue(key, MODEL), encoder)
    vector = service.get(key, MODEL)
    service.enqueue(key, OTHER)
    trash.move_to_trash([key])
    assert service.progress(MODEL) == EmbeddingProgress()
    assert service.job(key, OTHER) is None and service.get(key, MODEL) is None
    with pytest.raises(LibraryError):
        service.enqueue(key, MODEL)
    trash.restore([key])
    assert service.get(key, MODEL) == vector
    assert service.job(key, OTHER).state == "cancelled"
    trash.move_to_trash([key])
    trash.delete_permanently([key], confirmed=True)
    with transaction(library.root / "library.db", write=False) as db:
        assert not db.execute("SELECT 1 FROM jobs").fetchall()
        assert not db.execute("SELECT 1 FROM embeddings").fetchall()
        assert db.execute("SELECT count(*) FROM models").fetchone() == (2,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_progress_counts_only_published_assets_of_the_requested_model(
    sample: tuple[Library, UUID], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    library, key = sample
    service = EmbeddingService(library)
    keys = [key]
    for i in range(4):
        source = tmp_path / f"样本{i}.png"
        Image.new("RGB", (48, 28), (64, i, 72)).save(source)
        keys.append(ImportService(library).import_file(source).operation.asset.id)
    jobs = [service.enqueue(asset_id, MODEL) for asset_id in keys[:4]]
    with loaded_encoder(FakeEncoder()) as encoder:
        service.run(jobs[0], encoder)
        monkeypatch.setattr(encoder, "encode_images", lambda images: ())
        with pytest.raises(LibraryError):
            service.run(jobs[1], encoder)
    service.cancel(jobs[2])
    assert service.progress(MODEL) == EmbeddingProgress(
        completed=1, failed=1, cancelled=1, queued=1, unindexed=1,
    )
    assert service.progress(OTHER) == EmbeddingProgress(unindexed=5)
    TrashService(library).move_to_trash([key, keys[-1]])
    assert service.progress(MODEL) == EmbeddingProgress(failed=1, cancelled=1, queued=1)


def test_live_task_is_not_recovered_and_stale_result_is_rejected(
    sample: tuple[Library, UUID],
) -> None:
    library, key = sample
    service = EmbeddingService(library)
    started, release = Event(), Event()

    class SlowEncoder(FakeEncoder):
        def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
            started.set()
            assert release.wait(10)
            return super().encode_images(images)

    with loaded_encoder(SlowEncoder()) as encoder, ThreadPoolExecutor(max_workers=1) as pool:
        job = service.enqueue(key, MODEL)
        future = pool.submit(service.run, job, encoder)
        try:
            assert started.wait(10)
            reopened = LibraryService().open(library.root)
            assert EmbeddingService(reopened).progress(MODEL) == EmbeddingProgress(running=1)
            with pytest.raises(LibraryBusyError):
                service.run(job, encoder)
            MetadataService(library).update([key], MetadataPatch(author="处理中"))
            trash = TrashService(library)
            trash.move_to_trash([key])
            trash.restore([key])
            retry = service.retry(service.job(key, MODEL))
        finally:
            release.set()
        with pytest.raises(LibraryError, match="任务已变化"):
            future.result(timeout=10)
        assert service.get(key, MODEL) is None and service.job(key, MODEL) == retry
        assert service.run(retry, encoder).state == "completed"


def test_abrupt_exit_only_fails_running_job_on_reopen(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = EmbeddingService(library)
    queued = service.enqueue(key, OTHER)
    service.enqueue(key, MODEL)
    script = """
import os, sys
from uuid import UUID
from iris.services import EmbeddingService, LibraryService
service = EmbeddingService(LibraryService().open(sys.argv[1]))
model = next(m for m in service.list_models() if m.id == sys.argv[3])
class Crash:
    def model_info(self):
        return model
    def encode_images(self, images):
        os._exit(73)
service.run(service.job(UUID(sys.argv[2]), model), Crash())
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(library.root), str(key), MODEL.id], timeout=15,
    )
    assert result.returncode == 73
    assert service.job(key, MODEL).state == "running"
    LibraryService().open(library.root)
    failed = service.job(key, MODEL)
    assert failed.error == "interrupted" and failed.attempt == 1
    LibraryService().open(library.root)
    assert service.job(key, MODEL) == failed and service.job(key, OTHER) == queued
    with loaded_encoder(FakeEncoder()) as encoder:
        assert service.run(service.retry(failed), encoder).state == "completed"


def test_vector_insert_failure_rolls_back_completion(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = EmbeddingService(library)
    job = service.enqueue(key, MODEL)
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("""
            CREATE TRIGGER stop_insert BEFORE INSERT ON embeddings
            BEGIN SELECT RAISE(ABORT, 'simulated write error'); END
        """)
    with loaded_encoder(FakeEncoder()) as encoder, pytest.raises(LibraryError):
        service.run(job, encoder)
    failed = service.job(key, MODEL)
    assert failed.state == "failed" and failed.error == "storage_failed"
    assert service.get(key, MODEL) is None
    with transaction(library.root / "library.db", write=True) as db:
        assert db.execute("SELECT count(*) FROM embeddings").fetchone() == (0,)
        db.execute("DROP TRIGGER stop_insert")
    with loaded_encoder(FakeEncoder()) as encoder:
        assert service.run(service.retry(failed), encoder).state == "completed"


def test_storage_checks_shape_space_and_corrupt_vectors(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = EmbeddingService(library)
    with loaded_encoder(FakeEncoder()) as encoder:
        service.run(service.enqueue(key, MODEL), encoder)
    with transaction(library.root / "library.db", write=True) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE embeddings SET vector = ?", (b"short",))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE embeddings SET dimension = 3, vector = ?", (bytes(12),))
        db.execute("UPDATE embeddings SET vector = ?", (bytes(8),))
    with pytest.raises(LibraryError, match="归一化"):
        service.get(key, MODEL)
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("UPDATE models SET revision = 'other'")
    with pytest.raises(LibraryError, match="特征空间"):
        service.get(key, MODEL)
    with pytest.raises(LibraryError):
        service.enqueue(key, MODEL)
    assert AssetService(library).get_asset(key).id == key
