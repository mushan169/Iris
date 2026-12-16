import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.services import AssetService, ImageService, ImportService, LibraryService, TrashService


def test_two_creators_cannot_overwrite_each_other(tmp_path: Path) -> None:
    root = tmp_path / "shared.irislib"
    root.mkdir()
    start = Barrier(2)

    def attempt(name: str) -> Library | None:
        start.wait(timeout=5)
        try:
            return LibraryService().create(root, name)
        except LibraryError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ["first", "second"]))
    assert results.count(None) == 1
    assert LibraryService().open(root) in results


def test_failed_write_rolls_back_only_owned_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "retry.irislib"
    root.mkdir()
    marker = root / "assets" / "keep.txt"

    def interrupt_write(fd: int) -> None:
        marker.write_bytes(b"keep")
        raise OSError("simulated write failure")

    monkeypatch.setattr(os, "fsync", interrupt_write)
    with pytest.raises(LibraryError):
        LibraryService().create(root)
    assert marker.read_bytes() == b"keep"
    assert set(root.iterdir()) == {marker.parent}


def test_retry_after_manifest_collision_preserves_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "collision.irislib"
    manifest = root / "library.json"

    def create_foreign_manifest(fd: int) -> None:
        manifest.write_bytes(b"other writer")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", create_foreign_manifest)
        with pytest.raises(LibraryError):
            LibraryService().create(root)
    with pytest.raises(LibraryError):
        LibraryService().create(root)
    assert list(root.iterdir()) == [manifest]
    assert manifest.read_bytes() == b"other writer"


def test_reject_parent_traversal_before_creating_directories(tmp_path: Path) -> None:
    with pytest.raises(LibraryError):
        LibraryService().create(tmp_path / "nested" / ".." / "outside.irislib")
    assert not any(tmp_path.iterdir())


def test_open_missing_path_never_creates_a_library(tmp_path: Path) -> None:
    root = tmp_path / "missing.irislib"
    with pytest.raises(LibraryError):
        LibraryService().open(root)
    assert not root.exists()


def test_reject_database_shared_with_an_external_path(tmp_path: Path) -> None:
    root = tmp_path / "linked.irislib"
    LibraryService().create(root)
    outside = tmp_path / "another.db"
    try:
        outside.hardlink_to(root / "library.db")
    except PermissionError:
        pytest.skip("Hard links are disabled in the temporary directory")
    with pytest.raises(LibraryError):
        LibraryService().open(root)


def _link_directory(source: Path, link: Path) -> None:
    if os.name == "nt":
        # NTFS junctions work without Windows' optional symlink privilege.
        import _winapi

        try:
            _winapi.CreateJunction(str(source), str(link))
        except PermissionError:
            pytest.skip("Windows denied junction creation in the temporary directory")
    else:
        link.symlink_to(source, target_is_directory=True)


def test_reject_linked_parent_during_creation(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    link = tmp_path / "alias"
    _link_directory(outside, link)
    with pytest.raises(LibraryError):
        LibraryService().create(link / "new.irislib")
    assert not any(outside.iterdir())


def test_reject_redirected_thumbnail_directory(tmp_path: Path) -> None:
    root = tmp_path / "linked.irislib"
    LibraryService().create(root)
    thumbnails = root / "thumbnails"
    original = thumbnails.rename(tmp_path / "outside")
    _link_directory(original, thumbnails)
    with pytest.raises(LibraryError):
        LibraryService().open(root)
    assert (original / "small").is_dir()


def test_reject_linked_asset_subdirectory(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "redirect.irislib")
    source = tmp_path / "test.png"
    Image.new("RGB", (4, 5)).save(source)
    service = AssetService(library)
    pending = service.prepare_import(source).operation
    original = library.root / pending.target_path
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / original.name).write_bytes(source.read_bytes())
    _link_directory(outside, original.parent)
    with pytest.raises(LibraryError):
        service.complete_import(pending.id)
    assert service.get_asset(pending.asset.id) is None


@pytest.mark.parametrize("redirect", ["staging", "target"])
def test_import_never_writes_through_linked_directory(tmp_path: Path, redirect: str) -> None:
    library = LibraryService().create(tmp_path / "guard.irislib")
    source = tmp_path / "reference.png"
    Image.new("RGB", (8, 5)).save(source)
    outside = tmp_path / "outside"
    outside.mkdir()
    if redirect == "staging":
        directory = library.root / "staging"
        directory.rename(tmp_path / "saved")
    else:
        directory = library.root / AssetService.inspect(source).relative_path.parent
    _link_directory(outside, directory)
    result = ImportService(library).import_file(source)
    assert result.status == "failed"
    assert not any(outside.iterdir())


def test_purge_rejects_redirected_hash_directory(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "guard.irislib")
    source = tmp_path / "reference.png"
    Image.new("RGB", (8, 5)).save(source)
    asset = ImportService(library).import_file(source).operation.asset
    trash = TrashService(library)
    trash.move_to_trash([asset.id])
    target = library.root / asset.image.relative_path
    outside = target.parent.rename(tmp_path / "outside")
    _link_directory(outside, target.parent)
    with pytest.raises(LibraryError):
        trash.delete_permanently([asset.id], confirmed=True)
    assert (outside / target.name).read_bytes() == source.read_bytes()


def test_cache_rejects_redirected_hash_directory(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "安全.irislib")
    source = tmp_path / "sample.png"
    Image.new("RGB", (8, 9)).save(source)
    result = ImportService(library).import_file(source)
    assert result.operation
    asset = result.operation.asset
    outside = tmp_path / "outside"
    outside.mkdir()
    _link_directory(outside, library.root / "thumbnails" / "small" / asset.image.sha256[:2])
    with pytest.raises(LibraryError):
        ImageService(library).thumbnail(asset.id)
    assert not any(outside.iterdir())


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_reject_unfinished_database_without_touching_it(tmp_path: Path, suffix: str) -> None:
    library = LibraryService().create(tmp_path / "pending.irislib")
    sidecar = library.root / ("library.db" + suffix)
    sidecar.write_bytes(b"pending")
    with pytest.raises(LibraryError):
        LibraryService().open(library.root)
    assert sidecar.read_bytes() == b"pending"
