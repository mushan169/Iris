"""Copy and publish originals without replacing existing files."""

import hashlib
import os
import stat
from collections.abc import Iterable
from pathlib import Path
from threading import Event

from iris.domain.assets import ImageInfo, ImportOperation
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.library import (
    check_asset_file,
    check_directory_path,
    library_access,
    undo_creation,
)

COPY_BLOCK_SIZE = 1024 * 1024


class ImportFileError(LibraryError):
    """A file error that can safely end the pending operation."""


def _skip_directory(path: Path, root: Path) -> bool:
    return (
        path == root
        or path.is_symlink()
        or path.is_junction()
        or path.suffix.lower() in {".irislib", ".library"}
        or (path / "library.json").is_file()
    )


def collect_sources(
    paths: Iterable[str | Path], library: Library, cancel: Event
) -> list[Path]:
    """Snapshot the batch before writing, pruning nested libraries and links."""
    files: list[Path] = []

    def record_error(error: OSError) -> None:
        if error.filename:
            files.append(Path(error.filename))

    for value in paths:
        if cancel.is_set():
            break
        path = Path(value).absolute()
        try:
            if not str(value).strip() or not path.is_dir():
                files.append(path)
                continue
            if _skip_directory(path, library.root):
                continue
            for directory, dirs, names in path.walk(on_error=record_error):
                if cancel.is_set():
                    break
                dirs[:] = sorted(
                    d for d in dirs if not _skip_directory(directory / d, library.root)
                )
                files.extend(directory / name for name in sorted(names))
        except (OSError, ValueError):
            files.append(path)
    return files


def _matches(path: Path, expected: ImageInfo) -> bool:
    with path.open("rb") as stream:
        if os.fstat(stream.fileno()).st_size != expected.byte_size:
            return False
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected.sha256


def _paths(library: Library, operation: ImportOperation) -> tuple[Path, Path]:
    with library_access(library.root) as current:
        if current.id != library.id:
            raise LibraryError("素材库已被替换，请重新打开。")
        target = library.root / operation.target_path
        check_directory_path(target.parent)
        return library.root / operation.staged_path, target


def stage_original(
    library: Library, operation: ImportOperation, source: Path, cancel: Event
) -> None:
    """Only clean up the partial file created by this copy attempt."""
    staged, target = _paths(library, operation)
    if os.path.lexists(target):
        return
    digest = hashlib.sha256()
    created = None
    try:
        with source.open("rb") as reader, staged.open("xb") as writer:
            created = os.fstat(writer.fileno())
            while block := reader.read(COPY_BLOCK_SIZE):
                if cancel.is_set():
                    raise ImportFileError("cancelled")
                if writer.tell() + len(block) > operation.asset.image.byte_size:
                    raise ImportFileError("source_changed")
                writer.write(block)
                digest.update(block)
            writer.flush()
            os.fsync(writer.fileno())
        if digest.hexdigest() != operation.asset.image.sha256:
            raise ImportFileError("source_changed")
        if cancel.is_set():
            raise ImportFileError("cancelled")
    except (OSError, LibraryError):
        if created is not None:
            check_directory_path(staged.parent)
            undo_creation(staged, created)
        raise


def _publish(staged: Path, target: Path) -> None:
    # Windows rename is no-replace. On POSIX, link creates the target atomically
    # and fails if another file already occupies the destination.
    if os.name == "nt":
        staged.rename(target)
    else:
        original = staged.lstat()
        os.link(staged, target, follow_symlinks=False)
        undo_creation(staged, original)


def _finish_interrupted_link(staged: Path, target: Path, image: ImageInfo) -> None:
    """Handle a POSIX interruption between link creation and unlinking staging."""
    if os.name == "nt" or not os.path.lexists(staged):
        return
    original = target.lstat()
    if (
        stat.S_ISREG(original.st_mode)
        and original.st_nlink == 2
        and os.path.samestat(staged.lstat(), original)
        and _matches(target, image)
    ):
        undo_creation(staged, original)


def publish_original(library: Library, operation: ImportOperation) -> None:
    """Reconcile a staged or already published file with the import journal."""
    staged, target = _paths(library, operation)
    image = operation.asset.image
    if os.path.lexists(target):
        _finish_interrupted_link(staged, target, image)
        check_asset_file(target)
        if not _matches(target, image):
            raise ImportFileError("target_conflict")
        if os.path.lexists(staged):
            info = staged.lstat()
            if stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and _matches(staged, image):
                undo_creation(staged, info)
        return
    if not os.path.lexists(staged):
        raise ImportFileError("missing_payload")
    check_asset_file(staged)
    if not _matches(staged, image):
        raise ImportFileError("staged_mismatch")
    target.parent.mkdir(exist_ok=True)
    check_directory_path(target.parent)
    _publish(staged, target)
