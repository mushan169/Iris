"""Shared transaction and identity checks for an open Iris library."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import check_identity, transaction
from iris.infrastructure.storage.library import library_access


class LibraryRepository:
    def __init__(self, library: Library) -> None:
        self.library = library

    @contextmanager
    def _connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        root = self.library.root
        try:
            with library_access(root) as library:
                if library.id != self.library.id:
                    raise LibraryError("素材库已被替换，请重新打开。")
                with transaction(root / "library.db", write=write) as db:
                    check_identity(db, self.library.id)
                    db.row_factory = sqlite3.Row
                    yield db
        except (OSError, sqlite3.Error, ValueError) as exc:
            raise LibraryError("无法访问素材库或读取记录。") from exc
