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

    def add_suggested_tags(
        self, asset_id: UUID, names: tuple[str, ...], *, confirmed: bool = False,
    ) -> int:
        """Append only a user's confirmed selection from the controlled vocabulary."""
        from iris.ai.tag_prompts import TAG_NAMES

        if confirmed is not True or not isinstance(asset_id, UUID):
            raise LibraryError("请选择一张素材并确认要添加的标签。")
        selected = MetadataPatch(add_tags=names).validated().add_tags
        if not selected or any(name not in TAG_NAMES for name in selected):
            raise LibraryError("请从建议词表中选择要添加的标签。")
        return self._repository.add_suggested_tags(asset_id, selected)

    def update(self, asset_ids: Iterable[UUID], patch: MetadataPatch) -> int:
        """Return the number of distinct assets processed, including unchanged values."""
        ids = _selection(asset_ids)
        self._repository.update(ids, patch.validated())
        return len(ids)
