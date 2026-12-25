"""Validate import candidates and publish only verified local originals."""

import re
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

from iris.domain.assets import (
    Asset, AssetOrder, AssetPage, AssetQuery, AssetRepository, ImageInfo, ImportCredit, ImportOperation,
    ImportReservation, TrashedAssetError,
)
from iris.domain.colors import ColorRange, validate_color_ranges
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.assets import SQLiteAssetRepository
from iris.infrastructure.storage.images import inspect_image
from iris.infrastructure.storage.library import check_asset_file
from iris.infrastructure.storage.trash import verify_original


class AssetService:
    def __init__(self, library: Library, repository: AssetRepository | None = None) -> None:
        self._library = library
        self._repository = repository if repository is not None else SQLiteAssetRepository(library)

    @staticmethod
    def inspect(source: str | Path) -> ImageInfo:
        return inspect_image(Path(source))

    def prepare_import(
        self, source: str | Path, *, folder_id: UUID | None = None, include_trash: bool = False,
        credit: ImportCredit = ImportCredit(),
    ) -> ImportReservation:
        """Reserve one import per digest, without copying or modifying the source."""
        image = credit.named(self.inspect(source))
        result = self._repository.reserve(image, folder_id, credit=credit)
        if result.status == "duplicate":
            if result.operation.asset.deleted_at and not include_trash:
                raise TrashedAssetError("相同图片已在回收站，请先恢复。")
            self._verify_original(result.operation)
        return result

    def confirm_duplicate(
        self, source: Path, expected: ImportOperation, folder_id: UUID | None, *, copy: bool,
        credit: ImportCredit = ImportCredit(),
    ) -> ImportOperation:
        """Recheck both sides after a prompt, while holding the import lock again."""
        image = credit.named(self.inspect(source))
        if image.sha256 != expected.asset.image.sha256 or self.get_operation(expected.id) != expected:
            raise LibraryError("重复项已变化，请重新导入。")
        if copy:
            return self.reserve_copy(image, folder_id, credit=credit)
        self._verify_original(expected)
        return expected

    def reserve_copy(
        self, image: ImageInfo, folder_id: UUID | None, *, credit: ImportCredit = ImportCredit(),
    ) -> ImportOperation:
        return self._repository.reserve(replace(image, copy_id=uuid4()), folder_id, credit=credit).operation

    def _verify_original(self, operation: ImportOperation) -> None:
        target = self._library.root / operation.target_path
        try:
            check_asset_file(target)
        except OSError as exc:
            raise LibraryError("素材库中的原图缺失或不可读。") from exc
        expected = operation.asset.image
        actual = inspect_image(target)
        if replace(actual, name=expected.name, copy_id=expected.copy_id) != expected:
            raise LibraryError("库内原图与登记的图片不一致。")

    def complete_import(self, operation_id: UUID) -> ImportOperation:
        """Validate the final file outside the database write transaction."""
        operation = self.get_operation(operation_id)
        if operation.state == "failed":
            raise LibraryError("已失败的导入操作无法完成，请重新登记。")
        self._verify_original(operation)
        return self._repository.finish(operation, None)

    def fail_import(self, operation_id: UUID, error: str) -> ImportOperation:
        """Keep a short error code in the journal, avoiding source paths."""
        if not re.fullmatch("[a-z][a-z0-9_]{0,63}", error):
            raise LibraryError("请输入仅含小写字母、数字和下划线的错误代码。")
        return self._repository.finish(self.get_operation(operation_id), error)

    def get_operation(self, operation_id: UUID) -> ImportOperation:
        return self._repository.get_operation(operation_id)

    def pending_imports(self) -> list[ImportOperation]:
        return self._repository.pending_imports()

    def unassigned_imports(self) -> list[ImportOperation]:
        return self._repository.unassigned_imports()

    def get_asset(self, asset_id: UUID, *, trashed: bool = False) -> Asset | None:
        return self._repository.get_asset(asset_id, trashed=trashed)

    def get_assets(
        self, ids: tuple[UUID, ...], *, color_ranges: tuple[ColorRange, ...] = (),
    ) -> tuple[Asset, ...]:
        """Resolve a ranked page, omitting hidden assets and stale color matches."""
        if len(ids) > 500 or any(not isinstance(key, UUID) for key in ids):
            raise ValueError("每页最多读取 500 个有效素材标识。")
        validate_color_ranges(color_ranges)
        if color_ranges:
            return self._repository.get_assets(ids, color_ranges=color_ranges)
        return self._repository.get_assets(ids)

    def list_assets(
        self, *, order: AssetOrder = "newest", offset: int = 0, limit: int = 96,
        folder_id: UUID | None = None, query: AssetQuery = AssetQuery(), trashed: bool = False,
    ) -> AssetPage:
        """Read a page and the visible count from the same snapshot."""
        return self._repository.list_assets(order, offset, limit, folder_id, query, trashed=trashed)

    def rename(self, asset_id: UUID, name: str) -> None:
        """Change the display name, never the source or the storage path."""
        name = name.strip()
        if not name or name in {".", ".."} or any(c in '/\\:*?"<>|' or ord(c) < 32 for c in name):
            raise LibraryError("请输入有效文件名，不能包含路径或特殊字符。")
        self._repository.rename(asset_id, name)

    def original_paths(self, ids: tuple[UUID, ...]) -> tuple[Path, ...]:
        """Resolve verified library copies for an explicit desktop shell action."""
        paths = []
        for offset in range(0, len(ids), 500):
            batch = ids[offset:offset + 500]
            assets = self.get_assets(batch)
            if len(assets) != len(batch):
                raise LibraryError("部分素材不可用，请刷新后重试。")
            for asset in assets:
                verify_original(self._library, asset)
                paths.append(self._library.root / asset.image.relative_path)
        return tuple(paths)

    def find_by_sha256(self, sha256: str) -> Asset | None:
        return self._repository.find_by_sha256(sha256)
