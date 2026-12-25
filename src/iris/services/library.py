"""Create and reopen portable Iris libraries."""

from collections.abc import Callable
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

from iris.domain.backup import BackupProgress, BackupTask
from iris.domain.library import Library, LibraryError, LibraryStore, LibraryUpgrade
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
            self._recover(library, on_recovery, on_purge_recovery)
        return library

    @classmethod
    def open_desktop(
        cls, root: str | Path, *, expected_id: UUID | None = None,
        confirmed: LibraryUpgrade | None = None, backup: str | Path | None = None,
        cancel: Event | None = None, on_progress: Callable[[BackupProgress], None] | None = None,
        on_upgraded: Callable[[], None] | None = None,
        on_recovery: Callable[[ImportResult], None] | None = None,
        on_purge_recovery: Callable[[PurgeRecovery], None] | None = None,
    ) -> Library | LibraryUpgrade:
        """Return an upgrade prompt for older databases, without any writes before consent."""
        path = _root_path(root)
        store = LocalLibraryStore(expected_id=expected_id)
        task = BackupTask(cancel, on_progress)
        task.check()
        if confirmed is None:
            if backup is not None:
                raise LibraryError("请先确认升级的素材库。")
            result = store.inspect(path)
            if isinstance(result, LibraryUpgrade):
                return result
            library = result
        else:
            if not isinstance(confirmed, LibraryUpgrade) or confirmed.library.root != path:
                raise LibraryError("素材库路径已变化，请重新打开确认。")
            library = store.upgrade(confirmed, _root_path(backup) if backup is not None else None, task)
            # A later recovery or navigation failure must not prompt for migration again.
            if on_upgraded is not None:
                on_upgraded()
        cls._recover(library, on_recovery, on_purge_recovery)
        return library

    @staticmethod
    def _recover(
        library: Library, on_recovery: Callable[[ImportResult], None] | None,
        on_purge_recovery: Callable[[PurgeRecovery], None] | None,
    ) -> None:
        EmbeddingService(library).recover_interrupted()
        purges = TrashService(library).recover_pending()
        if on_purge_recovery and (purges.finished or purges.retained):
            on_purge_recovery(purges)
        results = ImportService(library).recover_pending()
        if on_recovery is not None:
            for result in results:
                on_recovery(result)
