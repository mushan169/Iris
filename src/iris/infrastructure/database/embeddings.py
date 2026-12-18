"""SQLite storage for per-model image vectors and one current job per asset."""

import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime
from uuid import UUID, uuid4

from iris.domain.assets import AssetQuery, AssetUnavailableError
from iris.domain.embeddings import (
    MAX_ATTEMPTS, Embedding, EmbeddingJob, EmbeddingProgress, JobError, JobState, ModelInfo,
)
from iris.domain.library import LibraryError
from iris.infrastructure.database.access import LibraryRepository
from iris.infrastructure.database.search import asset_filter, fold_text


def _model(row: sqlite3.Row) -> ModelInfo:
    model = ModelInfo(
        provider=row["provider"], checkpoint=row["checkpoint"], revision=row["revision"],
        weights_sha256=row["weights_sha256"], preprocessing_signature=row["preprocessing_signature"],
        dimension=row["dimension"], supports_text=bool(row["supports_text"]),
        dtype=row["dtype"], normalization=row["normalization"],
    )
    if model.id != row["id"]:
        raise LibraryError("模型记录与特征空间标识不一致。")
    return model


def _check_model(db: sqlite3.Connection, model_id: str) -> None:
    row = db.execute("SELECT * FROM models WHERE id = ?", (model_id,)).fetchone()
    if row is None:
        raise LibraryError("模型尚未登记。")
    _model(row)


def _job(db: sqlite3.Connection, asset_id: UUID, model_id: str) -> EmbeddingJob | None:
    row = db.execute("""
        SELECT j.* FROM jobs j JOIN assets a ON a.id = j.asset_id
        WHERE j.asset_id = ? AND j.model_id = ? AND a.imported_at IS NOT NULL AND a.deleted_at IS NULL
    """, (str(asset_id), model_id)).fetchone()
    return _job_record(row) if row is not None else None


def _job_record(row: sqlite3.Row) -> EmbeddingJob:
    return EmbeddingJob(
        id=UUID(row["id"]), asset_id=UUID(row["asset_id"]), model_id=row["model_id"], state=row["state"],
        attempt=row["attempt"], error=row["error"], updated_at=datetime.fromisoformat(row["updated_at"]),
    )


