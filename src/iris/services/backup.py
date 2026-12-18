"""Create, validate or restore a portable snapshot without switching libraries."""

from collections.abc import Callable
from pathlib import Path
from threading import Event

from iris.domain.backup import (
    BackupCancelled, BackupProgress, BackupReport, BackupStore, BackupTask,
)
from iris.domain.library import Library
from iris.infrastructure.storage.backup import LocalBackupStore
from iris.services.library import _root_path

__all__ = ["BackupCancelled", "BackupProgress", "BackupReport", "BackupService"]


class BackupService:
    def __init__(self, store: BackupStore | None = None) -> None:
        self._store = store if store is not None else LocalBackupStore()

    def create(
        self, library: Library, destination: str | Path, *, cancel: Event | None = None,
        on_progress: Callable[[BackupProgress], None] | None = None,
    ) -> BackupReport:
        return self._store.create(library, _root_path(destination), BackupTask(cancel, on_progress))

    def verify(
        self, source: str | Path, *, cancel: Event | None = None,
        on_progress: Callable[[BackupProgress], None] | None = None,
    ) -> BackupReport:
        return self._store.read(_root_path(source), None, BackupTask(cancel, on_progress))

    def restore(
        self, source: str | Path, destination: str | Path, *, cancel: Event | None = None,
        on_progress: Callable[[BackupProgress], None] | None = None,
    ) -> BackupReport:
        return self._store.read(
            _root_path(source), _root_path(destination), BackupTask(cancel, on_progress)
        )
