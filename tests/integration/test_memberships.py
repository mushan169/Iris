"""Read display paths in a temporary library without changing the original links."""

import sqlite3
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.assets import AssetUnavailableError
from iris.domain.folders import FolderMembership
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.services import AssetService, FolderService, ImportService, LibraryService, TrashService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "多重归类")


@pytest.fixture
def asset_id(library: Library, tmp_path: Path) -> UUID:
    source = tmp_path / "合成图.png"
    with Image.new("RGB", (32, 24), "orchid") as image:
        image.save(source)
    return ImportService(library).import_file(source).operation.asset.id


def test_only_direct_folders_follow_renames_moves_and_removals(
    library: Library, asset_id: UUID,
) -> None:
    folders = FolderService(library)
    people = folders.create("人物")
    light = folders.create("光影")
    first = folders.create("速写", people.id)
    second = folders.create("速写", light.id)
    assert folders.membership_paths(asset_id) == ()
    for folder in (second, first, people):
        folders.add_assets(folder.id, [asset_id])
    assert folders.membership_paths(asset_id) == (
        FolderMembership(people.id, "人物"),
        FolderMembership(first.id, "人物 / 速写"),
        FolderMembership(second.id, "光影 / 速写"),
    )
    folders.remove_assets(people.id, [asset_id])
    folders.rename(people.id, "动态")
    folders.move(people.id, light.id)
    folders.delete(second.id)
    assert folders.membership_paths(asset_id) == (
        FolderMembership(first.id, "光影 / 动态 / 速写"),
    )
    folders.remove_assets(first.id, [asset_id])
    assert folders.membership_paths(asset_id) == ()


def test_trashed_asset_is_unavailable_until_restored(library: Library, asset_id: UUID) -> None:
    folders = FolderService(library)
    trash = TrashService(library)
    folder = folders.create("光影")
    folders.add_assets(folder.id, [asset_id])
    trash.move_to_trash([asset_id])
    with pytest.raises(AssetUnavailableError):
        folders.membership_paths(asset_id)
    # Duplicate import decisions can still inspect the retained IDs in trash.
    assert folders.memberships(asset_id) == (folder.id,)
    trash.restore([asset_id])
    assert folders.membership_paths(asset_id) == (FolderMembership(folder.id, "光影"),)


def test_missing_or_pending_asset_is_not_an_unfiled_image(library: Library, tmp_path: Path) -> None:
    source = tmp_path / "待导入.png"
    with Image.new("RGB", (24, 32)) as image:
        image.save(source)
    pending = AssetService(library).prepare_import(source).operation
    for key in (uuid4(), pending.asset.id):
        with pytest.raises(AssetUnavailableError):
            FolderService(library).membership_paths(key)


def test_corrupt_parent_cycle_raises_instead_of_looping(library: Library, asset_id: UUID) -> None:
    folders = FolderService(library)
    parent = folders.create("人物")
    child = folders.create("速写", parent.id)
    folders.add_assets(child.id, [asset_id])
    with transaction(library.root / "library.db", write=True) as db:
        db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
        db.execute(
            "UPDATE folders SET parent_id = ? WHERE id = ?", (str(child.id), str(parent.id)),
        )
    with pytest.raises(LibraryError, match="循环"):
        folders.membership_paths(asset_id)