class SQLiteEmbeddingRepository(LibraryRepository):
    def list_models(self) -> tuple[ModelInfo, ...]:
        with self._connect() as db:
            return tuple(_model(row) for row in db.execute("SELECT * FROM models ORDER BY id"))

    def enqueue(self, asset_id: UUID, model: ModelInfo) -> EmbeddingJob:
        with self._connect(write=True) as db:
            db.execute("""
                INSERT INTO models(id, provider, checkpoint, revision, weights_sha256,
                                   preprocessing_signature, dimension, supports_text, dtype, normalization)
                VALUES (:id, :provider, :checkpoint, :revision, :weights_sha256,
                        :preprocessing_signature, :dimension, :supports_text, :dtype, :normalization)
                ON CONFLICT(id) DO NOTHING
            """, {"id": model.id, **asdict(model)})
            _check_model(db, model.id)
            db.execute("""
                INSERT INTO jobs(id, asset_id, model_id, state, attempt, updated_at)
                SELECT ?, id, ?, 'queued', 0, ? FROM assets
                WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL
                ON CONFLICT(asset_id, model_id) DO NOTHING
            """, (str(uuid4()), model.id, datetime.now(UTC).isoformat(), str(asset_id)))
            job = _job(db, asset_id, model.id)
            if job is None:
                raise AssetUnavailableError("只能为已导入且未删除的素材建立任务。")
            return job

    def job(self, asset_id: UUID, model: ModelInfo) -> EmbeddingJob | None:
        with self._connect() as db:
            return _job(db, asset_id, model.id)

    def progress(self, model: ModelInfo) -> EmbeddingProgress:
        with self._connect() as db:
            rows = db.execute("""
                SELECT coalesce(j.state, 'unindexed') AS state, count(*) AS total FROM assets a
                LEFT JOIN jobs j ON j.asset_id = a.id AND j.model_id = ?
                WHERE a.imported_at IS NOT NULL AND a.deleted_at IS NULL GROUP BY j.state
            """, (model.id,))
            return EmbeddingProgress(**{row["state"]: row["total"] for row in rows})

    def pending_ids(self, model: ModelInfo, limit: int | None) -> tuple[UUID, ...]:
        # Take one snapshot of IDs. Paging by offset would skip work as jobs finish.
        with self._connect() as db:
            rows = db.execute("""
                SELECT a.id FROM assets a
                LEFT JOIN jobs j ON j.asset_id = a.id AND j.model_id = ?
                WHERE a.imported_at IS NOT NULL AND a.deleted_at IS NULL
                  AND (j.id IS NULL OR j.state = 'queued')
                ORDER BY j.id IS NULL, j.updated_at, a.imported_at, a.id LIMIT ?
            """, (model.id, -1 if limit is None else limit))
            return tuple(UUID(row["id"]) for row in rows)

    def retryable_jobs(self, model: ModelInfo, limit: int | None) -> tuple[EmbeddingJob, ...]:
        # One snapshot per explicit request. A repeated failure is never retried in this pass.
        with self._connect() as db:
            rows = db.execute("""
                SELECT j.* FROM jobs j JOIN assets a ON a.id = j.asset_id
                WHERE j.model_id = ? AND j.state IN ('failed', 'cancelled') AND j.attempt < ?
                  AND a.imported_at IS NOT NULL AND a.deleted_at IS NULL
                ORDER BY j.updated_at, j.id LIMIT ?
            """, (model.id, MAX_ATTEMPTS, -1 if limit is None else limit))
            return tuple(_job_record(row) for row in rows)

    def candidates(
        self, model: ModelInfo, query: AssetQuery, folder_id: UUID | None, *,
        reference_id: UUID | None, exclude_id: UUID | None, exclude_sha256: str | None,
    ) -> tuple[tuple[UUID, Embedding], ...]:
        predicate, params = asset_filter(query, folder_id)
        if exclude_id is not None:
            predicate += " AND a.id != ?"
            params.append(str(exclude_id))
        if exclude_sha256 is not None:
            predicate += " AND a.sha256 != ?"
            params.append(exclude_sha256)
        with self._connect() as db:
            # The reference need not match the filters, but must still be visible.
            if reference_id is not None and db.execute("""
                SELECT 1 FROM assets WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL
            """, (str(reference_id),)).fetchone() is None:
                raise AssetUnavailableError("参考素材不可用。")
            if query.text.strip():
                db.create_function("iris_fold", 1, fold_text, deterministic=True)
            rows = db.execute(f"""
                SELECT a.id, e.vector FROM jobs j JOIN assets a ON a.id = j.asset_id
                LEFT JOIN embeddings e ON e.asset_id = j.asset_id AND e.model_id = j.model_id
                WHERE j.model_id = ? AND j.state = 'completed' AND {predicate}
            """, (model.id, *params)).fetchall()
            if rows:
                _check_model(db, model.id)
        # Release the library lock before checking vector norms and scoring.
        return tuple((UUID(row["id"]), Embedding(model, "image", row["vector"])) for row in rows)

    def get(self, asset_id: UUID, model: ModelInfo) -> Embedding | None:
        with self._connect() as db:
            job = _job(db, asset_id, model.id)
            if job is None or job.state != "completed":
                return None
            _check_model(db, model.id)
            row = db.execute(
                "SELECT vector FROM embeddings WHERE asset_id = ? AND model_id = ?",
                (str(asset_id), model.id),
            ).fetchone()
            if row is None:
                raise LibraryError("已完成的编码任务缺少向量。")
            return Embedding(model, "image", row["vector"])

    def transition(
        self, job: EmbeddingJob, state: JobState, *,
        vector: Embedding | None = None, error: JobError | None = None,
    ) -> EmbeddingJob:
        allowed = {
            "queued": ("running", "cancelled"),
            "running": ("completed", "failed", "cancelled"),
            "failed": ("queued",),
            "cancelled": ("queued",),
        }
        if state not in allowed.get(job.state, ()):
            raise LibraryError("当前编码任务状态不允许此操作。")
        if state in ("queued", "running") and job.attempt >= MAX_ATTEMPTS:
            raise LibraryError("编码任务已达到尝试次数上限。")
        if (state == "completed") != (vector is not None) or (state == "failed") != (error is not None):
            raise LibraryError("编码任务状态与结果不一致。")
        if vector is not None and (vector.model.id != job.model_id or vector.modality != "image"):
            raise LibraryError("只能保存该任务所属模型的图像向量。")

        with self._connect(write=True) as db:
            # BEGIN IMMEDIATE keeps this comparison and both writes in one transaction.
            if _job(db, job.asset_id, job.model_id) != job:
                raise LibraryError("编码任务已变化或素材不可用。")
            _check_model(db, job.model_id)
            now = datetime.now(UTC)
            # A new ID fences off late completions even after cancellation and retry.
            key = uuid4() if state == "queued" else job.id
            attempt = job.attempt + int(state == "running")
            db.execute("""
                UPDATE jobs SET id = ?, state = ?, attempt = ?, error = ?, updated_at = ? WHERE id = ?
            """, (str(key), state, attempt, error, now.isoformat(), str(job.id)))
            if vector is not None:
                db.execute("""
                    INSERT INTO embeddings(asset_id, model_id, dimension, vector, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                """, (str(job.asset_id), job.model_id, vector.model.dimension, vector.data, now.isoformat()))
            return EmbeddingJob(key, job.asset_id, job.model_id, state, attempt, error, now)

    def interrupt_running(self) -> int:
        # An ordinary open of a clean library should only need read access.
        with self._connect() as db:
            if db.execute("SELECT 1 FROM jobs WHERE state = 'running' LIMIT 1").fetchone() is None:
                return 0
        with self._connect(write=True) as db:
            return db.execute("""
                UPDATE jobs SET state = 'failed', error = 'interrupted', updated_at = ?
                WHERE state = 'running'
            """, (datetime.now(UTC).isoformat(),)).rowcount
