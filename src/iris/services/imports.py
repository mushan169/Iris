"""Cancellable local imports and reconciliation of unfinished operations."""

from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event
from typing import Literal
from uuid import UUID

from iris.domain.assets import Asset, ImportCredit, ImportOperation, InvalidImageError, TrashedAssetError
from iris.domain.folders import MissingFolderError
from iris.domain.library import Library, LibraryError
from iris.domain.trash import TrashRepository
from iris.infrastructure.database.trash import SQLiteTrashRepository
from iris.infrastructure.storage.imports import (
    ImportFileError,
    collect_sources,
    publish_original,
    stage_original,
)
from iris.infrastructure.storage.library import LibraryBusyError, import_access
from iris.services.assets import AssetService
from iris.services.folders import FolderService

_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="iris-import")


type DuplicateChoice = Literal["reuse", "move", "copy", "skip", "cancel"]


@dataclass(frozen=True, slots=True)
class DuplicateMatch:
    asset: Asset
    incoming: str
    target: UUID | None
    memberships: tuple[UUID, ...]

    @property
    def origin(self) -> UUID | None:
        if self.target and len(self.memberships) == 1 and self.memberships[0] != self.target:
            return self.memberships[0]
        return None


type DuplicateResolver = Callable[[DuplicateMatch], DuplicateChoice]


@dataclass(frozen=True, slots=True)
class ImportResult:
    source: Path | None
    status: Literal[
        "imported", "duplicate", "in_progress", "failed", "cancelled",
        "recovered", "unassigned", "skipped", "restored",
    ]
    operation: ImportOperation | None = None
    error: str | None = None
    assignment: Literal["added", "existing", "unassigned"] | None = None
    credit: Literal["saved", "preserved", "failed"] | None = None


@dataclass(frozen=True, slots=True)
class ImportProgress:
    processed: int
    total: int
    result: ImportResult


@dataclass(frozen=True, slots=True)
class ImportReport:
    results: tuple[ImportResult, ...]
    total: int
    cancelled: bool
    folder_id: UUID | None = None


