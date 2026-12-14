"""Create and reopen portable Iris libraries."""

from pathlib import Path
from uuid import uuid4

from iris.domain.library import Library, LibraryError, LibraryStore
from iris.infrastructure.storage.library import LocalLibraryStore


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

    def create(self, root: str | Path, name: str | None = None) -> Library:
        """Create a new library in an empty or missing directory."""
        path = _root_path(root)
        if name is None:
            name = path.stem if path.suffix.lower() == ".irislib" else path.name
        library = Library(root=path, id=uuid4(), name=name)
        self._store.create(library)
        return library

    def open(self, root: str | Path) -> Library:
        """Verify an existing library without holding an open database handle."""
        return self._store.load(_root_path(root))
