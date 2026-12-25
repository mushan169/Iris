"""Trusted manifests for supported local snapshots. No Hub calls."""

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Checkpoint:
    repo: str
    revision: str
    weights_sha256: str
    config_sha256: str
    config_files: tuple[str, ...]
    weights_file: str = "pytorch_model.bin"

    def check_files(self, root: Path) -> Path:
        """Verify configuration and weight presence without reading the large binary."""
        folder = root / self.repo / self.revision
        files = (*self.config_files, self.weights_file)
        for name in files:
            path = folder / name
            if not path.is_file():
                raise ValueError(f"{self.repo} 缺少 {name}。请按实验说明准备本地文件。")
        # An extra tokenizer config or weight shard can change loader behaviour.
        if any(p.is_file() and p.name not in files for p in folder.iterdir()):
            raise ValueError(f"{self.repo} 存在清单之外的文件，请使用独立快照目录。")
        config = hashlib.sha256()
        for name in sorted(self.config_files):
            data = (folder / name).read_bytes()
            config.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
        if config.hexdigest() != self.config_sha256:
            raise ValueError(f"{self.repo} 配置或词表校验失败。")
        return folder

    def verify(self, root: Path) -> Path:
        folder = self.check_files(root)
        with (folder / self.weights_file).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != self.weights_sha256:
                raise ValueError(f"{self.repo} 权重校验失败。")
        return folder


CLIP = Checkpoint(
    "openai/clip-vit-base-patch32",
    "3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268",
    "a63082132ba4f97a80bea76823f544493bffa8082296d62d71581a4feff1576f",
    "7bef1bb6365bb6c3f7fb312da67c856fc15365a47163fac44d985782fd0a84f3",
    ("config.json", "merges.txt", "preprocessor_config.json", "special_tokens_map.json",
     "tokenizer.json", "tokenizer_config.json", "vocab.json"),
)
CHINESE_CLIP = Checkpoint(
    "OFA-Sys/chinese-clip-vit-base-patch16",
    "36e679e65c2a2fead755ae21162091293ad37834",
    "7b7b583c210c867410bc6bdb8a55fe14eec62999e0a9ea31ff222dc501f9cfbe",
    "dfbb75f0a66621140058748d7f5ce0c1c9b8dee84474a87a9785ca15d65a9ff6",
    ("config.json", "preprocessor_config.json", "vocab.txt"),
)
QWEN_VL = Checkpoint(
    "Qwen/Qwen3-VL-Embedding-2B",
    "9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda",
    "c73fa9caeddeb3ff831d46c085a7a5708343248ca777e90f2d486964464509c1",
    "97782c2a9f71f4569b1c57c3102987440b28918b8dc139f4579040c55383978f",
    ("added_tokens.json", "chat_template.jinja", "config.json", "merges.txt",
     "preprocessor_config.json", "special_tokens_map.json", "tokenizer.json",
     "tokenizer_config.json", "video_preprocessor_config.json", "vocab.json"),
    weights_file="model.safetensors",
)
