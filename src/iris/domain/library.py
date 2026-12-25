"""Library identity and the persistence contract used by the application."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID

FORMAT_VERSION = 1


class LibraryError(Exception):
    """The library could not be created or verified safely."""


class UnsupportedVersionError(LibraryError):
    """The library or database requires a different format reader."""


@dataclass(frozen=True, slots=True)
class Library:
    root: Path
    id: UUID
    name: str
    format_version: int = FORMAT_VERSION

    def __post_init__(self) -> None:
        if type(self.format_version) is not int:
            raise LibraryError("素材库格式版本必须为整数。")
        if self.format_version != FORMAT_VERSION:
            raise UnsupportedVersionError(f"不支持素材库格式版本 {self.format_version}。")
        if not isinstance(self.name, str) or not self.name.strip() or "\x00" in self.name:
            raise LibraryError("素材库名称无效。")


@dataclass(frozen=True, slots=True)
class LibraryUpgrade:
    """Identity and version span presented before changing a local library."""

    library: Library
    source_version: int
    target_version: int
    can_backup: bool = True


class LibraryStore(Protocol):
    def create(self, library: Library) -> None: ...

    def load(self, root: Path) -> Library: ...
