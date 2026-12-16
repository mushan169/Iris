"""Exercise the reversible and irreversible paths using disposable Iris libraries."""

import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError
from iris.domain.trash import PurgeRecovery
from iris.infrastructure.database.library import transaction
from iris.infrastructure.database.trash import SQLiteTrashRepository
from iris.infrastructure.storage.library import import_access
from iris.services import (
    AssetQuery, AssetService, FolderService, ImageService, ImportService, LibraryService,
    MetadataPatch, MetadataService, TrashService,
)


def _import(library: Library, name: str, color: str = "orange") -> Asset:
    source = library.root.parent / name
    Image.new("RGB", (64, 48), color).save(source)
    result = ImportService(library).import_file(source)
    assert result.status == "imported" and result.operation
    return result.operation.asset


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "绘画.irislib")


def test_trash_hides_everywhere_and_restore_preserves_identity_and_links(library: Library) -> None:
    asset = _import(library, "海面.png")
    source = library.root.parent / asset.image.name
    original = source.read_bytes()
    ids = [asset.id]
    folders = FolderService(library)
    for name in ("色彩", "光影"):
        folders.add_assets(folders.create(name).id, ids)
    metadata = MetadataService(library)
    metadata.update(ids, MetadataPatch(
        rating=4, author="甲", source_url="作品集", note="海上日落", add_tags=("暖光",),
    ))
    before = metadata.read(ids)
    query = AssetQuery(text="日落", tag="暖光", rating=4)
    assets = AssetService(library)
    assert assets.list_assets(query=query).items == (asset,)
    assert TrashService(library).move_to_trash(ids * 2) == 1
    assert assets.get_asset(asset.id) is None
    assert assets.find_by_sha256(asset.image.sha256) is None
    assert assets.list_assets(query=query).total == assets.list_assets().total == 0
    for folder in folders.list_folders():
        assert folder.asset_count == assets.list_assets(folder_id=folder.id).total == 0
        with pytest.raises(LibraryError):
            folders.remove_assets(folder.id, ids)
    with pytest.raises(LibraryError):
        metadata.update(ids, MetadataPatch(author="乙"))
    with pytest.raises(LibraryError):
        metadata.read(ids)
    with pytest.raises(LibraryError):
        ImageService(library).preview(asset.id)
    assert ImportService(library).import_file(source).error == "in_trash"
    trash_page = assets.list_assets(trashed=True, query=query)
    assert trash_page.total == 1 and trash_page.items[0].deleted_at is not None
    assert ImageService(library, trashed=True).preview(asset.id).width == 64
    assert (library.root / asset.image.relative_path).read_bytes() == source.read_bytes() == original

    moved = LibraryService().open(library.root.rename(library.root.with_name("移动后")))
    assert AssetService(moved).list_assets(trashed=True) == trash_page
    assert TrashService(moved).restore(ids) == 1
    assert AssetService(moved).list_assets(query=query).items == (asset,)
    assert MetadataService(moved).read(ids) == before
    assert [f.asset_count for f in FolderService(moved).list_folders()] == [1, 1]
    assert ImportService(moved).import_file(source).status == "duplicate"


def test_batch_refuses_invalid_pending_active_and_stale_selections(library: Library) -> None:
    asset = _import(library, "一.png")
    other = _import(library, "二.png", "pink")
    assets, trash = AssetService(library), TrashService(library)
    source = library.root.parent / "pending.png"
    Image.new("RGB", (23, 22)).save(source)
    pending = assets.prepare_import(source).operation.asset
    for ids in ([], [asset.id, uuid4()], [asset.id, pending.id]):
        with pytest.raises(LibraryError):
            trash.move_to_trash(ids)
    assert assets.list_assets().total == 2
    trash.move_to_trash([asset.id])
    with pytest.raises(LibraryError):
        trash.delete_permanently([asset.id, other.id], confirmed=True)
    with pytest.raises(LibraryError):
        trash.restore([asset.id, other.id])
    previous = assets.list_assets(trashed=True).items
    trash.restore([asset.id])
    trash.move_to_trash([asset.id])
    with pytest.raises(LibraryError, match="重新确认"):
        trash.delete_permanently([asset.id], confirmed=True, expected=previous)
    assert (library.root / asset.image.relative_path).is_file()


