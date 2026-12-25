"""Collect, organize and edit a library's personal palettes."""

from uuid import UUID, uuid4

from iris.domain.colors import MAX_COLORS, normalize_hex
from iris.domain.library import Library, LibraryError
from iris.domain.saved_palettes import (
    UNGROUPED, CollectionResult, NewPalette, PaletteCatalog, PaletteChanged, PaletteTarget,
    SavedPaletteRepository, SavedSwatch, UndoBatch, palette_name,
)
from iris.infrastructure.database.saved_palettes import SQLiteSavedPaletteRepository


def _new_palette(target: NewPalette) -> NewPalette:
    if not isinstance(target, NewPalette):
        raise LibraryError("请选择分组并输入调色盘名称。")
    return NewPalette(palette_name(target.name), palette_name(target.group))


def _check_palette(palette: PaletteTarget) -> None:
    if (not isinstance(palette, PaletteTarget) or not isinstance(palette.id, UUID)
            or type(palette.count) is not int or palette.count < 0
            or type(palette.revision) is not int or not 1 <= palette.revision < 2**63):
        raise LibraryError("请选择有效的调色盘。")


def _check_swatch(palette: PaletteTarget, swatch_id: UUID) -> None:
    _check_palette(palette)
    if not isinstance(swatch_id, UUID):
        raise LibraryError("请选择要编辑的色块。")


def _color_name(name: str) -> str:
    return "" if isinstance(name, str) and not name.strip() else palette_name(name)


def _check_group_id(expected_id: UUID | None) -> None:
    if expected_id is not None and not isinstance(expected_id, UUID):
        raise LibraryError("请选择有效的分组。")


def _editable_group(group: str, expected_id: UUID | None) -> str:
    name = palette_name(group)
    if name == UNGROUPED:
        raise LibraryError("不能重命名或解散「未分组」。")
    _check_group_id(expected_id)
    return name


class SavedPaletteService:
    def __init__(self, library: Library, repository: SavedPaletteRepository | None = None) -> None:
        self._library_id = library.id
        self._repository = repository if repository is not None else SQLiteSavedPaletteRepository(library)

    def catalog(self, preferred: UUID | None = None) -> PaletteCatalog:
        return self._repository.catalog(preferred)

    def collect(
        self, asset_id: UUID, colors: tuple[str, ...], target: UUID | NewPalette,
    ) -> CollectionResult:
        if not isinstance(asset_id, UUID) or not 1 <= len(colors) <= MAX_COLORS:
            raise LibraryError("请选择一张有可见主色的图片。")
        if isinstance(target, NewPalette):
            target = _new_palette(target)
        elif not isinstance(target, UUID):
            raise LibraryError("请选择目标调色盘。")
        try:
            values = tuple(normalize_hex(value) for value in colors)
        except ValueError as exc:
            raise LibraryError("主色色值无效。") from exc
        return self._repository.collect(asset_id, values, target)

    def undo(self, batch: UndoBatch) -> PaletteCatalog:
        if batch.library_id != self._library_id or not 1 <= len(batch.swatch_ids) <= MAX_COLORS:
            raise LibraryError("无法撤销此收藏批次。")
        return self._repository.undo(batch)

    def create_group(self, name: str, preferred: UUID | None = None) -> PaletteCatalog:
        return self._repository.create_group(palette_name(name), preferred)

    def rename_group(
        self, group: str, name: str, preferred: UUID | None = None, *, expected_id: UUID | None = None,
    ) -> PaletteCatalog:
        return self._repository.rename_group(
            _editable_group(group, expected_id), palette_name(name), preferred, expected_id=expected_id,
        )

    def dissolve_group(
        self, group: str, preferred: UUID | None = None, *, confirmed: bool = False,
        expected_id: UUID | None = None,
    ) -> PaletteCatalog:
        if confirmed is not True:
            raise LibraryError("解散分组需要明确确认。")
        return self._repository.dissolve_group(
            _editable_group(group, expected_id), preferred, expected_id=expected_id,
        )

    def create_palette(
        self, target: NewPalette, *, expected_group_id: UUID | None = None,
    ) -> PaletteCatalog:
        _check_group_id(expected_group_id)
        return self._repository.create_palette(_new_palette(target), expected_group_id=expected_group_id)

    def update_palette(
        self, palette: PaletteTarget, target: NewPalette, *, expected_group_id: UUID | None = None,
    ) -> PaletteCatalog:
        _check_palette(palette)
        _check_group_id(expected_group_id)
        return self._repository.update_palette(palette, _new_palette(target), expected_group_id=expected_group_id)

    def delete_palette(self, palette: PaletteTarget, *, confirmed: bool = False) -> PaletteCatalog:
        _check_palette(palette)
        if confirmed is not True:
            raise LibraryError("删除调色盘需要明确确认。")
        return self._repository.delete_palette(palette)

    def add_color(self, palette: PaletteTarget, value: str, name: str = "") -> PaletteCatalog:
        _check_palette(palette)
        raw = value.strip() if isinstance(value, str) else ""
        try:
            color = normalize_hex(raw if raw.startswith("#") else "#" + raw)
        except ValueError as exc:
            raise LibraryError("请输入六位 HEX 色值，例如 #FDCE76。") from exc
        swatch = SavedSwatch(uuid4(), color, _color_name(name), None)
        return self._repository.insert_color(palette, swatch, None)

    def rename_color(self, palette: PaletteTarget, swatch_id: UUID, name: str) -> PaletteCatalog:
        _check_swatch(palette, swatch_id)
        return self._repository.rename_color(palette, swatch_id, _color_name(name))

    def move_color(self, palette: PaletteTarget, swatch_id: UUID, index: int) -> PaletteCatalog:
        """Place a swatch at its final, zero-based position."""
        _check_swatch(palette, swatch_id)
        if type(index) is not int or not 0 <= index < palette.count:
            raise LibraryError("请选择有效的色块位置。")
        return self._repository.move_color(palette, swatch_id, index)

    def remove_color(self, palette: PaletteTarget, swatch_id: UUID) -> PaletteCatalog:
        _check_swatch(palette, swatch_id)
        return self._repository.remove_color(palette, swatch_id)

    def restore_color(self, palette: PaletteTarget, swatch: SavedSwatch, index: int) -> PaletteCatalog:
        """Only accept the original placement against the revision following removal."""
        _check_palette(palette)
        if (not isinstance(swatch, SavedSwatch) or swatch.palette_id != palette.id
                or not isinstance(swatch.id, UUID) or type(swatch.revision) is not int
                or swatch.revision != palette.revision - 1 or type(index) is not int
                or not 0 <= index <= palette.count or index != swatch.position):
            raise PaletteChanged("调色盘已变化，无法撤销移除。")
        return self._repository.insert_color(palette, swatch, index)
