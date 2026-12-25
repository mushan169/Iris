"""One local encoder per serial worker. No Qt or network dependency."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Literal
from uuid import UUID

from iris.ai import MultimodalEncoder, loaded_encoder
from iris.ai.checkpoints import CHINESE_CLIP, CLIP, QWEN_VL, Checkpoint
from iris.ai.clip import LocalClipEncoder, cuda_available, local_model_info
from iris.ai.qwen import LocalQwenEncoder, qwen_model_info
from iris.domain.assets import AssetQuery
from iris.domain.embeddings import EmbeddingProgress, ModelInfo, SearchHit
from iris.domain.library import Library, LibraryError
from iris.services.embeddings import EmbeddingService
from iris.services.search import RegionQuery, SearchService
from iris.services.suggestions import TagSuggestion, TagSuggestionService


class DeviceUnavailableError(LibraryError):
    """The user can retry this operation on CPU."""


@dataclass(frozen=True, slots=True)
class AISettings:
    model: Literal["chinese", "clip", "qwen"] = "chinese"
    device: Literal["auto", "cpu", "cuda"] = "auto"

    def __post_init__(self) -> None:
        if self.model not in ("chinese", "clip", "qwen") or self.device not in ("auto", "cpu", "cuda"):
            raise LibraryError("请选择支持的模型和运行设备。")

    @property
    def snapshot(self) -> Checkpoint:
        return {"chinese": CHINESE_CLIP, "clip": CLIP, "qwen": QWEN_VL}[self.model]


def _device_failure(error: BaseException | None) -> str | None:
    # Model, search and persistence adapters wrap runtime errors in LibraryError.
    # Inspect only explicit causes. Do not forward runtime messages or paths.
    while error is not None:
        if isinstance(error, RuntimeError):
            detail = str(error).casefold()
            if type(error).__name__ == "OutOfMemoryError" or "out of memory" in detail:
                return "显存不足，请切换到 CPU 重试。"
            if "cuda" in detail or "cublas" in detail:
                return "GPU 运行失败，请切换到 CPU 重试。"
        error = error.__cause__
    return None


class AISession:
    """Use from a single serial queue, including status refreshes and shutdown."""

    def __init__(self, root: Path = Path("models")) -> None:
        self._root = root
        self._settings: AISettings | None = None
        self._encoder: MultimodalEncoder | None = None
        self._resources = ExitStack()
        self._suggestions = TagSuggestionService()
        self.active_device = ""

    def close(self) -> None:
        self._settings = self._encoder = None
        self._suggestions = TagSuggestionService()
        self.active_device = ""
        self._resources.close()

    def _info(self, settings: AISettings) -> ModelInfo:
        if self._encoder is not None:
            if self._settings == settings:
                return self._encoder.model_info()
            self.close()
        if settings.model == "qwen":
            return qwen_model_info(self._root)
        return local_model_info(settings.snapshot, self._root)

    @contextmanager
    def _using(self, settings: AISettings, info: ModelInfo) -> Iterator[MultimodalEncoder]:
        try:
            if self._encoder is None:
                use_gpu = settings.device != "cpu" and cuda_available()
                if settings.device == "cuda" and not use_gpu:
                    raise DeviceUnavailableError("CUDA 不可用，请切换到 CPU。")
                device: Literal["cuda", "cpu"] = "cuda" if use_gpu else "cpu"
                self.active_device = device
                encoder = (LocalQwenEncoder(self._root, device=device) if settings.model == "qwen"
                           else LocalClipEncoder(settings.snapshot, self._root, device=device))
                self._resources.enter_context(loaded_encoder(encoder))
                if encoder.model_info() != info:
                    raise LibraryError("预处理版本不匹配，请检查 AI 环境。")
                self._settings, self._encoder = settings, encoder
            yield self._encoder
        except Exception as exc:
            message = _device_failure(exc) if self.active_device == "cuda" else None
            if message or self._encoder is None:
                self.close()
            if message:
                raise DeviceUnavailableError(message) from exc
            if isinstance(exc, LibraryError):
                raise
            raise LibraryError("AI 操作失败，请检查输入和运行环境。") from exc

    def status(self, library: Library, settings: AISettings) -> EmbeddingProgress:
        return EmbeddingService(library).progress(self._info(settings))

    def suggest_tags(
        self, library: Library, settings: AISettings, asset_id: UUID, *, cancel: Event | None = None,
    ) -> tuple[TagSuggestion, ...]:
        if cancel is not None and cancel.is_set():
            return ()
        info = self._info(settings)
        with self._using(settings, info) as encoder:
            return self._suggestions.suggest(
                library, asset_id, encoder,
                language="en" if settings.model == "clip" else "zh", cancel=cancel,
            )

    def index(
        self, library: Library, settings: AISettings, *, retry: bool, cancel: Event,
        on_progress: Callable[[EmbeddingProgress], None],
    ) -> EmbeddingProgress:
        info = self._info(settings)
        service = EmbeddingService(library)
        progress = service.progress(info)
        count = progress.failed + progress.cancelled if retry else progress.queued + progress.unindexed
        if not count or cancel.is_set():
            return progress
        with self._using(settings, info) as encoder:
            try:
                for _ in service.index_pending(encoder, retry=retry, cancel=cancel):
                    on_progress(service.progress(info))
            except LibraryError:
                # Inference may have failed after a task had already been claimed.
                on_progress(service.progress(info))
                raise
        return service.progress(info)

    def search(
        self, library: Library, settings: AISettings, source: str | UUID | Path | RegionQuery, *,
        query: AssetQuery, folder_id: UUID | None, top_k: int, cancel: Event | None = None,
    ) -> tuple[SearchHit, ...]:
        if cancel is not None and cancel.is_set():
            return ()
        info = self._info(settings)
        if cancel is not None and cancel.is_set():
            return ()
        service = SearchService(library)
        if isinstance(source, UUID) and EmbeddingService(library).get(source, info) is not None:
            return service.by_asset(source, info, query=query, folder_id=folder_id, top_k=top_k)
        with self._using(settings, info) as encoder:
            if isinstance(source, RegionQuery):
                return service.by_region(
                    source.asset_id, source.region, encoder, query=query, folder_id=folder_id,
                    top_k=top_k, cancel=cancel,
                )
            if isinstance(source, UUID):
                return service.by_asset(source, encoder, query=query, folder_id=folder_id, top_k=top_k)
            if isinstance(source, Path):
                return service.by_file(source, encoder, query=query, folder_id=folder_id, top_k=top_k)
            return service.by_text(source, encoder, query=query, folder_id=folder_id, top_k=top_k)
