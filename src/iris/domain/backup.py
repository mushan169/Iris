"""Contracts for portable snapshots of a library's core data."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Protocol
from uuid import UUID

from iris.domain.library import Library, LibraryError


class BackupCancelled(LibraryError):
    def __init__(self) -> None:
        super().__init__("操作已取消。")


@dataclass(frozen=True, slots=True)
class BackupReport:
    root: Path
    library_id: UUID
    name: str
    count: int
    total_bytes: int
    schema_version: int


@dataclass(frozen=True, slots=True)
class BackupProgress:
    stage: str
    completed: int
    total: int


@dataclass(frozen=True, slots=True)
class BackupTask:
    cancel: Event | None
    on_progress: Callable[[BackupProgress], None] | None

    def check(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise BackupCancelled()

    def progress(self, stage: str, completed: int = 0, total: int = 0) -> None:
        self.check()
        if self.on_progress:
            self.on_progress(BackupProgress(stage, completed, total))
            self.check()


class BackupStore(Protocol):
    def create(self, library: Library, destination: Path, task: BackupTask) -> BackupReport: ...

    def read(self, source: Path, destination: Path | None, task: BackupTask) -> BackupReport: ...
