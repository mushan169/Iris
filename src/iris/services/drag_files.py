"""Stage independent, named files for a copy-only desktop drag."""

import hashlib
import re
from concurrent.futures import CancelledError
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from threading import Event
from uuid import UUID

from iris.domain.assets import ImageInfo
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.library import check_asset_file
from iris.services.assets import AssetService


def _filename(image: ImageInfo, used: set[str]) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", image.name).strip(" .")
    extension = image.relative_path.suffix
    suffix = Path(name).suffix.lower()
    if suffix == extension or (extension == ".jpg" and suffix == ".jpeg"):
        name = name[:-len(suffix)]
        extension = suffix
    stem = name[:80].rstrip(" .") or "图片"
    if PureWindowsPath(stem).is_reserved():
        stem = "_" + stem
    candidate = stem + extension
    number = 1
    while candidate.casefold() in used:
        number += 1
        candidate = f"{stem} ({number}){extension}"
    used.add(candidate.casefold())
    return candidate


@dataclass
class DragFiles:
    directory: TemporaryDirectory[str]
    paths: tuple[Path, ...]

    @classmethod
    def prepare(
        cls, library: Library, ids: tuple[UUID, ...], *, cancel: Event | None = None,
    ) -> "DragFiles":
        service = AssetService(library)
        folder = TemporaryDirectory(prefix="Iris-drag-", ignore_cleanup_errors=True)
        paths: list[Path] = []
        used: set[str] = set()
        try:
            for offset in range(0, len(ids), 500):
                batch = ids[offset:offset + 500]
                assets = service.get_assets(batch)
                if len(assets) != len(batch):
                    raise LibraryError("部分素材不可用，请刷新后重试。")
                for asset in assets:
                    if cancel is not None and cancel.is_set():
                        raise CancelledError
                    info = asset.image
                    source = library.root / info.relative_path
                    check_asset_file(source)
                    target = Path(folder.name) / _filename(info, used)
                    digest = hashlib.sha256()
                    with source.open("rb") as original, target.open("xb") as copy:
                        while chunk := original.read(1024 * 1024):
                            if cancel is not None and cancel.is_set():
                                raise CancelledError
                            digest.update(chunk)
                            copy.write(chunk)
                        if copy.tell() != info.byte_size or digest.hexdigest() != info.sha256:
                            raise LibraryError("原图内容与素材记录不一致，已取消拖出。")
                    paths.append(target)
            return cls(folder, tuple(paths))
        except Exception as exc:
            folder.cleanup()
            if isinstance(exc, OSError):
                raise LibraryError("无法准备拖出文件，请检查原图和临时磁盘空间。") from exc
            raise
