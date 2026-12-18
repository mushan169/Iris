"""Optional local Transformers adapter for verified CLIP snapshots."""

from collections.abc import Sequence
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from PIL import Image

from iris.ai.checkpoints import CHINESE_CLIP, CLIP, Checkpoint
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


def _identity(
    snapshot: ClipSnapshot, model: str, processor: str, tokenizer: str, dimension: int,
) -> ModelInfo:
    signature = (
        f"iris-rgb-white-v1|{model}|{snapshot.config_sha256}"
        f"|{processor}|{tokenizer}|transformers-{version('transformers')}"
        f"|pillow-{version('pillow')}"
    )
    return ModelInfo(
        provider="transformers", checkpoint=snapshot.repo, revision=snapshot.revision,
        weights_sha256=snapshot.weights_sha256, preprocessing_signature=signature,
        dimension=dimension,
    )


def local_model_info(snapshot: Checkpoint, root: Path) -> ModelInfo:
    """Predict the pinned processor's identity without importing torch or loading weights."""
    try:
        snapshot.check_files(root)
    except (OSError, ValueError) as exc:
        raise LibraryError("模型缺失或配置不完整，请检查 models 文件夹。") from exc
    try:
        if find_spec("torch") is None or find_spec("transformers") is None:
            raise ImportError
        if snapshot == CHINESE_CLIP:
            return _identity(snapshot, "ChineseCLIPModel", "ChineseCLIPImageProcessor", "BertTokenizer", 512)
        if snapshot == CLIP:
            return _identity(snapshot, "CLIPModel", "CLIPImageProcessor", "CLIPTokenizer", 512)
        raise LibraryError("不支持此 CLIP 模型。")
    except (ImportError, ValueError) as exc:
        raise LibraryError("缺少模型运行库，请使用 AI 环境启动 Iris。") from exc


def cuda_available() -> bool:
    try:
        import torch
    except (ImportError, OSError, RuntimeError) as exc:
        raise LibraryError("无法载入 PyTorch，请检查 AI 环境。") from exc
    try:
        return torch.cuda.is_available()
    except (OSError, RuntimeError):
        return False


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

            if snapshot.repo == CLIP.repo:
                model_cls, processor_cls = CLIPModel, CLIPProcessor
            elif snapshot.repo == CHINESE_CLIP.repo:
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
            self._info = _identity(
                snapshot, type(model).__name__, type(processor.image_processor).__name__,
                type(processor.tokenizer).__name__, model.config.projection_dim,
            )
            self._processor, self._model = processor, model
        except ImportError as exc:
            raise LibraryError("请使用已安装 PyTorch 和 Transformers 的 AI 环境。") from exc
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
            inputs = self._processor(text=list(texts), padding=True, return_tensors="pt")
            if inputs["input_ids"].shape[1] > self._model.config.text_config.max_position_embeddings:
                raise LibraryError("描述超过当前模型的长度限制，请缩短后重试。")
            inputs = inputs.to(self._device)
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
        release_cuda = self._model is not None and self._device == "cuda"
        self._model = self._processor = self._info = None
        if release_cuda:
            import torch

            torch.cuda.empty_cache()
