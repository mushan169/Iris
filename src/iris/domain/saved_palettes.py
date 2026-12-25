"""Personal palettes are durable user data, independent of image analysis."""

from dataclasses import dataclass, field
from typing import Protocol
from unicodedata import category, normalize
from uuid import UUID

from iris.domain.library import LibraryError

UNGROUPED = "未分组"


class PaletteChanged(LibraryError):
    """A target or an undo batch has gone stale."""


def palette_name(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(category(c) in ("Cc", "Cs") for c in value):
        raise LibraryError("请输入有效的名称，不能留空或包含控制字符。")
    return normalize("NFC", value.strip())


@dataclass(frozen=True, slots=True)
class NewPalette:
    name: str
    group: str = UNGROUPED


@dataclass(frozen=True, slots=True)
class PaletteTarget:
    id: UUID
    group: str
    name: str
    revision: int
    count: int = 0
    preview: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return f"{self.group} / {self.name}"


@dataclass(frozen=True, slots=True)
class SavedSwatch:
    id: UUID
    hex: str
    name: str
    asset_id: UUID | None
    # Live source state and the placement used for undo are not part of a color's identity.
    source_name: str = field(default="", compare=False)
    source_trashed: bool = field(default=False, compare=False)
    palette_id: UUID | None = field(default=None, compare=False)
    revision: int = field(default=0, compare=False)
    position: int = field(default=-1, compare=False)


@dataclass(frozen=True, slots=True)
class PaletteCatalog:
    """Read just the current palette's colors alongside the destination list."""

    targets: tuple[PaletteTarget, ...] = ()
    current: PaletteTarget | None = None
    swatches: tuple[SavedSwatch, ...] = ()
    groups: tuple[str, ...] = (UNGROUPED,)
    group_ids: tuple[tuple[str, UUID], ...] = ()

    def group_id(self, group_name: str) -> UUID | None:
        """Resolve a user-defined group in this snapshot, including empty groups."""
        key = normalize("NFC", group_name.strip()).casefold()
        return next((uid for name, uid in self.group_ids if name.casefold() == key), None)

    def suggest(self, stem: str, group: str) -> str:
        group_key = normalize("NFC", group.strip()).casefold()
        taken = {p.name.casefold() for p in self.targets if p.group.casefold() == group_key}
        base = normalize("NFC", stem.strip()) or "新调色盘"
        name = base
        number = 1
        while name.casefold() in taken:
            number += 1
            name = f"{base} ({number})"
        return name


@dataclass(frozen=True, slots=True)
class UndoBatch:
    library_id: UUID
    palette_id: UUID
    revision: int
    swatch_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class CollectionResult:
    catalog: PaletteCatalog
    added: int
    skipped: int
    undo: UndoBatch | None


class SavedPaletteRepository(Protocol):
    def catalog(self, preferred: UUID | None) -> PaletteCatalog: ...

    def collect(
        self, asset_id: UUID, colors: tuple[str, ...], target: UUID | NewPalette,
    ) -> CollectionResult: ...

    def undo(self, batch: UndoBatch) -> PaletteCatalog: ...

    def create_group(self, name: str, preferred: UUID | None) -> PaletteCatalog: ...

    def rename_group(
        self, group: str, name: str, preferred: UUID | None, *, expected_id: UUID | None = None,
    ) -> PaletteCatalog: ...

    def dissolve_group(
        self, group: str, preferred: UUID | None, *, expected_id: UUID | None = None,
    ) -> PaletteCatalog: ...

    def create_palette(
        self, target: NewPalette, *, expected_group_id: UUID | None = None,
    ) -> PaletteCatalog: ...

    def update_palette(
        self, palette: PaletteTarget, target: NewPalette, *, expected_group_id: UUID | None = None,
    ) -> PaletteCatalog: ...

    def delete_palette(self, palette: PaletteTarget) -> PaletteCatalog: ...

    def insert_color(
        self, palette: PaletteTarget, swatch: SavedSwatch, index: int | None,
    ) -> PaletteCatalog: ...

    def rename_color(self, palette: PaletteTarget, swatch_id: UUID, name: str) -> PaletteCatalog: ...

    def move_color(self, palette: PaletteTarget, swatch_id: UUID, index: int) -> PaletteCatalog: ...

    def remove_color(self, palette: PaletteTarget, swatch_id: UUID) -> PaletteCatalog: ...
