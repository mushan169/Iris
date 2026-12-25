"""Read-only text and image retrieval. Call on a worker with a loaded encoder."""

from dataclasses import dataclass
from pathlib import Path
from threading import Event
from uuid import UUID

from PIL import Image

from iris.ai import ImageEncoder, MultimodalEncoder
from iris.ai.ranking import check_top_k, rank
from iris.domain.assets import AssetQuery, ImageRegion, InvalidImageError
from iris.domain.embeddings import Embedding, EmbeddingRepository, ModelInfo, SearchHit
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.embeddings import SQLiteEmbeddingRepository
from iris.infrastructure.storage.images import decode_verified, inspect_image
from iris.services.images import ImageService


@dataclass(frozen=True, slots=True)
class RegionQuery:
    """An in-memory reference to a selection in the upright original."""

    asset_id: UUID
    region: ImageRegion


def _encode(encoder: ImageEncoder, value: str | Image.Image) -> Embedding:
    model = encoder.model_info()
    modality = "text" if isinstance(value, str) else "image"
    try:
        if isinstance(value, str):
            if not model.supports_text or not isinstance(encoder, MultimodalEncoder):
                raise LibraryError("当前模型不支持文本查询。")
            vector, = encoder.encode_texts([value])
        else:
            vector, = encoder.encode_images([value])
    except LibraryError:
        raise
    except Exception as exc:
        raise LibraryError("查询编码失败，请检查输入或模型。") from exc
    if (
        not isinstance(vector, Embedding) or vector.modality != modality
        or vector.model != model or encoder.model_info() != model
    ):
        raise LibraryError("查询向量与模型或输入类型不匹配。")
    return vector


class SearchService:
    def __init__(self, library: Library, repository: EmbeddingRepository | None = None) -> None:
        self._library = library
        self._repository = repository if repository is not None else SQLiteEmbeddingRepository(library)
        self._images = ImageService(library)

    def by_text(
        self, text: str, encoder: MultimodalEncoder, *, top_k: int = 20,
        query: AssetQuery = AssetQuery(), folder_id: UUID | None = None,
    ) -> tuple[SearchHit, ...]:
        check_top_k(top_k)
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise ValueError("请输入有效的查询文本。")
        vector = _encode(encoder, text.strip())
        return self._search(vector, top_k, query, folder_id)

    def by_asset(
        self, asset_id: UUID, model: ModelInfo | ImageEncoder, *, exclude_self: bool = True,
        top_k: int = 20, query: AssetQuery = AssetQuery(), folder_id: UUID | None = None,
    ) -> tuple[SearchHit, ...]:
        """Use a saved vector, or encode a visible, unindexed reference in memory."""
        check_top_k(top_k)
        if not isinstance(asset_id, UUID):
            raise ValueError("请选择有效的参考素材。")
        info = model if isinstance(model, ModelInfo) else model.model_info()
        vector = self._repository.get(asset_id, info)
        if vector is None:
            if isinstance(model, ModelInfo):
                raise LibraryError("参考素材不可用或尚未索引，请检查素材或提供已加载的编码器。")
            raster = self._images.preview(asset_id)
            with Image.frombytes("RGBA", (raster.width, raster.height), raster.rgba) as image:
                vector = _encode(model, image)
            if vector.model != info:
                raise LibraryError("查询期间模型已切换。")
        return self._search(
            vector, top_k, query, folder_id,
            reference_id=asset_id, exclude_id=asset_id if exclude_self else None,
        )

    def by_region(
        self, asset_id: UUID, region: ImageRegion, encoder: ImageEncoder, *,
        top_k: int = 20, query: AssetQuery = AssetQuery(), folder_id: UUID | None = None,
        cancel: Event | None = None,
    ) -> tuple[SearchHit, ...]:
        """Encode a temporary crop and search other assets' whole-image vectors."""
        check_top_k(top_k)
        if not isinstance(asset_id, UUID):
            raise ValueError("请选择有效的参考素材。")
        if cancel is not None and cancel.is_set():
            return ()
        with self._images.region(asset_id, region) as crop:
            if crop.getbbox(alpha_only=True) is None:
                raise InvalidImageError("选区内没有可见像素，请重新框选。")
            if cancel is not None and cancel.is_set():
                return ()
            vector = _encode(encoder, crop)
        return self._search(
            vector, top_k, query, folder_id, reference_id=asset_id, exclude_id=asset_id,
            cancel=cancel,
        )

    def by_file(
        self, source: str | Path, encoder: ImageEncoder, *, exclude_self: bool = False,
        top_k: int = 20, query: AssetQuery = AssetQuery(), folder_id: UUID | None = None,
    ) -> tuple[SearchHit, ...]:
        """Never import a reference. Optional self-exclusion compares original bytes."""
        check_top_k(top_k)
        try:
            path = Path(source).absolute()
            if path.is_symlink() or path.resolve().is_relative_to(self._library.root):
                raise InvalidImageError("请选择库外的普通图片文件。")
        except (OSError, RuntimeError, ValueError) as exc:
            raise InvalidImageError("无法访问参考图片。") from exc
        info = inspect_image(path)
        with decode_verified(path, info) as image:
            vector = _encode(encoder, image)
        return self._search(
            vector, top_k, query, folder_id, exclude_sha256=info.sha256 if exclude_self else None,
        )

    def _search(
        self, vector: Embedding, top_k: int, query: AssetQuery, folder_id: UUID | None, *,
        reference_id: UUID | None = None, exclude_id: UUID | None = None,
        exclude_sha256: str | None = None, cancel: Event | None = None,
    ) -> tuple[SearchHit, ...]:
        if cancel is not None and cancel.is_set():
            return ()
        candidates = self._repository.candidates(
            vector.model, query, folder_id, reference_id=reference_id,
            exclude_id=exclude_id, exclude_sha256=exclude_sha256,
        )
        if cancel is not None and cancel.is_set():
            return ()
        hits = rank(vector, candidates, top_k)
        return () if cancel is not None and cancel.is_set() else hits
