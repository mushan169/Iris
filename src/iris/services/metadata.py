"""Read a selection and apply the requested metadata changes in one transaction."""

from collections.abc import Iterable
from uuid import UUID

from iris.domain.library import Library, LibraryError
from iris.domain.metadata import MetadataPatch, MetadataRepository, MetadataSelection
from iris.infrastructure.database.metadata import SQLiteMetadataRepository


def _selection(asset_ids: Iterable[UUID]) -> tuple[UUID, ...]:
    ids = tuple(dict.fromkeys(asset_ids))
    if not ids or not all(isinstance(key, UUID) for key in ids):
        raise LibraryError("请选择有效的素材。")
    return ids


class MetadataService:
    def __init__(self, library: Library, repository: MetadataRepository | None = None) -> None:
        self._repository = repository if repository is not None else SQLiteMetadataRepository(library)

    def list_tags(self) -> tuple[str, ...]:
        return self._repository.list_tags()

    def read(self, asset_ids: Iterable[UUID]) -> MetadataSelection:
        return self._repository.read(_selection(asset_ids))

    def update(self, asset_ids: Iterable[UUID], patch: MetadataPatch) -> int:
        """Return the number of distinct assets processed, including unchanged values."""
        ids = _selection(asset_ids)
        self._repository.update(ids, patch.validated())
        return len(ids)
