"""Feature space identities, portable vectors and durable image encoding jobs."""

import hashlib
import json
import math
import re
import struct
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from iris.domain.assets import AssetQuery
from iris.domain.library import LibraryError

Modality = Literal["image", "text"]
JobState = Literal["queued", "running", "completed", "failed", "cancelled"]
JobError = Literal["image_unavailable", "encoding_failed", "invalid_output", "storage_failed", "interrupted"]
MAX_ATTEMPTS = 3


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelInfo:
    provider: str
    checkpoint: str
    revision: str
    weights_sha256: str
    preprocessing_signature: str
    dimension: int
    supports_text: bool = True
    dtype: Literal["float32"] = "float32"
    normalization: Literal["l2"] = "l2"

    def __post_init__(self) -> None:
        for field in (self.provider, self.checkpoint, self.revision, self.preprocessing_signature):
            if not isinstance(field, str) or not field or field != field.strip() or not field.isprintable():
                raise LibraryError("模型标识、版本或预处理签名无效。")
        if not isinstance(self.weights_sha256, str) or not re.fullmatch("[0-9a-f]{64}", self.weights_sha256):
            raise LibraryError("模型权重摘要无效。")
        if (
            type(self.dimension) is not int or not 0 < self.dimension < 2**63
            or type(self.supports_text) is not bool
        ):
            raise LibraryError("模型维度或文本能力标记无效。")
        if self.dtype != "float32" or self.normalization != "l2":
            raise LibraryError("仅支持 L2 归一化的 float32 向量。")

    @property
    def id(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class Embedding:
    """An immutable unit vector with its originating model and modality."""

    model: ModelInfo
    modality: Modality
    data: bytes

    def __post_init__(self) -> None:
        if self.modality not in ("image", "text") or (self.modality == "text" and not self.model.supports_text):
            raise LibraryError("模型不支持该输入类型。")
        if not isinstance(self.data, bytes) or len(self.data) != self.model.dimension * 4:
            raise LibraryError("向量长度与模型维度不符。")
        if not math.isclose(math.hypot(*self.values), 1.0, abs_tol=1e-6):
            raise LibraryError("向量含有无效数值或未归一化。")

    @property
    def values(self) -> tuple[float, ...]:
        return struct.unpack(f"<{self.model.dimension}f", self.data)

    @classmethod
    def from_values(
        cls, model: ModelInfo, modality: Modality, values: Sequence[float]
    ) -> "Embedding":
        if len(values) != model.dimension:
            raise LibraryError("向量长度与模型维度不符。")
        try:
            norm = math.hypot(*values)
            if not math.isfinite(norm) or norm == 0:
                raise LibraryError("无法归一化零向量或非有限向量。")
            data = struct.pack(f"<{model.dimension}f", *(value / norm for value in values))
        except (OverflowError, TypeError, struct.error) as exc:
            raise LibraryError("模型向量包含无效数值。") from exc
        return cls(model, modality, data)


@dataclass(frozen=True, slots=True)
class EmbeddingJob:
    id: UUID
    asset_id: UUID
    model_id: str
    state: JobState
    attempt: int
    error: JobError | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class EmbeddingProgress:
    unindexed: int = 0
    queued: int = 0
    running: int = 0
    completed: int = 0
    failed: int = 0
    cancelled: int = 0


@dataclass(frozen=True, slots=True)
class SearchHit:
    asset_id: UUID
    score: float


class EmbeddingRepository(Protocol):
    def list_models(self) -> tuple[ModelInfo, ...]: ...

    def enqueue(self, asset_id: UUID, model: ModelInfo) -> EmbeddingJob: ...

    def job(self, asset_id: UUID, model: ModelInfo) -> EmbeddingJob | None: ...

    def progress(self, model: ModelInfo) -> EmbeddingProgress: ...

    def pending_ids(self, model: ModelInfo, limit: int | None) -> tuple[UUID, ...]: ...

    def retryable_jobs(self, model: ModelInfo, limit: int | None) -> tuple[EmbeddingJob, ...]: ...

    def candidates(
        self, model: ModelInfo, query: AssetQuery, folder_id: UUID | None, *,
        reference_id: UUID | None, exclude_id: UUID | None, exclude_sha256: str | None,
    ) -> tuple[tuple[UUID, Embedding], ...]: ...

    def get(self, asset_id: UUID, model: ModelInfo) -> Embedding | None: ...

    def transition(
        self, job: EmbeddingJob, state: JobState, *,
        vector: Embedding | None = None, error: JobError | None = None,
    ) -> EmbeddingJob: ...

    def interrupt_running(self) -> int: ...
