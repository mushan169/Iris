"""Cancellable local imports and reconciliation of unfinished operations."""

from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Event
from typing import Literal
from uuid import UUID

from iris.domain.assets import ImportOperation, InvalidImageError, TrashedAssetError
from iris.domain.folders import MissingFolderError
from iris.domain.library import Library, LibraryError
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


@dataclass(frozen=True, slots=True)
class ImportResult:
    source: Path | None
    status: Literal["imported", "duplicate", "in_progress", "failed", "cancelled", "recovered", "unassigned"]
    operation: ImportOperation | None = None
    error: str | None = None
    assignment: Literal["added", "existing", "unassigned"] | None = None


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
    def __init__(self, library: Library) -> None:
        self._library = library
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

    def import_file(
        self, source: str | Path, *, folder_id: UUID | None = None, cancel: Event | None = None,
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
                reservation = self._assets.prepare_import(path, folder_id=folder_id)
                operation = reservation.operation
                if reservation.status == "duplicate" and folder_id is not None:
                    if stop.is_set():
                        return ImportResult(path, "cancelled")
                    return self._reuse(path, operation, folder_id)
                if reservation.status != "reserved":
                    return ImportResult(path, reservation.status, operation)
                if stop.is_set():
                    return self._fail(path, operation, "cancelled")
                try:
                    stage_original(self._library, operation, path, stop)
                except ImportFileError as exc:
                    return self._fail(path, operation, str(exc))
                except (OSError, LibraryError):
                    return self._fail(path, operation, "copy_failed")
                return self._publish(path, operation)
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

    def import_paths(
        self,
        paths: Iterable[str | Path] | str | Path,
        *,
        folder_id: UUID | None = None,
        on_progress: Callable[[ImportProgress], None] | None = None,
        cancel: Event | None = None,
    ) -> ImportReport:
        """Import files and directories in order, reporting each processed file."""
        stop = cancel if cancel is not None else Event()
        inputs = [paths] if isinstance(paths, (str, Path)) else paths
        sources = collect_sources(inputs, self._library, stop)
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