def test_purge_requires_confirmation_and_removes_only_its_own_files(library: Library) -> None:
    asset = _import(library, "素材.png")
    other = _import(library, "保留.png", "purple")
    source = library.root.parent / asset.image.name
    original = source.read_bytes()
    ids = [asset.id, other.id]
    folders = FolderService(library)
    folders.add_assets(folders.create("颜色").id, ids)
    MetadataService(library).update(ids, MetadataPatch(add_tags=("暖色",)))
    ImageService(library).thumbnail(asset.id)
    ImageService(library).thumbnail(asset.id, "medium")
    small, medium = [library.root / "thumbnails" / size / asset.image.sha256[:2]
                     / f"{asset.image.sha256}.png" for size in ("small", "medium")]
    small.write_bytes(b"unknown")
    trash = TrashService(library)
    trash.move_to_trash(ids[:1])
    for value in (False, 1, "yes", None):
        with pytest.raises(LibraryError, match="明确确认"):
            trash.delete_permanently(ids[:1], confirmed=value)
    assert (library.root / asset.image.relative_path).read_bytes() == original
    assert trash.delete_permanently(ids[:1], confirmed=True) == 1
    assert not (library.root / asset.image.relative_path).exists()
    assert source.read_bytes() == original
    assert not medium.exists() and small.read_bytes() == b"unknown"
    with transaction(library.root / "library.db", write=False) as db:
        for table in ("asset_folders", "asset_tags", "file_operations"):
            assert db.execute(f"SELECT asset_id FROM {table}").fetchall() == [(str(other.id),)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert AssetService(library).list_assets().items == (other,)
    assert MetadataService(library).read([other.id]).tags == ("暖色",)
    result = ImportService(library).import_file(source)
    assert result.status == "imported" and result.operation.asset.id != asset.id


@pytest.mark.parametrize("change", ["changed", "missing", "hardlink", "path"])
def test_preflight_rejects_unsafe_batch_before_touching_first_asset(
    library: Library, change: str
) -> None:
    first = _import(library, "一.png")
    second = _import(library, "二.png", "black")
    ids = [first.id, second.id]
    trash = TrashService(library)
    trash.move_to_trash(ids)
    target = library.root / second.image.relative_path
    outside = library.root.parent / second.image.name
    source = outside.read_bytes()
    if change == "changed":
        target.write_bytes(b"X" * len(source))
    elif change == "missing":
        target.rename(target.with_suffix(".missing"))
    elif change == "hardlink":
        (library.root.parent / "link.png").hardlink_to(target)
    else:
        with transaction(library.root / "library.db", write=True) as db:
            db.execute("UPDATE assets SET relative_path = ? WHERE id = ?", ("../二.png", str(second.id)))
    with pytest.raises(LibraryError):
        trash.restore(ids)
    with pytest.raises(LibraryError):
        trash.delete_permanently(ids, confirmed=True)
    assert AssetService(library).list_assets().total == 0
    assert (library.root / first.image.relative_path).exists()
    assert outside.read_bytes() == source
    assert SQLiteTrashRepository(library).pending_purges() == ()


@pytest.mark.parametrize("after_unlink", [False, True])
def test_process_exit_at_original_unlink_is_reconciled_once(
    library: Library, after_unlink: bool
) -> None:
    asset = _import(library, "原图.png")
    TrashService(library).move_to_trash([asset.id])
    script = """
import os, sys
from uuid import UUID
from iris.services import LibraryService, TrashService, trash
library = LibraryService().open(sys.argv[1])
unlink = trash.remove_original
def crash(*args):
    if sys.argv[3] == "True":
        unlink(*args)
    os._exit(73)
trash.remove_original = crash
TrashService(library).delete_permanently([UUID(sys.argv[2])], confirmed=True)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(library.root), str(asset.id), str(after_unlink)],
        timeout=20, check=False,
    )
    assert result.returncode == 73
    repo = SQLiteTrashRepository(library)
    assert len(repo.pending_purges()) == 1
    with pytest.raises(LibraryError):
        TrashService(library).restore([asset.id])
    with import_access(library):
        LibraryService().open(library.root)
        assert len(repo.pending_purges()) == 1
    reports = []
    for _ in range(2):
        LibraryService().open(library.root, on_purge_recovery=reports.append)
    assert reports == [PurgeRecovery(1, 0) if after_unlink else PurgeRecovery(0, 1)]
    assert repo.pending_purges() == ()
    assert (library.root / asset.image.relative_path).exists() is not after_unlink
    assert AssetService(library).list_assets(trashed=True).total == int(not after_unlink)
    if not after_unlink:
        assert TrashService(library).restore([asset.id]) == 1


def test_replaced_original_stops_batch_and_reopen_never_retries_unlink(
    library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _import(library, "一.png")
    last = _import(library, "二.png", "green")
    ids = [first.id, last.id]
    trash = TrashService(library)
    trash.move_to_trash(ids)
    target = library.root / last.image.relative_path
    record = SQLiteTrashRepository.record_purge

    def replace_after_preflight(repo: SQLiteTrashRepository, asset: Asset) -> None:
        record(repo, asset)
        if asset.id == last.id:
            target.rename(target.with_suffix(".saved"))
            target.write_bytes(b"X" * asset.image.byte_size)

    monkeypatch.setattr(SQLiteTrashRepository, "record_purge", replace_after_preflight)
    with pytest.raises(LibraryError, match="已完成 1 张"):
        trash.delete_permanently(ids, confirmed=True)
    assert not (library.root / first.image.relative_path).exists()
    reports = []
    LibraryService().open(library.root, on_purge_recovery=reports.append)
    assert reports == [PurgeRecovery(retained=1)]
    assert target.read_bytes() == b"X" * last.image.byte_size
    assert AssetService(library).list_assets(trashed=True).total == 1


def test_recovery_preserves_journal_if_parent_directory_disappears(library: Library) -> None:
    asset = _import(library, "山.png")
    trash = TrashService(library)
    trash.move_to_trash([asset.id])
    repo = SQLiteTrashRepository(library)
    repo.record_purge(repo.trashed_assets((asset.id,))[0])
    parent = (library.root / asset.image.relative_path).parent
    saved = parent.rename(parent.with_name("saved"))
    with pytest.raises(LibraryError, match="原图目录缺失"):
        LibraryService().open(library.root)
    assert len(repo.pending_purges()) == 1
    saved.rename(parent)
    LibraryService().open(library.root)
    assert trash.restore([asset.id]) == 1
