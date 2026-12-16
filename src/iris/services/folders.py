"""Manage the folder tree and direct membership of imported assets."""

from collections.abc import Iterable
from uuid import UUID

from iris.domain.folders import Folder, FolderRepository, folder_name
from iris.domain.library import Library
from iris.infrastructure.database.folders import SQLiteFolderRepository


class FolderService:
    def __init__(self, library: Library, repository: FolderRepository | None = None) -> None:
        self._repository = repository if repository is not None else SQLiteFolderRepository(library)

    def list_folders(self) -> tuple[Folder, ...]:
        """Return parents before children, with counts excluding descendants."""
        return self._repository.list_folders()

    def create(self, name: str, parent_id: UUID | None = None) -> Folder:
        return self._repository.create(folder_name(name), parent_id)

    def rename(self, folder_id: UUID, name: str) -> None:
        self._repository.rename(folder_id, folder_name(name))

    def move(self, folder_id: UUID, parent_id: UUID | None) -> None:
        self._repository.move(folder_id, parent_id)

    def delete(self, folder_id: UUID) -> None:
        """Remove a leaf folder and its links, preserving all assets."""
        self._repository.delete(folder_id)

    def add_assets(self, folder_id: UUID, asset_ids: Iterable[UUID]) -> int:
        return self._repository.change_assets(folder_id, tuple(dict.fromkeys(asset_ids)), add=True)

    def remove_assets(self, folder_id: UUID, asset_ids: Iterable[UUID]) -> int:
        return self._repository.change_assets(folder_id, tuple(dict.fromkeys(asset_ids)), add=False)
