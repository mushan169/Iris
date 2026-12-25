"""Offline Qwen3-VL-Embedding for still images and drawing reference queries."""

from collections.abc import Sequence
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
from typing import Literal

from PIL import Image

from iris.ai.checkpoints import QWEN_VL
from iris.domain.embeddings import Embedding, ModelInfo
from iris.domain.library import LibraryError

RETRIEVAL = ("Retrieve illustrations matching the description. Pay attention to the subject, "
             "its position, lighting, colors and drawing style.")


def _identity(instruct: bool) -> ModelInfo:
    prompt = RETRIEVAL if instruct else "default"
    return ModelInfo(
        provider="transformers", checkpoint=QWEN_VL.repo, revision=QWEN_VL.revision,
        weights_sha256=QWEN_VL.weights_sha256, dimension=2048,
        preprocessing_signature=(
            f"iris-rgb-white-v1|Qwen2VLImageProcessor|Qwen2TokenizerFast|{QWEN_VL.config_sha256}"
            f"|last-token-v1|transformers-{version('transformers')}|pillow-{version('pillow')}|{prompt}"
        ),
    )


def qwen_model_info(root: Path) -> ModelInfo:
    try:
        QWEN_VL.check_files(root)
    except (OSError, ValueError) as exc:
        raise LibraryError("Qwen3-VL 快照缺失或配置校验失败，请检查 models/Qwen。") from exc
    try:
        if any(find_spec(name) is None for name in ("torch", "transformers", "safetensors")):
            raise ImportError
        return _identity(True)
    except (ImportError, ValueError) as exc:
        raise LibraryError("缺少 Qwen3-VL 运行库，请使用 AI 环境启动 Iris。") from exc


class LocalQwenEncoder:
    def __init__(self, root: Path, *, device: Literal["cpu", "cuda"], instruct: bool = True) -> None:
        self._root = root
        self._device = device
        self._instruct = instruct
        self._model = self._processor = self._tokenizer = None
        self._template = ""
        self._info: ModelInfo | None = None

    def load(self) -> None:
        if self._model is not None:
            raise LibraryError("编码器已加载。")
        try:
            root = QWEN_VL.verify(self._root)
            import torch
            from transformers import Qwen2TokenizerFast, Qwen2VLImageProcessor, Qwen3VLForConditionalGeneration

            tokenizer = Qwen2TokenizerFast.from_pretrained(root, local_files_only=True)
            template = (root / "chat_template.jinja").read_text(encoding="utf-8")
            processor = Qwen2VLImageProcessor.from_pretrained(root, local_files_only=True)
            dtype = torch.float32
            if self._device == "cuda":
                dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
            checkpoint, loading = Qwen3VLForConditionalGeneration.from_pretrained(
                root, local_files_only=True, use_safetensors=True, dtype=dtype, output_loading_info=True,
            )
            info = _identity(self._instruct)
            if any(loading.values()) or checkpoint.config.text_config.hidden_size != info.dimension:
                raise LibraryError("Qwen3-VL 权重不完整或向量维数不匹配。")
            self._model = checkpoint.model.eval().to(self._device)
            self._template, self._tokenizer, self._processor = template, tokenizer, processor
            self._info = info
        except ImportError as exc:
            raise LibraryError("请使用支持 Qwen3-VL 的 AI 环境。") from exc
        except (OSError, ValueError, RuntimeError) as exc:
            raise LibraryError("无法加载 Qwen3-VL，请检查本地快照和设备。") from exc

    def model_info(self) -> ModelInfo:
        if self._info is None:
            raise LibraryError("编码器尚未加载。")
        return self._info

    def _encode(self, value: Image.Image | str) -> Embedding:
        info = self.model_info()
        import torch

        image = isinstance(value, Image.Image)
        if isinstance(value, str) and ("<|" in value or len(value) > 4096):
            raise LibraryError("请缩短画面描述并移除模型特殊标记。")
        content = [{"type": "image"}] if image else [{"type": "text", "text": value}]
        messages = [{"role": "user", "content": content}]
        if self._instruct and not image:
            messages.insert(0, {"role": "system", "content": RETRIEVAL})
        prompt = self._tokenizer.apply_chat_template(
            messages, chat_template=self._template, tokenize=False, add_generation_prompt=True,
        )
        with torch.inference_mode():
            visual = {}
            if isinstance(value, Image.Image):
                # Expand the template's one image token to its merged patch count.
                visual = self._processor(images=value, return_tensors="pt")
                tokens = int(visual["image_grid_thw"].prod()) // self._processor.merge_size**2
                prompt = prompt.replace("<|image_pad|>", "<|image_pad|>" * tokens)
                visual = visual.to(self._device)
            inputs = self._tokenizer(
                prompt, return_tensors="pt", return_token_type_ids=False,
            ).to(self._device)
            hidden = self._model(**inputs, **visual, use_cache=False).last_hidden_state
            return Embedding.from_values(info, "image" if image else "text", hidden[0, -1].float().tolist())

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        vectors = []
        for image in images:
            if image.mode == "RGB":
                vectors.append(self._encode(image))
            else:
                with image.convert("RGBA") as rgba, Image.new("RGB", image.size, "white") as rgb:
                    rgb.paste(rgba, mask=rgba.getchannel("A"))
                    vectors.append(self._encode(rgb))
        return tuple(vectors)

    def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        return tuple(self._encode(text) for text in texts)

    def unload(self) -> None:
        release_cuda = self._model is not None and self._device == "cuda"
        self._model = self._tokenizer = self._processor = self._info = None
        if release_cuda:
            import torch

            torch.cuda.empty_cache()
