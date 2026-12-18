"""Saved rules re-evaluate through the regular asset query, without storing membership."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError, UnsupportedVersionError
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetQuery, AssetService, ColorFilter, FolderService, ImportService, LibraryService,
    MetadataPatch, MetadataService, PaletteService, TrashService,
)
from iris.services.smart_folders import SmartFolder, SmartFolderService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "参考图.irislib")


def _import(library: Library, number: int) -> Asset:
    path = library.root.parent / f"风景-{number}.png"
    with Image.new("RGB", (40 + number, 20), "#ff3300") as image:
        image.save(path)
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation
    return result.operation.asset


def test_live_intersection_scope_palette_metadata_and_trash(library: Library) -> None:
    smart = SmartFolderService(library)
    folders = FolderService(library)
    scope = folders.create("光影")
    child = folders.create("夕阳", scope.id)
    query = AssetQuery(
        text="  夕阳_%  ", field="note", tag="建筑", rating=4, orientation="landscape",
        format="PNG", color=ColorFilter("#ff3300", 0),
    )
    rule = smart.create("建筑逆光", query, folder_id=scope.id)
    assert smart.get(rule.id) == rule
    assert not smart.list_assets(rule.id).total
    first, second = (_import(library, n) for n in range(2))
    ids = [first.id, second.id]
    metadata = MetadataService(library)
    metadata.update(ids, MetadataPatch(note="暖色夕阳_%", rating=4, add_tags=("建筑",)))
    folders.add_assets(scope.id, [first.id])
    folders.add_assets(child.id, [second.id])
    assert not smart.list_assets(rule.id).total
    for key in ids:
        PaletteService(library).ensure(key)
    assert smart.list_assets(rule.id).items == (first,)
    folders.add_assets(scope.id, [second.id])
    folders.rename(scope.id, "改名")
    assert smart.list_assets(rule.id).total == 2
    metadata.update([first.id], MetadataPatch(remove_tags=("建筑",)))
    assert smart.list_assets(rule.id).items == (second,)
    trash = TrashService(library)
    trash.move_to_trash([second.id])
    assert not smart.list_assets(rule.id).items
    trash.restore([second.id])
    assert smart.list_assets(rule.id).items == (second,)
    folders.remove_assets(scope.id, [second.id])
    assert not smart.list_assets(rule.id).total
    assert smart.get(rule.id) == rule


def test_reopen_moved_library_and_apply_new_filters(library: Library, tmp_path: Path) -> None:
    smart = SmartFolderService(library)
    rule = smart.create("未评分", AssetQuery(rating=0))
    images = [_import(library, i) for i in range(3)]
    # A reservation is invisible until publication.
    source = tmp_path / "风景-4.png"
    with Image.new("RGB", (42, 33)) as image:
        image.save(source)
    AssetService(library).prepare_import(source)
    for offset in range(3):
        page = smart.list_assets(rule.id, order="name", offset=offset, limit=1)
        assert page.items == (images[offset],) and page.total == 3
    assert smart.list_assets(rule.id, offset=3).items == ()
    assert smart.list_assets(rule.id) == AssetService(library).list_assets(query=rule.query)
    query = AssetQuery(text="风景-2", field="name")
    updated = smart.update(replace(rule, name="  新筛选  ", query=query))
    assert updated == SmartFolder(rule.id, "新筛选", query, None, 2)
    smart = SmartFolderService(LibraryService().open(library.root.rename(tmp_path / "移动")))
    assert smart.list_folders() == (updated,)
    assert smart.list_assets(rule.id).items == (images[2],)
    with pytest.raises(ValueError):
        smart.list_assets(rule.id, limit=501)
    with pytest.raises(ValueError):
        smart.list_assets(rule.id, order="name; DROP TABLE assets")


def test_scope_loss_never_expands_query_or_reuses_name(library: Library) -> None:
    smart = SmartFolderService(library)
    folders = FolderService(library)
    scope = folders.create("人物")
    target, other = (_import(library, i) for i in range(2))
    folders.add_assets(scope.id, [target.id])
    rule = smart.create("人物习作", AssetQuery(), folder_id=scope.id)
    assert smart.list_assets(rule.id).items == (target,)
    folders.delete(scope.id)
    new = folders.create(scope.name)
    folders.add_assets(new.id, [other.id])
    smart = SmartFolderService(LibraryService().open(library.root))
    missing = replace(rule, available=False)
    assert smart.list_folders() == (missing,)
    assert smart.get(rule.id) == missing
    with pytest.raises(LibraryError, match="已删除"):
        smart.list_assets(rule.id)
    with pytest.raises(LibraryError, match="不存在"):
        smart.update(rule)
    with pytest.raises(LibraryError, match="不存在"):
        smart.create("无效", AssetQuery(), folder_id=scope.id)
    fixed = smart.update(replace(missing, folder_id=new.id))
    assert fixed.available and smart.list_assets(rule.id).items == (other,)
    # Explicitly remove the scope only if there is a real filter.
    with pytest.raises(LibraryError):
        smart.update(replace(fixed, folder_id=None))
    fixed = smart.update(replace(fixed, folder_id=None, query=AssetQuery(text="风景")))
    assert smart.list_assets(rule.id).total == 2
    smart.delete(fixed.id, revision=fixed.revision, confirmed=True)
    assert not smart.list_folders()
    assert AssetService(library).list_assets(folder_id=new.id).items == (other,)
    assert AssetService(library).list_assets().total == 2


def test_invalid_name_empty_filters_and_duplicate_rename(library: Library) -> None:
    smart = SmartFolderService(library)
    query = AssetQuery(text="' OR 1=1 --")
    for bad in ("", "  ", "空\n行", "控制\x7f", "\ud800", "\x85控制字符"):
        with pytest.raises(LibraryError):
            smart.create(bad, query)
    for empty in (AssetQuery(), AssetQuery(text="  ", field="tag")):
        with pytest.raises(LibraryError):
            smart.create("空筛选", empty)
    with pytest.raises(LibraryError):
        smart.create("未知文件夹", AssetQuery(), folder_id=uuid4())
    first = smart.create("  E\u0301tude  ", query)
    assert first.name == "Étude"
    second = smart.create("A", AssetQuery(rating=0))
    for edit in (lambda: smart.create("étude", query), lambda: smart.update(replace(second, name="étude"))):
        with pytest.raises(LibraryError, match="同名"):
            edit()
    assert smart.list_folders() == (second, first)
    _import(library, 1)
    assert not smart.list_assets(first.id).items
    assert smart.list_assets(second.id).total == 1


def test_compare_and_swap_rejects_late_writers_and_delete(library: Library) -> None:
    smart = SmartFolderService(library)
    rule = smart.create("旧", AssetQuery(tag="已完成"))

    def edit(name: str) -> SmartFolder | None:
        try:
            return smart.update(replace(rule, name=name, query=AssetQuery(text=name)))
        except LibraryError as error:
            assert "更改" in str(error)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = tuple(pool.map(edit, ("早晨", "傍晚")))
    winner, = (result for result in results if result)
    assert winner.revision == 2 and smart.get(rule.id) == winner
    with pytest.raises(LibraryError, match="确认"):
        smart.delete(rule.id, revision=winner.revision)
    for stale in (True, 0, 1, 2**63):
        with pytest.raises(LibraryError):
            smart.delete(rule.id, revision=stale, confirmed=True)
    smart.delete(rule.id, revision=2, confirmed=True)
    with pytest.raises(LibraryError):
        smart.get(rule.id)
    with pytest.raises(LibraryError):
        smart.update(winner)
    assert not smart.list_folders()


@pytest.mark.parametrize("fault", [
    "duplicate", "incomplete", "scope", "unknown", "invalid", "color", "version", "name_key",
])
def test_invalid_and_unknown_rules_fail_closed_on_read_and_open(library: Library, fault: str) -> None:
    smart = SmartFolderService(library)
    rule = smart.create("规则", AssetQuery(text="光影", color=ColorFilter("#fa0655", 1.25)))
    assert rule == smart.get(rule.id)
    path = library.root / "library.db"
    with transaction(path, write=True) as db:
        raw, version, key = db.execute(
            "SELECT rule_json, rule_version, name_key FROM smart_folders"
        ).fetchone()
        data = json.loads(raw)
        if fault == "incomplete":
            del data["query"]["text"]
        elif fault == "scope":
            data["folder_id"] = "not a UUID"
        elif fault == "unknown":
            data["query"]["sql"] = "DELETE FROM assets"
        elif fault == "invalid":
            data["query"]["rating"] = True
        elif fault == "color":
            data["query"]["color"]["tolerance"] = float("nan")
        elif fault == "version":
            version += 1
        elif fault == "name_key":
            key = "不一致"
        value = json.dumps(data)
        if fault == "duplicate":
            value = '{"folder_id":null,' + value[1:]
        db.execute(
            "UPDATE smart_folders SET rule_json = ?, rule_version = ?, name_key = ?", (value, version, key),
        )
    error = UnsupportedVersionError if fault == "version" else LibraryError
    before = path.read_bytes()
    with pytest.raises(error):
        smart.list_assets(rule.id)
    with pytest.raises(error):
        LibraryService().open(library.root)
    assert path.read_bytes() == before
