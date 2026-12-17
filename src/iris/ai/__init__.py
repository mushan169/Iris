"""Encoder contracts. Importing this module never loads model runtimes or weights."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Protocol, runtime_checkable

from PIL import Image

from iris.domain.embeddings import Embedding, ModelInfo
from iris.domain.library import LibraryError


class ImageEncoder(Protocol):
    def load(self) -> None: ...

    def model_info(self) -> ModelInfo: ...

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]: ...

    def unload(self) -> None: ...


@runtime_checkable
class MultimodalEncoder(ImageEncoder, Protocol):
    def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]: ...


@contextmanager
def loaded_encoder[T: ImageEncoder](encoder: T) -> Iterator[T]:
    """Own a single model lifecycle, including cleanup after partial loads."""
    try:
        encoder.load()
        info = encoder.model_info()
        if info.supports_text and not isinstance(encoder, MultimodalEncoder):
            raise LibraryError("模型声明支持文本，但缺少文本编码接口。")
        yield encoder
    finally:
        encoder.unload()