class ImportService:
    def __init__(self, library: Library, *, resolve_duplicate: DuplicateResolver | None = None) -> None:
        self._resolve_duplicate = resolve_duplicate
        self._library = library
        self._trash: TrashRepository = SQLiteTrashRepository(library)
        self._assets = AssetService(library)

    def _fail(
        self, source: Path | None, operation: ImportOperation, code: str
    ) -> ImportResult:
        try:
            failed = self._assets.fail_import(operation.id, code)
        except LibraryError:
            return ImportResult(source, "failed", operation, "recovery_pending")
        status = "cancelled" if code == "cancelled" else "failed"
        return ImportResult(source, status, failed, code)

    def _publish(self, source: Path | None, operation: ImportOperation) -> ImportResult:
        try:
            publish_original(self._library, operation)
            done = self._assets.complete_import(operation.id)
        except ImportFileError as exc:
            return self._fail(source, operation, str(exc))
        except (OSError, LibraryError):
            # A complete file may already exist. Keep the pending journal entry
            # so reopening the library can finish the database commit.
            return ImportResult(source, "failed", operation, "recovery_pending")
        status = "recovered" if source is None else "imported"
        if done.folder_id is not None:
            return ImportResult(source, status, done, "folder_missing", "unassigned")
        return ImportResult(source, status, done, assignment="added" if operation.folder_id else None)

    def recover_pending(self) -> tuple[ImportResult, ...]:
        """Reconcile only recorded operations. Leave live importers in charge."""
        try:
            with import_access(self._library, wait=False):
                unresolved = self._assets.unassigned_imports()
                pending = self._assets.pending_imports()
                return tuple(
                    ImportResult(None, "unassigned", item, "folder_missing", "unassigned")
                    for item in unresolved
                ) + tuple(self._publish(None, operation) for operation in pending)
        except LibraryBusyError:
            return ()
        except OSError as exc:
            raise LibraryError("无法检查素材库中断的导入任务。") from exc

    def _reuse(self, path: Path, operation: ImportOperation, folder_id: UUID) -> ImportResult:
        # The duplicate's original has passed verification. Only the link needs a write.
        try:
            added = FolderService(self._library).add_assets(folder_id, (operation.asset.id,))
        except MissingFolderError:
            return ImportResult(path, "duplicate", operation, "folder_missing", "unassigned")
        except LibraryError:
            return ImportResult(path, "duplicate", operation, "assignment_failed", "unassigned")
        return ImportResult(
            path, "duplicate", replace(operation, folder_id=None),
            assignment="added" if added else "existing",
        )

    def _transfer(self, path: Path, operation: ImportOperation, stop: Event) -> ImportResult:
        if stop.is_set():
            return self._fail(path, operation, "cancelled")
        try:
            stage_original(self._library, operation, path, stop)
        except ImportFileError as exc:
            return self._fail(path, operation, str(exc))
        except (OSError, LibraryError):
            return self._fail(path, operation, "copy_failed")
        return self._publish(path, operation)

    def _decide(
        self, path: Path, operation: ImportOperation, folder_id: UUID | None, stop: Event,
        credit: ImportCredit,
    ) -> ImportResult:
        # Never hold the library lock or a transaction while waiting for a person.
        assert self._resolve_duplicate is not None
        folders = FolderService(self._library)
        incoming = credit.named(operation.asset.image).name if credit.name else path.name
        match = DuplicateMatch(operation.asset, incoming, folder_id, folders.memberships(operation.asset.id))
        choice = self._resolve_duplicate(match)
        if choice == "cancel" or stop.is_set():
            stop.set()
            return ImportResult(path, "cancelled")
        if choice == "skip":
            return ImportResult(path, "skipped", operation)
        if choice not in ("reuse", "move", "copy"):
            raise ValueError("无效的重复导入选项。")
        origin = match.origin if choice == "move" else None
        if choice == "move" and origin is None:
            return ImportResult(path, "failed", error="assignment_failed")
        with import_access(self._library):
            if stop.is_set():
                return ImportResult(path, "cancelled")
            if path.is_symlink() or path.resolve().is_relative_to(self._library.root):
                return ImportResult(path, "failed", error="invalid_source")
            confirmed = self._assets.confirm_duplicate(
                path, operation, folder_id, copy=choice == "copy", credit=credit,
            )
            if choice == "copy":
                return self._transfer(path, confirmed, stop)
            if stop.is_set():
                return ImportResult(path, "cancelled")
            if confirmed.asset.deleted_at:
                added = self._trash.restore((confirmed.asset,), folder_id, source_id=origin)
                restored = replace(confirmed, asset=replace(confirmed.asset, deleted_at=None),
                                   folder_id=None if folder_id else confirmed.folder_id)
                assignment = ("added" if added else "existing") if folder_id else None
                return ImportResult(path, "restored", restored, assignment=assignment)
            if folder_id and origin:
                moved = folders.move_assets(origin, folder_id, (confirmed.asset.id,))
                return ImportResult(path, "duplicate", replace(confirmed, folder_id=None),
                                    assignment="added" if moved else "existing")
            if folder_id:
                return self._reuse(path, confirmed, folder_id)
            return ImportResult(path, "duplicate", confirmed)

    def import_file(
        self, source: str | Path, *, folder_id: UUID | None = None, cancel: Event | None = None,
        credit: ImportCredit = ImportCredit(),
    ) -> ImportResult:
        path = Path(source).absolute()
        stop = cancel if cancel is not None else Event()
        if stop.is_set():
            return ImportResult(path, "cancelled")
        try:
            if (
                path.is_symlink()
                or not path.is_file()
                or path.resolve().is_relative_to(self._library.root)
            ):
                return ImportResult(path, "failed", error="invalid_source")
        except (ValueError, OSError, RuntimeError):
            return ImportResult(path, "failed", error="invalid_source")
        try:
            with import_access(self._library):
                if stop.is_set():
                    return ImportResult(path, "cancelled")
                if self._resolve_duplicate or credit != ImportCredit():
                    reservation = self._assets.prepare_import(
                        path, folder_id=folder_id, include_trash=self._resolve_duplicate is not None,
                        credit=credit,
                    )
                else:
                    reservation = self._assets.prepare_import(path, folder_id=folder_id)
                operation = reservation.operation
                if reservation.status == "reserved":
                    return self._transfer(path, operation, stop)
                if stop.is_set():
                    return ImportResult(path, "cancelled")
                if reservation.status == "in_progress":
                    return ImportResult(path, "in_progress", operation)
                if not self._resolve_duplicate:
                    if folder_id:
                        return self._reuse(path, operation, folder_id)
                    return ImportResult(path, "duplicate", operation)
            return self._decide(path, operation, folder_id, stop, credit)
        except InvalidImageError:
            return ImportResult(path, "failed", error="invalid_image")
        except TrashedAssetError:
            return ImportResult(path, "failed", error="in_trash")
        except MissingFolderError:
            return ImportResult(path, "failed", error="folder_missing")
        except LibraryBusyError:
            return ImportResult(path, "failed", error="library_busy")
        except (OSError, LibraryError):
            return ImportResult(path, "failed", error="library_error")

    def duplicate_asset(self, asset_id: UUID, folder_id: UUID | None = None) -> ImportResult:
        """Create an independent original using the same staging and recovery journal."""
        with import_access(self._library):
            asset = self._assets.get_asset(asset_id)
            if not asset:
                raise LibraryError("素材已变化，请刷新后重试。")
            source, = self._assets.original_paths((asset_id,))
            name = Path(asset.image.name)
            image = replace(asset.image, name=f"{name.stem} - 副本{name.suffix}")
            operation = self._assets.reserve_copy(image, folder_id)
            return self._transfer(source, operation, Event())

    def import_paths(
        self,
        paths: Iterable[str | Path] | str | Path,
        *,
        folder_id: UUID | None = None,
        on_progress: Callable[[ImportProgress], None] | None = None,
        cancel: Event | None = None,
        files_only: bool = False,
    ) -> ImportReport:
        """Import in order. File-only targets never expand a directory into a batch."""
        stop = cancel if cancel is not None else Event()
        inputs = [paths] if isinstance(paths, (str, Path)) else paths
        sources = [Path(value) for value in inputs] if files_only else collect_sources(inputs, self._library, stop)
        results: list[ImportResult] = []
        for source in sources:
            if stop.is_set():
                break
            result = self.import_file(source, folder_id=folder_id, cancel=stop)
            results.append(result)
            if on_progress is not None:
                on_progress(ImportProgress(len(results), len(sources), result))
        cancelled = stop.is_set() and (
            not results or len(results) < len(sources) or results[-1].status == "cancelled"
        )
        return ImportReport(tuple(results), len(sources), cancelled, folder_id)

    def submit(
        self,
        paths: Iterable[str | Path] | str | Path,
        *,
        folder_id: UUID | None = None,
        on_progress: Callable[[ImportProgress], None] | None = None,
        cancel: Event | None = None,
    ) -> Future[ImportReport]:
        """Run the batch off the caller's thread. Progress also runs on the worker."""
        return _workers.submit(
            self.import_paths, paths, folder_id=folder_id, on_progress=on_progress, cancel=cancel,
        )
