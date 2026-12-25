"""Manage the folder tree and direct membership of imported assets."""

from collections.abc import Iterable
from uuid import UUID

from iris.domain.folders import Folder, FolderMembership, FolderRepository, folder_name
from iris.domain.library import Library
from iris.infrastructure.database.folders import SQLiteFolderRepository


class FolderService:
    def __init__(self, library: Library, repository: FolderRepository | None = None) -> None:
        self._repository = repository if repository is not None else SQLiteFolderRepository(library)

    def list_folders(self) -> tuple[Folder, ...]:
        """Return parents before children, with direct and distinct subtree counts."""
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

    def memberships(self, asset_id: UUID) -> tuple[UUID, ...]:
        return self._repository.memberships(asset_id)

    def membership_paths(self, asset_id: UUID) -> tuple[FolderMembership, ...]:
        """List a visible asset's direct folders by their full display paths."""
        return self._repository.membership_paths(asset_id)

    def move_assets(self, source_id: UUID | None, target_id: UUID, asset_ids: Iterable[UUID]) -> int:
        """Move only the current link, keeping unrelated intentional memberships."""
        return self._repository.change_assets(
            target_id, tuple(dict.fromkeys(asset_ids)), action="move", source_id=source_id,
        )

    def add_assets(self, folder_id: UUID, asset_ids: Iterable[UUID]) -> int:
        return self._repository.change_assets(folder_id, tuple(dict.fromkeys(asset_ids)), action="add")

    def remove_assets(self, folder_id: UUID, asset_ids: Iterable[UUID]) -> int:
        return self._repository.change_assets(folder_id, tuple(dict.fromkeys(asset_ids)), action="remove")
