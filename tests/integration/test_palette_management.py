"""Edit disposable palettes and verify invariants across conflicts and restarts."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.domain.saved_palettes import UNGROUPED, NewPalette, PaletteCatalog, PaletteChanged
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetService, BackupService, ImportService, LibraryService, PaletteService, SavedPaletteService,
    TrashService,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "配色库")


def _sample(service: SavedPaletteService) -> PaletteCatalog:
    state = service.create_palette(NewPalette("海风", "光影"))
    for n in range(7):
        state = service.add_color(state.current, f"#0066{n:02X}", f"蓝 {n}")
    return state


def test_groups_include_empty_and_virtual_ungrouped(library: Library) -> None:
    service = SavedPaletteService(library)
    assert service.catalog().groups == (UNGROUPED,)
    empty = service.create_group(" Café ")
    assert empty.groups == ("Café", UNGROUPED) and empty.current is None
    assert empty.group_id(" cafe\u0301 ") == empty.group_id("Café") is not None
    assert empty.group_id(UNGROUPED) is None and empty.group_id("不存在") is None
    for name in ("cafe\u0301", UNGROUPED, " ", "A\nB"):
        with pytest.raises(LibraryError):
            service.create_group(name)
    with pytest.raises(LibraryError):
        service.rename_group(UNGROUPED, "其他")
    with pytest.raises(LibraryError):
        service.dissolve_group(UNGROUPED, confirmed=True)
    with pytest.raises(LibraryError):
        service.rename_group("Café", UNGROUPED)
    assert SavedPaletteService(LibraryService().open(library.root)).catalog() == empty
    renamed = service.rename_group("Café", "咖啡")
    assert renamed.groups == ("咖啡", UNGROUPED)
    assert renamed.group_id("咖啡") == empty.group_id("Café")
    assert service.dissolve_group("咖啡", confirmed=True).groups == (UNGROUPED,)


def test_stale_group_cannot_edit_a_different_group_reusing_its_name(library: Library) -> None:
    first = SavedPaletteService(library)
    other = SavedPaletteService(LibraryService().open(library.root))
    old = first.create_palette(NewPalette("初稿", "光影"))
    key = old.group_id("光影")
    assert key is not None and replace(old, current=None, swatches=()).group_id("光影") == key
    renamed = other.rename_group("光影", "暖调", old.current.id, expected_id=key)
    assert renamed.group_id("暖调") == key and renamed.group_id("光影") is None
    with pytest.raises(PaletteChanged, match="刷新"):
        first.dissolve_group("光影", confirmed=True, expected_id=key)
    new = other.create_group("光影")
    new_key = new.group_id("光影")
    assert new_key is not None and new_key != key
    new = other.create_palette(NewPalette("终稿", "光影"))
    with pytest.raises(PaletteChanged, match="刷新"):
        first.rename_group("光影", "误改", old.current.id, expected_id=key)
    with pytest.raises(PaletteChanged, match="刷新"):
        first.dissolve_group("光影", old.current.id, confirmed=True, expected_id=key)
    assert first.catalog(new.current.id) == new
    assert first.catalog(uuid4()).group_id("光影") == new_key
    dissolved = first.dissolve_group("光影", new.current.id, confirmed=True, expected_id=new_key)
    assert dissolved.current.label == "未分组 / 终稿" and dissolved.group_id("光影") is None
    assert other.catalog(old.current.id).current == renamed.current


@pytest.mark.parametrize("recreate", [False, True])
def test_stale_destination_never_recreates_a_group_or_redirects_a_palette(
    library: Library, recreate: bool,
) -> None:
    service = SavedPaletteService(library)
    other = SavedPaletteService(LibraryService().open(library.root))
    original = _sample(service)
    source = original.current
    chosen = service.create_group("海景", source.id).group_id("海景")
    assert chosen is not None
    after = other.dissolve_group("海景", source.id, confirmed=True)
    if recreate:
        after = other.create_group("海景", source.id)
    assert after.group_id("海景") != chosen
    with pytest.raises(PaletteChanged, match="分组已变化"):
        service.create_palette(NewPalette("新盘", "海景"), expected_group_id=chosen)
    with pytest.raises(PaletteChanged, match="分组已变化"):
        service.update_palette(source, NewPalette("海风", "海景"), expected_group_id=chosen)
    assert service.catalog(source.id) == after


def test_palette_destination_matches_both_group_name_and_id(library: Library) -> None:
    service = SavedPaletteService(library)
    chosen = service.create_group("海景").group_id("海景")
    assert chosen is not None
    created = service.create_palette(NewPalette("海风", "海景"), expected_group_id=chosen)
    moved = service.update_palette(
        created.current, NewPalette("海风"), expected_group_id=created.group_id(UNGROUPED),
    )
    assert moved.current.group == UNGROUPED and moved.group_id(UNGROUPED) is None
    renamed = service.rename_group("海景", "海岸", moved.current.id)
    assert renamed.group_id("海岸") == chosen
    with pytest.raises(PaletteChanged, match="分组已变化"):
        service.create_palette(NewPalette("旧名", "海景"), expected_group_id=chosen)
    with pytest.raises(PaletteChanged, match="分组已变化"):
        service.update_palette(moved.current, NewPalette("海风", "海景"), expected_group_id=chosen)
    assert service.catalog(moved.current.id) == renamed
    back = service.update_palette(moved.current, NewPalette("海风", "海岸"), expected_group_id=chosen)
    assert back.current.label == "海岸 / 海风" and back.current.id == created.current.id


def test_group_edits_invalidate_old_palettes_and_preserve_contents(library: Library) -> None:
    service = SavedPaletteService(library)
    a = _sample(service)
    b = service.create_palette(NewPalette("浮云", "光影"))
    assert b.current.count == 0 and not b.current.preview and not b.swatches
    renamed = service.rename_group("光影", "色彩", a.current.id)
    assert renamed.current.label == "色彩 / 海风" and renamed.swatches == a.swatches
    assert all(p.group == "色彩" for p in renamed.targets)
    for stale in (a.current, b.current):
        with pytest.raises(PaletteChanged):
            service.delete_palette(stale, confirmed=True)
    with pytest.raises(LibraryError, match="确认"):
        service.dissolve_group("色彩")
    dissolved = service.dissolve_group("色彩", a.current.id, confirmed=True)
    assert dissolved.current.group == UNGROUPED and dissolved.groups == (UNGROUPED,)
    assert dissolved.swatches == a.swatches
    for old in renamed.targets:
        assert service.catalog(old.id).current.revision == old.revision + 1
    assert SavedPaletteService(LibraryService().open(library.root)).catalog(a.current.id) == dissolved


def test_group_and_palette_collisions_roll_back_every_change(library: Library) -> None:
    service = SavedPaletteService(library)
    default = service.create_palette(NewPalette("Sky")).current
    moving = service.create_palette(NewPalette("SKY", "水彩")).current
    service.create_palette(NewPalette("海岸", "水彩"))
    original = service.create_group("油画", moving.id)
    with pytest.raises(LibraryError, match="同名"):
        service.rename_group("水彩", "油画")
    with pytest.raises(LibraryError, match="同名"):
        service.update_palette(moving, NewPalette("sky"))
    with pytest.raises(LibraryError, match="同名"):
        service.dissolve_group("水彩", confirmed=True)
    assert service.catalog(moving.id) == original
    assert service.catalog(default.id).current == default
    updated = service.update_palette(moving, NewPalette("天空", "油画"))
    assert updated.current.label == "油画 / 天空" and updated.current.id == moving.id
    assert service.update_palette(updated.current, NewPalette("天空", "油画")) == updated
    with pytest.raises(PaletteChanged):
        service.update_palette(updated.current, NewPalette("天空", "已删除的分组"))
    with pytest.raises(LibraryError, match="确认"):
        service.delete_palette(updated.current)
    with pytest.raises(PaletteChanged):
        service.delete_palette(moving, confirmed=True)
    with pytest.raises(PaletteChanged):
        service.delete_palette(replace(updated.current, name="错误的名称"), confirmed=True)
    after = service.delete_palette(updated.current, confirmed=True)
    assert moving.id not in {p.id for p in after.targets}
    assert service.catalog(moving.id).current is None and "油画" in after.groups


def test_manual_hex_validation_names_duplicates_and_stale_edits(library: Library) -> None:
    service = SavedPaletteService(library)
    palette = service.create_palette(NewPalette("日落")).current
    for value in ("", "abc", "#FF00FF00", "#01234G", "##AABBCC"):
        with pytest.raises(LibraryError, match="HEX"):
            service.add_color(palette, value)
    saved = service.add_color(palette, " fdce76 ", " 金帆 ")
    item, = saved.swatches
    assert item.name == "金帆" and item.hex == "#FDCE76" and item.asset_id is None
    assert saved.current.preview == ("#FDCE76",) and saved.current.count == 1
    with pytest.raises(LibraryError, match="重复"):
        service.add_color(saved.current, "#FdCe76", "重复")
    with pytest.raises(PaletteChanged):
        service.add_color(palette, "#FDCE77")
    with pytest.raises(PaletteChanged):
        service.rename_color(saved.current, uuid4(), "未找到")
    with pytest.raises(LibraryError):
        service.rename_color(saved.current, item.id, "金\x00色")
    assert service.catalog() == saved
    unnamed = service.rename_color(saved.current, item.id, " ")
    assert unnamed.swatches[0].name == ""
    named = service.rename_color(unnamed.current, item.id, "晨光 ☀")
    assert named.swatches[0].id == item.id and named.swatches[0].name == "晨光 ☀"
    assert service.add_color(named.current, "#FDCE77").current.count == 2


def test_moves_removal_undo_reopen_and_backup_round_trip(library: Library, tmp_path: Path) -> None:
    service = SavedPaletteService(library)
    state = _sample(service)
    order = list(state.swatches)
    for old, new in ((0, 6), (5, 0), (2, 3), (5, 2), (3, 3)):
        item = order.pop(old)
        order.insert(new, item)
        state = service.move_color(state.current, item.id, new)
        assert state.swatches == tuple(order)
        assert state.current.preview == tuple(s.hex for s in order[:4])
        assert [s.position for s in state.swatches] == list(range(7))
    for invalid in (-1, True, 7):
        with pytest.raises(LibraryError):
            service.move_color(state.current, order[0].id, invalid)
    for index in (0, 6, 3):
        item = state.swatches[index]
        removed = service.remove_color(state.current, item.id)
        assert removed.swatches == tuple(order[:index] + order[index + 1:])
        with pytest.raises(PaletteChanged):
            service.restore_color(removed.current, replace(item, palette_id=uuid4()), index)
        with pytest.raises(PaletteChanged):
            service.restore_color(removed.current, item, (index + 1) % 7)
        state = service.restore_color(removed.current, item, index)
        assert state.swatches == tuple(order)
        with pytest.raises(PaletteChanged):
            service.restore_color(removed.current, item, index)
    assert SavedPaletteService(LibraryService().open(library.root)).catalog() == state
    backups = BackupService()
    copy = backups.restore(backups.create(library, tmp_path / "备份").root, tmp_path / "恢复")
    assert SavedPaletteService(LibraryService().open(copy.root)).catalog() == state


def test_source_status_and_purge_during_undo(library: Library, tmp_path: Path) -> None:
    path = tmp_path / "落日.png"
    with Image.new("RGB", (21, 32), "#FEBA45") as image:
        image.save(path)
    asset = ImportService(library).import_file(path).operation.asset
    color, = PaletteService(library).ensure(asset.id)
    service = SavedPaletteService(library)
    first = service.collect(asset.id, (color.hex,), NewPalette("临摹")).catalog
    assert first.swatches[0].source_name == "落日.png" and not first.swatches[0].source_trashed
    AssetService(library).rename(asset.id, "落日归帆.png")
    assert service.catalog().swatches[0].source_name == "落日归帆.png"
    named = service.rename_color(first.current, first.swatches[0].id, "金色")
    trash = TrashService(library)
    trash.move_to_trash([asset.id])
    assert service.catalog().swatches[0].source_trashed
    removed = service.remove_color(named.current, named.swatches[0].id)
    restored = service.restore_color(removed.current, named.swatches[0], 0)
    assert restored.swatches[0].source_trashed and restored.swatches[0].asset_id == asset.id
    removed = service.remove_color(restored.current, restored.swatches[0].id)
    trash.delete_permanently([asset.id], confirmed=True)
    after = service.restore_color(removed.current, restored.swatches[0], 0)
    swatch, = after.swatches
    assert swatch.id == first.swatches[0].id and swatch.name == "金色" and swatch.hex == color.hex
    assert swatch.asset_id is None and not swatch.source_name and not swatch.source_trashed


def test_injected_failure_rolls_back_partial_shift_and_restore(library: Library) -> None:
    service = SavedPaletteService(library)
    original = _sample(service)
    path = library.root / "library.db"
    with transaction(path, write=True) as db:
        db.execute("""
            CREATE TRIGGER interrupt_shift BEFORE UPDATE OF position ON saved_swatches
            WHEN OLD.position > 7 BEGIN SELECT RAISE(ABORT, 'shift'); END
        """)
    with pytest.raises(LibraryError):
        service.move_color(original.current, original.swatches[0].id, 6)
    with pytest.raises(LibraryError):
        service.remove_color(original.current, original.swatches[0].id)
    assert service.catalog() == original
    with transaction(path, write=True) as db:
        db.execute("DROP TRIGGER interrupt_shift")
        db.execute("""
            CREATE TRIGGER interrupt_restore BEFORE INSERT ON saved_swatches
            BEGIN SELECT RAISE(ABORT, 'restore'); END
        """)
    removed = service.remove_color(original.current, original.swatches[1].id)
    with pytest.raises(LibraryError):
        service.restore_color(removed.current, original.swatches[1], 1)
    assert SavedPaletteService(LibraryService().open(library.root)).catalog() == removed


def test_conflicting_editors_only_one_commits(library: Library) -> None:
    service = SavedPaletteService(library)
    target = service.create_palette(NewPalette("写生")).current

    def attempt(color: str) -> bool:
        try:
            service.add_color(target, color)
            return True
        except PaletteChanged:
            return False

    with ThreadPoolExecutor(max_workers=3) as pool:
        successful = list(pool.map(attempt, ("#110000", "#220000", "#330000")))
    assert sum(successful) == 1
    final = service.catalog().current
    assert final.count == 1 and final.revision == target.revision + 1
