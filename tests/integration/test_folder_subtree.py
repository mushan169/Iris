"""Recursive browsing is a view over direct memberships, never a new link."""

import sqlite3
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetQuery, AssetService, ColorFilter, ColorRange, FolderService, ImportService,
    LibraryService, PaletteService, SmartFolderService, TrashService,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "绘画.irislib")


def add(library: Library, name: str, folder: UUID, width: int) -> UUID:
    path = library.root.parent / f"{name}.png"
    with Image.new("RGB", (width, 10), "#0000FF") as image:
        image.paste("#FF8800", (0, 0, 3, 10))
        image.save(path)
    result = ImportService(library).import_file(path, folder_id=folder)
    assert result.status == "imported" and result.operation
    return result.operation.asset.id


def test_subtree_pages_counts_and_membership_after_move_and_restore(library: Library) -> None:
    folders = FolderService(library)
    root = folders.create("人物").id
    child = folders.create("动作", root).id
    leaf = folders.create("跑步", child).id
    sibling = folders.create("衣服", root).id
    outside = folders.create("风景").id
    a = add(library, "a", root, 10)
    b = add(library, "b", child, 11)
    c = add(library, "c", leaf, 12)
    add(library, "d", outside, 13)
    folders.add_assets(leaf, (a,))
    folders.add_assets(sibling, (a, b))

    def counts() -> dict[UUID, tuple[int, int | None]]:
        return {f.id: (f.asset_count, f.subtree_count) for f in folders.list_folders()}

    assert counts() == {
        root: (1, 3), child: (1, 3), leaf: (2, 2), sibling: (2, 2), outside: (1, 1),
    }
    assets = AssetService(library)
    query = AssetQuery(include_subfolders=True)
    assert not query.active
    assert assets.list_assets(query=query).total == 4
    assert assets.list_assets(folder_id=root).total == 1
    pages = [
        assets.list_assets(folder_id=root, query=query, order="name", offset=i, limit=2)
        for i in (0, 2, 4)
    ]
    assert all(page.total == 3 for page in pages)
    assert [item.id for page in pages for item in page.items] == [a, b, c]
    assert folders.memberships(c) == (leaf,)
    trash = TrashService(library)
    trash.move_to_trash([a, c])
    assert counts()[root] == (0, 1) and counts()[leaf] == (0, 0)
    assert assets.list_assets(folder_id=root, query=query).total == 1
    trash.restore([a, c])
    folders.move(leaf, outside)
    assert counts()[root] == (1, 2) and counts()[outside] == (1, 3)
    assert {item.id for item in assets.list_assets(folder_id=root, query=query).items} == {a, b}


def test_subtree_filters_pending_and_saved_scope(library: Library) -> None:
    folders = FolderService(library)
    root = folders.create("人物").id
    child = folders.create("动作", root).id
    hit = add(library, "练习一", child, 10)
    add(library, "练习二", child, 11)
    add(library, "涂鸦", child, 12)
    add(library, "练习三", folders.create("风景").id, 13)
    PaletteService(library).extract(hit)
    scope = AssetQuery(include_subfolders=True, text="练习", field="name")
    colors = tuple(ColorRange(ColorFilter(code, 0)) for code in ("#0000FF", "#FF8800"))
    assets = AssetService(library)
    assert assets.list_assets(folder_id=root, query=scope).total == 2
    page = assets.list_assets(folder_id=root, query=replace(scope, color_ranges=colors))
    assert page.total == page.pending == 1 and page.items[0].id == hit
    smart = SmartFolderService(library)
    rule = smart.create("人物练习", scope, folder_id=root)
    assert rule == smart.get(rule.id) and not rule.query.include_subfolders
    assert smart.list_assets(rule.id).total == 0


def test_damaged_cycle_terminates_for_subtree_search_and_counts(library: Library) -> None:
    folders = FolderService(library)
    root = folders.create("人物").id
    child = folders.create("动作", root).id
    add(library, "练习", child, 10)
    with transaction(library.root / "library.db", write=True) as db:
        db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
        db.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (str(child), str(root)))
    page = AssetService(library).list_assets(folder_id=root, query=AssetQuery(include_subfolders=True))
    assert page.total == 1
    with pytest.raises(LibraryError, match="循环"):
        folders.list_folders()
