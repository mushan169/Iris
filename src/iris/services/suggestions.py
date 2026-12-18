"""Read-only tag suggestions for a single visible asset."""

import math
from dataclasses import dataclass
from itertools import batched
from threading import Event
from typing import Literal
from uuid import UUID

from PIL import Image

from iris.ai import MultimodalEncoder
from iris.ai.tag_prompts import TAG_NAMES, TAG_PROMPTS
from iris.domain.embeddings import Embedding, ModelInfo
from iris.domain.library import Library, LibraryError
from iris.services.embeddings import EmbeddingService
from iris.services.images import ImageService
from iris.services.metadata import MetadataService

_MAX_SUGGESTIONS = 8
_TEXT_BATCH = 8


@dataclass(frozen=True, slots=True)
class TagSuggestion:
    name: str
    score: float


class TagSuggestionService:
    """Use on one serial worker. Cache only the fixed vocabulary, never user data."""

    def __init__(self) -> None:
        self._cache_key: tuple[ModelInfo, str] | None = None
        self._vectors: tuple[Embedding, ...] = ()

    def _text_vectors(
        self, encoder: MultimodalEncoder, model: ModelInfo, language: str, stop: Event,
    ) -> tuple[Embedding, ...]:
        if self._cache_key == (model, language):
            return self._vectors
        prompts = (zh if language == "zh" else en for _, zh, en in TAG_PROMPTS)
        vectors: list[Embedding] = []
        for batch in batched(prompts, _TEXT_BATCH):
            if stop.is_set():
                return ()
            rows = encoder.encode_texts(batch)
            if len(rows) != len(batch) or encoder.model_info() != model or any(
                not isinstance(row, Embedding) or row.model != model or row.modality != "text"
                for row in rows
            ):
                raise LibraryError("标签文本向量与模型或词表不匹配。")
            vectors.extend(rows)
        if stop.is_set():
            return ()
        self._cache_key = (model, language)
        self._vectors = tuple(vectors)
        return self._vectors

    def suggest(
        self, library: Library, asset_id: UUID, encoder: MultimodalEncoder, *,
        language: Literal["zh", "en"] = "zh", cancel: Event | None = None,
    ) -> tuple[TagSuggestion, ...]:
        """Rank by normalized dot product. Scores are not probabilities."""
        stop = cancel or Event()
        if stop.is_set():
            return ()
        if not isinstance(asset_id, UUID) or language not in ("zh", "en"):
            raise LibraryError("请选择单张素材和有效的标签语言。")
        model = encoder.model_info()
        if not model.supports_text or not isinstance(encoder, MultimodalEncoder):
            raise LibraryError("标签建议需要支持图文输入的模型。")
        try:
            vector = EmbeddingService(library).get(asset_id, model)
            if vector is None:
                raster = ImageService(library).preview(asset_id)
                if stop.is_set():
                    return ()
                with Image.frombytes("RGBA", (raster.width, raster.height), raster.rgba) as image:
                    vector, = encoder.encode_images([image])
            if (
                not isinstance(vector, Embedding) or vector.modality != "image"
                or vector.model != model or encoder.model_info() != model
            ):
                raise LibraryError("标签建议的图像向量与模型不匹配。")
            texts = self._text_vectors(encoder, model, language, stop)
        except LibraryError:
            raise
        except Exception as exc:
            raise LibraryError("标签建议编码失败，请检查模型和设备。") from exc
        if stop.is_set():
            return ()

        # Recheck visibility and tag membership after the potentially long inference.
        existing = {tag.casefold() for tag in MetadataService(library).read((asset_id,)).tags}
        values = vector.values
        suggestions = [
            TagSuggestion(name, math.sumprod(values, text.values))
            for name, text in zip(TAG_NAMES, texts, strict=True)
            if name.casefold() not in existing
        ]
        suggestions.sort(key=lambda tag: (-tag.score, tag.name))
        return () if stop.is_set() else tuple(suggestions[:_MAX_SUGGESTIONS])
