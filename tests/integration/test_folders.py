import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.services import AssetService, FolderService, ImportService, LibraryService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "参考图.irislib")


@pytest.fixture
def assets(library: Library, tmp_path: Path) -> tuple[Asset, ...]:
    sources = tmp_path / "测试图"
    sources.mkdir()
    for i, name in enumerate(["a", "b", "c"]):
        Image.new("RGB", (i + 10, 24), "orange").save(sources / f"{name}.png")
    ImportService(library).import_paths(sources)
    page = AssetService(library).list_assets(order="name")
    assert page.total == 3
    return page.items


@pytest.mark.parametrize("name", ["", "   ", " \u3000", "a\x00b", "a\nb"])
def test_invalid_name_rejected(library: Library, name: str) -> None:
    service = FolderService(library)
    with pytest.raises(LibraryError):
        service.create(name)
    assert service.list_folders() == ()


def test_normalized_names_unique_within_each_parent(library: Library) -> None:
    service = FolderService(library)
    root = service.create("  ÉTUDES ")
    assert root.name == "ÉTUDES"
    with pytest.raises(LibraryError, match="同名"):
        service.create("E\u0301tudes")
    child = service.create("études", root.id)
    other = service.create("other", root.id)
    with pytest.raises(LibraryError, match="同名"):
        service.rename(other.id, "Études")
    with pytest.raises(LibraryError, match="同名"):
        service.move(child.id, None)
    service.rename(root.id, "人物")
    service.move(child.id, None)
    assert [(f.name, f.parent_id) for f in service.list_folders()] == [
        ("études", None), ("人物", None), ("other", root.id)
    ]


def test_move_checks_all_ancestors_and_preserves_subtree(library: Library) -> None:
    service = FolderService(library)
    people = service.create("人物")
    pose = service.create("动态", people.id)
    run = service.create("奔跑", pose.id)
    light = service.create("光影")
    before = service.list_folders()
    for target in [people.id, pose.id, run.id]:
        with pytest.raises(LibraryError, match="自身或其子文件夹"):
            service.move(people.id, target)
    with pytest.raises(LibraryError, match="子文件夹"):
        service.delete(people.id)
    with pytest.raises(LibraryError, match="不存在"):
        service.move(people.id, uuid4())
    with pytest.raises(LibraryError, match="不存在"):
        service.create("失效上级", uuid4())
    assert service.list_folders() == before
    service.move(pose.id, light.id)
    service.delete(people.id)
    assert [(f.id, f.parent_id) for f in service.list_folders()] == [
        (light.id, None), (pose.id, light.id), (run.id, pose.id)
    ]


def test_concurrent_opposite_moves_do_not_create_cycle(library: Library) -> None:
    service = FolderService(library)
    first = service.create("人物")
    second = service.create("光影")
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [
            pool.submit(service.move, first.id, second.id),
            pool.submit(service.move, second.id, first.id),
        ]
    errors = [job.exception() for job in attempts if job.exception()]
    assert len(errors) == 1 and "自身或其子文件夹" in str(errors[0])
    parent, child = service.list_folders()
    assert parent.parent_id is None and child.parent_id == parent.id


def test_block_bulk_cycle_and_reject_existing_cycle_on_open(library: Library) -> None:
    first, second = str(uuid4()), str(uuid4())
    sql = (
        "INSERT INTO folders(id, parent_id, name, name_key) VALUES "
        "(?, ?, 'a', 'a'), (?, ?, 'b', 'b')"
    )
    params = (first, second, second, first)
    with transaction(library.root / "library.db", write=True) as db:
        with pytest.raises(sqlite3.IntegrityError, match="folder cycle"):
            db.execute(sql, params)
        # Simulate external corruption. A cycle can satisfy every foreign key.
        db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
        db.execute(sql, params)
    with pytest.raises(LibraryError, match="循环"):
        LibraryService().open(library.root)


def test_direct_membership_paging_move_delete_and_originals(
    library: Library, assets: tuple[Asset, ...], tmp_path: Path
) -> None:
    service = FolderService(library)
    parent = service.create("人物")
    child = service.create("动态", parent.id)
    light = service.create("光影")
    a, b, c = assets
    assert service.add_assets(child.id, [c.id, a.id, a.id]) == 2
    assert service.add_assets(child.id, [a.id]) == 0
    assert service.add_assets(light.id, [a.id, b.id]) == 2
    assert service.remove_assets(light.id, [b.id, c.id]) == 1
    assert service.remove_assets(light.id, [b.id]) == 0

    moved = LibraryService().open(library.root.rename(tmp_path / "迁移后"))
    service = FolderService(moved)
    query = AssetService(moved)
    counts = {f.id: f.asset_count for f in service.list_folders()}
    assert counts == {parent.id: 0, child.id: 2, light.id: 1}
    assert query.list_assets(folder_id=parent.id).total == 0
    first = query.list_assets(folder_id=child.id, order="name", limit=1)
    second = query.list_assets(folder_id=child.id, order="name", limit=1, offset=1)
    assert first.total == second.total == 2 and first.items + second.items == (a, c)
    service.delete(child.id)
    assert query.list_assets(folder_id=light.id).items == (a,)
    assert query.list_assets(order="name").items == assets
    with transaction(moved.root / "library.db", write=False) as db:
        assert db.execute("SELECT count(*) FROM asset_folders").fetchone() == (1,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    for asset in assets:
        source = tmp_path / "测试图" / asset.image.name
        assert (moved.root / asset.image.relative_path).read_bytes() == source.read_bytes()


def test_batch_rejects_pending_failed_or_unknown_and_rolls_back(
    library: Library, assets: tuple[Asset, ...], tmp_path: Path
) -> None:
    service = FolderService(library)
    query = AssetService(library)
    folder = service.create("光影")
    source = tmp_path / "待办.png"
    Image.new("RGB", (48, 48)).save(source)
    pending = query.prepare_import(source).operation
    with pytest.raises(LibraryError):
        service.add_assets(folder.id, [assets[0].id, pending.asset.id])
    assert query.list_assets(folder_id=folder.id).total == 0
    query.fail_import(pending.id, "copy_failed")
    with pytest.raises(LibraryError):
        service.add_assets(folder.id, [pending.asset.id])
    with pytest.raises(LibraryError):
        service.add_assets(uuid4(), [assets[0].id])
    service.add_assets(folder.id, [assets[0].id])
    with pytest.raises(LibraryError):
        service.remove_assets(folder.id, [assets[0].id, uuid4()])
    assert query.list_assets(folder_id=folder.id).items == (assets[0],)


def test_move_selected_links_or_roll_back(library: Library, assets: tuple[Asset, ...]) -> None:
    folders = FolderService(library)
    a, b, c = [folders.create(name).id for name in ("早", "中", "晚")]
    x, y, z = [asset.id for asset in assets]
    assert folders.move_assets(None, a, [x, y]) == 2
    assert folders.move_assets(None, b, [x, x]) == 1
    assert folders.memberships(x) == (b,)
    assert folders.move_assets(b, b, [x]) == 0
    folders.add_assets(c, [x])
    with pytest.raises(LibraryError, match="多重归类"):
        folders.move_assets(None, a, [z, x])
    assert not folders.memberships(z)
    with pytest.raises(LibraryError, match="原文件夹"):
        folders.move_assets(b, a, [x, y])
    assert set(folders.memberships(x)) == {b, c}
    assert folders.move_assets(b, a, [x]) == 1
    assert set(folders.memberships(x)) == {a, c}
    assert folders.move_assets(c, a, [x]) == 1
    assert folders.memberships(x) == (a,)
    assert AssetService(library).list_assets().total == 3
