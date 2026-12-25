"""Export one persisted palette in Adobe's RGB Color Swatches format."""

import re
from pathlib import Path, PureWindowsPath
from struct import pack
from uuid import UUID

from iris.domain.colors import normalize_hex
from iris.domain.library import Library, LibraryError
from iris.domain.saved_palettes import PaletteChanged, PaletteTarget, SavedSwatch
from iris.infrastructure.storage.aco import AcoExistsError, publish_aco
from iris.services.saved_palettes import SavedPaletteService

__all__ = ["AcoExistsError", "AcoExportService", "aco_filename"]


def aco_filename(name: str) -> str:
    """Suggest a single filename even if the display name contains path syntax."""
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    if stem.lower().endswith(".aco"):
        stem = stem[:-4].rstrip(" .")
    # Stay within common component limits without splitting a multibyte character.
    stem = stem.encode("utf-8")[:240].decode("utf-8", "ignore").rstrip(" .") or "调色盘"
    if PureWindowsPath(stem).is_reserved():
        stem = "_" + stem
    return stem + ".aco"


def _encode(swatches: tuple[SavedSwatch, ...]) -> bytes:
    count = len(swatches)
    if not count:
        raise LibraryError("调色盘为空，请先添加颜色。")
    if count > 65535:
        raise LibraryError("一个 ACO 文件最多可保存 65,535 色。")
    # The v1 section lets readers that ignore v2 names still load every RGB value.
    plain = bytearray(pack(">HH", 1, count))
    named = bytearray(pack(">HH", 2, count))
    for swatch in swatches:
        try:
            value = normalize_hex(swatch.hex)
            red, green, blue = bytes.fromhex(value[1:])
            name = swatch.name or value
            if "\x00" in name:
                raise ValueError("embedded NUL")
            label = (name + "\x00").encode("utf-16-be")
        except ValueError as exc:
            raise LibraryError("色值或颜色名称无效，请检查后重试。") from exc
        record = pack(">5H", 0, red * 257, green * 257, blue * 257, 0)
        plain.extend(record)
        named.extend(record)
        # ACO counts UTF-16 code units, including the terminator, not code points.
        named.extend(pack(">I", len(label) // 2))
        named.extend(label)
    plain.extend(named)
    return bytes(plain)


class AcoExportService:
    def __init__(self, library: Library) -> None:
        self._library = library
        self._palettes = SavedPaletteService(library)

    def export(
        self, palette: PaletteTarget, destination: Path, *,
        overwrite: bool = False, existing: AcoExistsError | None = None,
    ) -> Path:
        """Pass the original AcoExistsError on confirmation to protect intervening edits."""
        if not isinstance(palette, PaletteTarget) or not isinstance(palette.id, UUID):
            raise LibraryError("请选择要导出的调色盘。")
        catalog = self._palettes.catalog(palette.id)
        if catalog.current != palette:
            raise PaletteChanged("调色盘已修改或删除，请刷新后重新导出。")
        return publish_aco(
            self._library, destination, _encode(catalog.swatches), overwrite=overwrite, existing=existing,
        )
