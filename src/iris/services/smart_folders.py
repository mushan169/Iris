"""Save search criteria and evaluate them against the current library contents."""

from uuid import UUID, uuid4

from iris.domain.assets import AssetOrder, AssetPage, AssetQuery
from iris.domain.library import Library, LibraryError
from iris.domain.smart_folders import SmartFolder, SmartFolderRepository, check_revision
from iris.infrastructure.database.smart_folders import SQLiteSmartFolderRepository
from iris.services.assets import AssetService

__all__ = ["SmartFolder", "SmartFolderService"]


class SmartFolderService:
    def __init__(self, library: Library, repository: SmartFolderRepository | None = None) -> None:
        self._repository = repository if repository is not None else SQLiteSmartFolderRepository(library)
        self._assets = AssetService(library)

    def list_folders(self) -> tuple[SmartFolder, ...]:
        return self._repository.list_folders()

    def get(self, folder_id: UUID) -> SmartFolder:
        if not isinstance(folder_id, UUID):
            raise LibraryError("请选择一个智能文件夹。")
        return self._repository.get(folder_id)

    def create(self, name: str, query: AssetQuery, *, folder_id: UUID | None = None) -> SmartFolder:
        smart = SmartFolder(uuid4(), name, query, folder_id, revision=1)
        return self._repository.create(smart.validated())

    def update(self, smart: SmartFolder) -> SmartFolder:
        """Apply a name or filter change to the revision the user edited."""
        if not isinstance(smart, SmartFolder):
            raise LibraryError("请选择一个智能文件夹。")
        return self._repository.update(smart.validated())

    def delete(self, smart_id: UUID, *, revision: int, confirmed: bool = False) -> None:
        if confirmed is not True or not isinstance(smart_id, UUID):
            raise LibraryError("请确认删除所选智能文件夹。")
        check_revision(revision)
        self._repository.delete(smart_id, revision)

    def list_assets(
        self, smart_id: UUID, *, offset: int = 0, limit: int = 96, order: AssetOrder = "newest",
    ) -> AssetPage:
        smart = self.get(smart_id)
        if not smart.available:
            raise LibraryError("关联的普通文件夹已删除，请重新设置筛选范围。")
        return self._assets.list_assets(
            folder_id=smart.folder_id, query=smart.query, offset=offset, limit=limit, order=order,
        )
