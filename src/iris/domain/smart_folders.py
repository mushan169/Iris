"""Saved filters refer to a direct virtual folder by its immutable ID, if any."""

from dataclasses import dataclass, replace
from typing import Protocol
from unicodedata import category
from uuid import UUID

from iris.domain.assets import AssetQuery
from iris.domain.folders import folder_name
from iris.domain.library import LibraryError


def check_revision(revision: int) -> None:
    if type(revision) is not int or not 1 <= revision < 2**63:
        raise LibraryError("智能文件夹版本无效，请刷新。")


@dataclass(frozen=True, slots=True)
class SmartFolder:
    id: UUID
    name: str
    query: AssetQuery
    folder_id: UUID | None
    revision: int
    available: bool = True

    def validated(self) -> "SmartFolder":
        check_revision(self.revision)
        if not isinstance(self.id, UUID) or (
            self.folder_id is not None and not isinstance(self.folder_id, UUID)
        ):
            raise LibraryError("请选择有效的文件夹。")
        name = folder_name(self.name)
        if any(category(c) in ("Cc", "Cs") for c in self.name):
            raise LibraryError("智能文件夹名称含有无效字符。")
        if not isinstance(self.query, AssetQuery) or (not self.query.active and self.folder_id is None):
            raise LibraryError("请先设置筛选条件或选择一个普通文件夹。")
        if self.query.color_ranges:
            raise LibraryError("智能文件夹暂不支持保存多色筛选条件。")
        for value in (self.query.text, self.query.tag):
            if value and any(category(c) == "Cs" for c in value):
                raise LibraryError("筛选条件含有无效字符。")
        # The desktop's current browsing scope is not part of the saved rule.
        return replace(self, name=name, query=replace(self.query, include_subfolders=False))


class SmartFolderRepository(Protocol):
    def list_folders(self) -> tuple[SmartFolder, ...]: ...

    def get(self, folder_id: UUID) -> SmartFolder: ...

    def create(self, smart: SmartFolder) -> SmartFolder: ...

    def update(self, smart: SmartFolder) -> SmartFolder: ...

    def delete(self, smart_id: UUID, revision: int) -> None: ...
