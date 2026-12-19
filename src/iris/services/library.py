"""Create and reopen portable Iris libraries."""

from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

from iris.domain.library import Library, LibraryError, LibraryStore
from iris.domain.trash import PurgeRecovery
from iris.infrastructure.storage.library import LocalLibraryStore
from iris.services.embeddings import EmbeddingService
from iris.services.imports import ImportResult, ImportService
from iris.services.trash import TrashService


def _root_path(root: str | Path) -> Path:
    if not str(root).strip():
        raise LibraryError("请选择素材库目录。")
    path = Path(root)
    if ".." in path.parts or (path.anchor and not path.is_absolute()):
        raise LibraryError("素材库路径含有上级目录或不完整的根路径。")
    return path.absolute()


class LibraryService:
    def __init__(self, store: LibraryStore | None = None) -> None:
        self._store = store if store is not None else LocalLibraryStore()

    @classmethod
    def for_reopen(cls, expected_id: UUID) -> "LibraryService":
        """Only reopen the previously selected local library at this path."""
        return cls(LocalLibraryStore(expected_id=expected_id))

    def create(self, root: str | Path, name: str | None = None) -> Library:
        """Create a new library in an empty or missing directory."""
        path = _root_path(root)
        if name is None:
            name = path.stem if path.suffix.lower() == ".irislib" else path.name
        library = Library(root=path, id=uuid4(), name=name)
        self._store.create(library)
        return library

    def open(
        self, root: str | Path, *, on_recovery: Callable[[ImportResult], None] | None = None,
        on_purge_recovery: Callable[[PurgeRecovery], None] | None = None,
    ) -> Library:
        """Verify the library and reconcile unfinished local file operations."""
        library = self._store.load(_root_path(root))
        if isinstance(self._store, LocalLibraryStore):
            EmbeddingService(library).recover_interrupted()
            purges = TrashService(library).recover_pending()
            if on_purge_recovery and (purges.finished or purges.retained):
                on_purge_recovery(purges)
            results = ImportService(library).recover_pending()
            if on_recovery is not None:
                for result in results:
                    on_recovery(result)
        return library
