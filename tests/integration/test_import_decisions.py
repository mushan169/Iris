"""Only synthetic originals in temporary libraries, including crash recovery and restore."""

from pathlib import Path

import pytest
from PIL import Image

from iris.services.imports import DuplicateMatch
from iris.domain.library import Library, LibraryError
from iris.services import (
    AssetService, BackupService, FolderService, ImageService, ImportService, LibraryService,
    MetadataPatch, MetadataService, TrashService,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "参考库")


@pytest.fixture
def source(tmp_path: Path) -> Path:
    source = tmp_path / "海.png"
    with Image.new("RGB", (42, 31), "blue") as image:
        image.save(source)
    return source


@pytest.mark.parametrize("trashed", [False, True])
def test_copy_survives_purge_backup_and_restore(
    library: Library, tmp_path: Path, source: Path, trashed: bool,
) -> None:
    folders = FolderService(library)
    first, second = folders.create("构图"), folders.create("海岸")
    asset = ImportService(library).import_file(source, folder_id=first.id).operation.asset
    MetadataService(library).update([asset.id], MetadataPatch(rating=5, add_tags=("蓝色",)))
    trash = TrashService(library)
    if trashed:
        trash.move_to_trash([asset.id])
    renamed = tmp_path / "风景.png"
    renamed.write_bytes(source.read_bytes())
    service = ImportService(library, resolve_duplicate=lambda *_: "copy")
    result = service.import_file(renamed, folder_id=second.id)
    assert result.status == "imported" and result.assignment == "added"
    other = result.operation.asset
    assert other.id != asset.id and other.image.sha256 == asset.image.sha256
    assert other.image.name == renamed.name and other.image.copy_id == other.id
    assert (library.root / other.image.relative_path).read_bytes() == source.read_bytes()
    assert other.image.relative_path != asset.image.relative_path
    assert MetadataService(library).read([other.id]).tags == ()
    assert folders.memberships(other.id) == (second.id,)
    # A repeat into the second folder selects its existing copy, not the first file.
    repeat = ImportService(library).import_file(source, folder_id=second.id)
    assert repeat.assignment == "existing" and repeat.operation.asset == other
    if not trashed:
        trash.move_to_trash([asset.id])
    backup = BackupService()
    report = backup.create(library, tmp_path / "备份")
    assert report.count == 2 and backup.verify(report.root) == report
    restored = backup.restore(report.root, tmp_path / "恢复")
    reopened = LibraryService().open(restored.root)
    assert TrashService(reopened).delete_permanently([asset.id], confirmed=True) == 1
    assert ImageService(reopened).preview(other.id).width == 42
    assert ImportService(reopened).import_file(source).operation.asset == other
    assert (library.root / asset.image.relative_path).read_bytes() == source.read_bytes()


def test_duplicate_cancel_skip_and_recheck(library: Library, source: Path) -> None:
    folders = FolderService(library)
    old, new = folders.create("旧"), folders.create("新")
    asset = ImportService(library).import_file(source, folder_id=old.id).operation.asset
    skipped = ImportService(library, resolve_duplicate=lambda *_: "skip")
    assert skipped.import_file(source, folder_id=new.id).status == "skipped"
    cancelled = ImportService(library, resolve_duplicate=lambda *_: "cancel")
    report = cancelled.import_paths([source, source], folder_id=new.id)
    assert report.cancelled and len(report.results) == 1
    assert folders.memberships(asset.id) == (old.id,)

    def change(match: DuplicateMatch) -> str:
        assert match.asset == asset and match.incoming == source.name and match.target == new.id
        with Image.new("RGB", (42, 31), "orange") as image:
            image.save(source)
        return "copy"

    assert ImportService(library, resolve_duplicate=change).import_file(source, folder_id=new.id).status == "failed"
    assert AssetService(library).list_assets().total == 1
    assert not AssetService(library).pending_imports()


def test_restore_is_atomic_and_never_restores_a_different_deletion(library: Library, source: Path) -> None:
    folders = FolderService(library)
    old, new = folders.create("旧"), folders.create("新")
    asset = ImportService(library).import_file(source, folder_id=old.id).operation.asset
    trash = TrashService(library)
    trash.move_to_trash([asset.id])

    def stale(*_: object) -> str:
        # Can acquire the operation lock while the dialog is open.
        trash.restore([asset.id])
        return "reuse"

    result = ImportService(library, resolve_duplicate=stale).import_file(source, folder_id=new.id)
    assert result.status == "failed" and folders.memberships(asset.id) == (old.id,)
    trash.move_to_trash([asset.id])
    folders.delete(new.id)
    reuse = ImportService(library, resolve_duplicate=lambda *_: "reuse")
    assert reuse.import_file(source, folder_id=new.id).error == "folder_missing"
    assert AssetService(library).get_asset(asset.id, trashed=True)
    target = folders.create("新")
    result = reuse.import_file(source, folder_id=target.id)
    assert result.status == "restored" and result.operation.asset == asset
    assert set(folders.memberships(asset.id)) == {old.id, target.id}


def test_explicit_copy_recovers_staging_after_interruption(library: Library, source: Path) -> None:
    first = ImportService(library).import_file(source).operation.asset
    folder = FolderService(library).create("副本")
    pending = AssetService(library).reserve_copy(first.image, folder.id)
    (library.root / pending.staged_path).write_bytes(source.read_bytes())
    reopened = LibraryService().open(library.root)
    assert AssetService(reopened).list_assets().total == 2
    assert FolderService(reopened).memberships(pending.asset.id) == (folder.id,)
    assert ImageService(reopened).preview(pending.asset.id).height == 31
    with pytest.raises(LibraryError):
        first.image.stored(first.id, pending.target_path.as_posix())


def test_reassignment_during_prompt_does_not_move_from_a_new_origin(library: Library, source: Path) -> None:
    folders = FolderService(library)
    old, target, changed = [folders.create(name).id for name in ("原图", "导入", "新归类")]
    asset = ImportService(library).import_file(source, folder_id=old).operation.asset

    def refile(match: DuplicateMatch) -> str:
        assert match.origin == old
        folders.move_assets(old, changed, [asset.id])
        return "move"

    result = ImportService(library, resolve_duplicate=refile).import_file(source, folder_id=target)
    assert result.status == "failed" and folders.memberships(asset.id) == (changed,)
