"""Optional local Transformers adapter for verified CLIP snapshots."""

from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from PIL import Image

from iris.domain.embeddings import Embedding, ModelInfo
from iris.domain.library import LibraryError

if TYPE_CHECKING:
    from transformers import ChineseCLIPModel, ChineseCLIPProcessor, CLIPModel, CLIPProcessor


class ClipSnapshot(Protocol):
    """A trusted manifest supplied by the caller, never read from an asset library."""

    @property
    def repo(self) -> str: ...

    @property
    def revision(self) -> str: ...

    @property
    def weights_sha256(self) -> str: ...

    @property
    def config_sha256(self) -> str: ...

    def verify(self, root: Path) -> Path: ...


class LocalClipEncoder:
    def __init__(
        self, snapshot: ClipSnapshot, root: Path, *, device: Literal["cpu", "cuda"] = "cpu"
    ) -> None:
        if device not in ("cpu", "cuda"):
            raise LibraryError("请选择 CPU 或 CUDA 设备。")
        self._snapshot = snapshot
        self._root = root
        self._device = device
        self._model: CLIPModel | ChineseCLIPModel | None = None
        self._processor: CLIPProcessor | ChineseCLIPProcessor | None = None
        self._info: ModelInfo | None = None

    def load(self) -> None:
        if self._model is not None:
            raise LibraryError("编码器已加载。")
        snapshot = self._snapshot
        try:
            folder = snapshot.verify(self._root)
            if not folder.is_dir():
                raise LibraryError("本地模型目录不可用。")
            from transformers import ChineseCLIPModel, ChineseCLIPProcessor, CLIPModel, CLIPProcessor

            if snapshot.repo == "openai/clip-vit-base-patch32":
                model_cls, processor_cls = CLIPModel, CLIPProcessor
            elif snapshot.repo == "OFA-Sys/chinese-clip-vit-base-patch16":
                model_cls, processor_cls = ChineseCLIPModel, ChineseCLIPProcessor
            else:
                raise LibraryError("不支持此 CLIP 模型。")
            processor = processor_cls.from_pretrained(folder, local_files_only=True, use_fast=False)
            model, loading = model_cls.from_pretrained(
                folder, local_files_only=True, use_safetensors=False, weights_only=True,
                output_loading_info=True,
            )
            if any(loading.values()):
                raise LibraryError("模型权重未完整加载。")
            model.eval().float().to(self._device)
            signature = (
                f"iris-rgb-white-v1|{type(model).__name__}|{snapshot.config_sha256}"
                f"|{type(processor.image_processor).__name__}"
                f"|{type(processor.tokenizer).__name__}|transformers-{version('transformers')}"
                f"|pillow-{version('pillow')}"
            )
            self._info = ModelInfo(
                provider="transformers", checkpoint=snapshot.repo, revision=snapshot.revision,
                weights_sha256=snapshot.weights_sha256, preprocessing_signature=signature,
                dimension=model.config.projection_dim,
            )
            self._processor, self._model = processor, model
        except ImportError as exc:
            raise LibraryError("请在已安装 PyTorch 和 Transformers 的环境中运行。") from exc
        except (OSError, ValueError, RuntimeError) as exc:
            raise LibraryError("无法加载模型，请检查本地快照与运行设备。") from exc

    def model_info(self) -> ModelInfo:
        if self._info is None:
            raise LibraryError("编码器尚未加载。")
        return self._info

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        info = self.model_info()
        if not images:
            return ()
        assert self._processor is not None and self._model is not None
        import torch

        # Preserve the appearance of transparent drawings on a white surface.
        rgb = []
        for image in images:
            background = Image.new("RGB", image.size, "white")
            rgba = image.convert("RGBA")
            background.paste(rgba, mask=rgba.getchannel("A"))
            rgb.append(background)
        with torch.inference_mode():
            inputs = self._processor(images=rgb, return_tensors="pt").to(self._device)
            features = self._model.get_image_features(**inputs)
            if features.shape != (len(images), info.dimension):
                raise LibraryError("模型返回的图像向量形状不正确。")
            return tuple(Embedding.from_values(info, "image", row) for row in features.float().tolist())

    def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        info = self.model_info()
        if not texts:
            return ()
        if isinstance(texts, str) or any(not isinstance(text, str) or not text.strip() for text in texts):
            raise LibraryError("请输入非空文本列表。")
        assert self._processor is not None and self._model is not None
        import torch
        from transformers import ChineseCLIPModel

        with torch.inference_mode():
            inputs = self._processor(text=list(texts), padding=True, return_tensors="pt").to(self._device)
            if isinstance(self._model, ChineseCLIPModel):
                # Transformers 4.57.6's text-only helper expects a disabled pooler.
                # Match ChineseCLIPModel.forward: project the final CLS token.
                hidden = self._model.text_model(**inputs, return_dict=True).last_hidden_state
                features = self._model.text_projection(hidden[:, 0])
            else:
                features = self._model.get_text_features(**inputs)
            if features.shape != (len(texts), info.dimension):
                raise LibraryError("模型返回的文本向量形状不正确。")
            return tuple(Embedding.from_values(info, "text", row) for row in features.float().tolist())

    def unload(self) -> None:
        self._model = self._processor = self._info = None
