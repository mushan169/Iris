"""Cancellable local imports and reconciliation of unfinished operations."""

from collections.abc import Callable, Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Literal

from iris.domain.assets import ImportOperation, InvalidImageError, TrashedAssetError
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.imports import (
    ImportFileError,
    collect_sources,
    publish_original,
    stage_original,
)
from iris.infrastructure.storage.library import LibraryBusyError, import_access
from iris.services.assets import AssetService

_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="iris-import")


@dataclass(frozen=True, slots=True)
class ImportResult:
    source: Path | None
    status: Literal["imported", "duplicate", "in_progress", "failed", "cancelled", "recovered"]
    operation: ImportOperation | None = None
    error: str | None = None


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
        return ImportResult(source, "recovered" if source is None else "imported", done)

    def recover_pending(self) -> tuple[ImportResult, ...]:
        """Reconcile only recorded operations. Leave live importers in charge."""
        try:
            with import_access(self._library, wait=False):
                pending = self._assets.pending_imports()
                return tuple(self._publish(None, operation) for operation in pending)
        except LibraryBusyError:
            return ()
        except OSError as exc:
            raise LibraryError("无法检查素材库中断的导入任务。") from exc

    def import_file(self, source: str | Path, *, cancel: Event | None = None) -> ImportResult:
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
                reservation = self._assets.prepare_import(path)
                operation = reservation.operation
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
        except LibraryBusyError:
            return ImportResult(path, "failed", error="library_busy")
        except (OSError, LibraryError):
            return ImportResult(path, "failed", error="library_error")

    def import_paths(
        self,
        paths: Iterable[str | Path] | str | Path,
        *,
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
            result = self.import_file(source, cancel=stop)
            results.append(result)
            if on_progress is not None:
                on_progress(ImportProgress(len(results), len(sources), result))
        cancelled = stop.is_set() and (
            not results or len(results) < len(sources) or results[-1].status == "cancelled"
        )
        return ImportReport(tuple(results), len(sources), cancelled)

    def submit(
        self,
        paths: Iterable[str | Path] | str | Path,
        *,
        on_progress: Callable[[ImportProgress], None] | None = None,
        cancel: Event | None = None,
    ) -> Future[ImportReport]:
        """Run the batch off the caller's thread. Progress also runs on the worker."""
        return _workers.submit(self.import_paths, paths, on_progress=on_progress, cancel=cancel)
