"""Single-image tasks and explicit, resumable incremental encoding."""

from collections.abc import Iterator
from contextlib import suppress
from threading import Event
from uuid import UUID

from PIL import Image

from iris.ai import ImageEncoder
from iris.domain.assets import AssetUnavailableError
from iris.domain.embeddings import (
    Embedding, EmbeddingJob, EmbeddingProgress, EmbeddingRepository, JobError, ModelInfo,
)
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.embeddings import SQLiteEmbeddingRepository
from iris.infrastructure.storage.library import LibraryBusyError, encoding_access
from iris.services.images import ImageService


class EmbeddingService:
    def __init__(self, library: Library, repository: EmbeddingRepository | None = None) -> None:
        self._library = library
        self._repository = repository if repository is not None else SQLiteEmbeddingRepository(library)
        self._images = ImageService(library)

    def list_models(self) -> tuple[ModelInfo, ...]:
        return self._repository.list_models()

    def enqueue(self, asset_id: UUID, model: ModelInfo) -> EmbeddingJob:
        if not isinstance(asset_id, UUID):
            raise LibraryError("请选择有效的素材。")
        return self._repository.enqueue(asset_id, model)

    def job(self, asset_id: UUID, model: ModelInfo) -> EmbeddingJob | None:
        return self._repository.job(asset_id, model)

    def progress(self, model: ModelInfo) -> EmbeddingProgress:
        return self._repository.progress(model)

    def get(self, asset_id: UUID, model: ModelInfo) -> Embedding | None:
        return self._repository.get(asset_id, model)

    def retry(self, job: EmbeddingJob) -> EmbeddingJob:
        return self._repository.transition(job, "queued")

    def cancel(self, job: EmbeddingJob) -> EmbeddingJob:
        return self._repository.transition(job, "cancelled")

    def index_pending(
        self, encoder: ImageEncoder, *, limit: int | None = None,
        retry: bool = False, cancel: Event | None = None,
    ) -> Iterator[EmbeddingJob]:
        """Process either fresh work or explicit retries, holding no lock between results."""
        if limit is not None and (type(limit) is not int or not 1 <= limit < 2**63):
            raise ValueError("编码数量必须是正整数。")
        model = encoder.model_info()
        work: Iterator[tuple[UUID, EmbeddingJob | None]]
        if retry:
            jobs = self._repository.retryable_jobs(model, limit)
            if not jobs:
                progress = self.progress(model)
                if progress.failed or progress.cancelled:
                    raise LibraryError("剩余任务均已达到三次尝试上限。")
                return
            work = ((previous.asset_id, previous) for previous in jobs)
        else:
            work = ((key, None) for key in self._repository.pending_ids(model, limit))
        for asset_id, previous in work:
            if cancel is not None and cancel.is_set():
                return
            if encoder.model_info() != model:
                raise LibraryError("编码期间模型已切换。")
            try:
                job = self.retry(previous) if previous is not None else self.enqueue(asset_id, model)
            except AssetUnavailableError:
                # A pending asset may have moved to trash since the snapshot.
                continue
            except LibraryError:
                # A stale retry cannot claim a newer task or a now-hidden asset.
                if previous is not None and self.job(asset_id, model) != previous:
                    continue
                raise
            if job.state != "queued":
                continue
            try:
                result = self.run(job, encoder)
            except LibraryError:
                current = self.job(asset_id, model)
                if current is None or current.id != job.id or current.state == "cancelled":
                    continue
                # A bad original is local to this item. Stop on model/storage
                # failures instead of spending one attempt on every other asset.
                if current.error != "image_unavailable":
                    raise
                result = current
            yield result

    def run(self, job: EmbeddingJob, encoder: ImageEncoder) -> EmbeddingJob:
        """Use an already loaded encoder on the calling worker thread."""
        model = encoder.model_info()
        if model.id != job.model_id:
            raise LibraryError("当前编码器与任务的模型版本不一致。")
        with encoding_access(self._library):
            running = self._repository.transition(job, "running")
            error: JobError = "image_unavailable"
            try:
                raster = self._images.preview(job.asset_id)
                with Image.frombytes("RGBA", (raster.width, raster.height), raster.rgba) as image:
                    error = "encoding_failed"
                    results = encoder.encode_images([image])
                error = "invalid_output"
                vector, = results
                if (
                    not isinstance(vector, Embedding) or vector.modality != "image"
                    or vector.model != model or encoder.model_info() != model
                ):
                    raise LibraryError("编码器返回了不匹配的向量。")
            except Exception as exc:
                # Never store raw decoder or model errors, which can contain local paths.
                self._repository.transition(running, "failed", error=error)
                raise LibraryError("素材编码失败，请检查原图和模型后重试。") from exc
            try:
                return self._repository.transition(running, "completed", vector=vector)
            except LibraryError:
                # A stale job cannot be changed. If the database is still unavailable,
                # recovery will reconcile the running state on the next open.
                with suppress(LibraryError):
                    self._repository.transition(running, "failed", error="storage_failed")
                raise

    def recover_interrupted(self) -> int:
        try:
            with encoding_access(self._library):
                return self._repository.interrupt_running()
        except LibraryBusyError:
            return 0
