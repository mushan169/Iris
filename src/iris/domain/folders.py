"""Virtual folders are library metadata, independent of paths on disk."""

from dataclasses import dataclass
from typing import Protocol
from unicodedata import normalize
from uuid import UUID

from iris.domain.library import LibraryError


class MissingFolderError(LibraryError):
    """The selected folder no longer exists in this library."""


@dataclass(frozen=True, slots=True)
class Folder:
    id: UUID
    parent_id: UUID | None
    name: str
    asset_count: int = 0


def folder_name(name: str) -> str:
    if not isinstance(name, str) or not name.strip() or any(ord(c) < 32 for c in name):
        raise LibraryError("请输入非空文件夹名称，且不要包含控制字符。")
    return normalize("NFC", name.strip())


class FolderRepository(Protocol):
    def list_folders(self) -> tuple[Folder, ...]: ...

    def create(self, name: str, parent_id: UUID | None) -> Folder: ...

    def rename(self, folder_id: UUID, name: str) -> None: ...

    def move(self, folder_id: UUID, parent_id: UUID | None) -> None: ...

    def delete(self, folder_id: UUID) -> None: ...

    def change_assets(self, folder_id: UUID, asset_ids: tuple[UUID, ...], *, add: bool) -> int: ...
