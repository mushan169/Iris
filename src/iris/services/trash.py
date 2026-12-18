"""Reversible trash and explicitly confirmed, journaled permanent deletion."""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from uuid import UUID

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError
from iris.domain.trash import PurgeRecovery, TrashRepository
from iris.infrastructure.database.trash import SQLiteTrashRepository
from iris.infrastructure.storage.library import LibraryBusyError, import_access
from iris.infrastructure.storage.trash import original_present, remove_original, verify_original
from iris.infrastructure.thumbnails.cache import discard_thumbnails
from iris.services.assets import AssetService


def _selection(ids: Iterable[UUID]) -> tuple[UUID, ...]:
    selected = tuple(dict.fromkeys(ids))
    if not selected or not all(isinstance(key, UUID) for key in selected):
        raise LibraryError("请选择有效的素材。")
    return selected


class TrashService:
    def __init__(self, library: Library, repository: TrashRepository | None = None) -> None:
        self._library = library
        self._repository = repository if repository is not None else SQLiteTrashRepository(library)

    @contextmanager
    def _access(self, *, wait: bool = True) -> Iterator[None]:
        try:
            with import_access(self._library, wait=wait):
                yield
        except OSError as exc:
            raise LibraryError("无法访问回收站，请检查素材库目录和权限。") from exc

    def move_to_trash(self, asset_ids: Iterable[UUID]) -> int:
        ids = _selection(asset_ids)
        with self._access():
            self._repository.move_to_trash(ids)
        return len(ids)

    def move_duplicate(self, selected: Asset, keep: Asset, *, confirmed: bool = False) -> None:
        """Recheck both displayed originals under the import/trash lock before moving one."""
        if confirmed is not True or selected.id == keep.id:
            raise LibraryError("请确认要移入回收站的图片和保留的另一张图片。")
        with self._access():
            assets = AssetService(self._library).get_assets((selected.id, keep.id))
            if assets != (selected, keep):
                raise LibraryError("候选素材已变化，请重新扫描。")
            for asset in assets:
                verify_original(self._library, asset)
            self._repository.move_to_trash((selected.id,))

    def restore(self, asset_ids: Iterable[UUID]) -> int:
        ids = _selection(asset_ids)
        with self._access():
            assets = self._repository.trashed_assets(ids)
            for asset in assets:
                verify_original(self._library, asset)
            self._repository.restore(assets)
        return len(ids)

    def delete_permanently(
        self, asset_ids: Iterable[UUID], *, confirmed: bool = False,
        expected: tuple[Asset, ...] | None = None,
    ) -> int:
        if confirmed is not True:
            raise LibraryError("永久删除必须明确确认。")
        ids = _selection(asset_ids)
        with self._access():
            assets = self._repository.trashed_assets(ids)
            if expected is not None and assets != expected:
                raise LibraryError("回收站内容已变化，请刷新并重新确认。")
            # Preflight the whole selection before the first irreversible change.
            verified = [verify_original(self._library, asset) for asset in assets]
            for count, (asset, info) in enumerate(zip(assets, verified, strict=True)):
                try:
                    self._repository.record_purge(asset)
                    remove_original(self._library, asset, info)
                    self._repository.resolve_purge(asset, removed=True)
                except (LibraryError, OSError) as exc:
                    raise LibraryError(
                        f"永久删除中断，已完成 {count} 张。请重新打开素材库核对其余素材。"
                    ) from exc
                discard_thumbnails(self._library, asset.image)
        return len(ids)

    def recover_pending(self) -> PurgeRecovery:
        """Never unlink an original on open. Retained entries require fresh consent."""
        finished = retained = 0
        try:
            with self._access(wait=False):
                for asset in self._repository.pending_purges():
                    present = original_present(self._library, asset)
                    self._repository.resolve_purge(asset, removed=not present)
                    if present:
                        retained += 1
                    else:
                        finished += 1
                        discard_thumbnails(self._library, asset.image)
        except LibraryBusyError:
            # An active importer or purge owns the operation lock.
            pass
        return PurgeRecovery(finished, retained)
