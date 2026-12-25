"""Disposable libraries for personal palettes, cache rebuilds, undo and recovery."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.domain.saved_palettes import NewPalette, PaletteChanged
from iris.infrastructure.database.library import transaction
from iris.services import (
    BackupService, ImportService, LibraryService, PaletteService, SavedPaletteService, TrashService,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "写生")


def picture(library: Library, values: tuple[str, ...]) -> UUID:
    path = library.root.parent / f"{uuid4()}.png"
    with Image.new("RGB", (sum(range(1, len(values) + 1)), 10)) as image:
        x = 0
        for n, color in enumerate(values):
            end = x + len(values) - n
            image.paste(color, (x, 0, end, 10))
            x = end
        image.save(path)
    asset = ImportService(library).import_file(path).operation.asset
    assert tuple(c.hex for c in PaletteService(library).ensure(asset.id)) == values
    return asset.id


def test_cross_image_rank_exact_duplicates_and_undo(library: Library) -> None:
    a = ("#DD0000", "#00BB00", "#1212AA", "#FFFFFF", "#222222")
    b = ("#FFFFFF", "#DD0001", "#FFAA00")
    first, second = picture(library, a), picture(library, b)
    service = SavedPaletteService(library)
    saved = service.collect(first, a[::-1], NewPalette("  黄昏  ", "海边"))
    palette = saved.catalog.current
    assert palette.label == "海边 / 黄昏"
    assert tuple(s.hex for s in saved.catalog.swatches) == a
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("UPDATE saved_swatches SET name = '白帆' WHERE hex = '#FFFFFF'")
    original = service.catalog().swatches
    added = service.collect(second, (*b, "#dd0001"), palette.id)
    assert (added.added, added.skipped) == (2, 2)
    assert added.catalog.swatches[:5] == original
    assert original[3].asset_id == first and original[3].name == "白帆"
    assert [(s.hex, s.asset_id) for s in added.catalog.swatches[5:]] == [(v, second) for v in b[1:]]
    again = service.collect(second, b, palette.id)
    assert again.undo is None and again.added == 0 and again.skipped == 3
    assert again.catalog == added.catalog == SavedPaletteService(LibraryService().open(library.root)).catalog()
    with pytest.raises(PaletteChanged):
        service.undo(saved.undo)
    with pytest.raises(PaletteChanged):
        service.undo(replace(added.undo, swatch_ids=(original[0].id,)))
    with pytest.raises(LibraryError):
        service.undo(replace(added.undo, library_id=uuid4()))
    assert service.catalog() == added.catalog
    after = service.undo(added.undo)
    assert after.swatches == original and after.current.revision == 3
    with pytest.raises(PaletteChanged):
        service.undo(added.undo)
    assert service.catalog() == after


def test_group_and_name_rules_independent_palettes(library: Library) -> None:
    service = SavedPaletteService(library)
    values = ("#AA22BB",)
    source = picture(library, values)
    first = service.collect(source, values, NewPalette("Café", "Coast")).catalog
    assert first.suggest("café", "COAST") == "café (2)"
    with pytest.raises(LibraryError, match="同名"):
        service.collect(source, values, NewPalette("cafe\u0301", "coast"))
    assert service.catalog() == first
    second = service.collect(source, values, NewPalette("Café", "夜晚"))
    third = service.collect(source, values, NewPalette("Day", "coast"))
    assert len(third.catalog.targets) == 3 and third.catalog.current.group == "Coast"
    assert third.catalog.swatches[0].id != second.catalog.swatches[0].id
    assert service.undo(second.undo).swatches == ()
    assert service.catalog(first.current.id).swatches == first.swatches


def test_stale_or_invalid_inputs_never_create_a_palette(library: Library) -> None:
    service = SavedPaletteService(library)
    values = ("#FF0000",)
    source = picture(library, values)
    for colors in ((), ("#XX",), ("#00FF01",), values * 6):
        with pytest.raises(LibraryError):
            service.collect(source, colors, NewPalette("黄昏"))
    for name in (" ", "a\nb"):
        with pytest.raises(LibraryError):
            service.collect(source, values, NewPalette(name))
    with pytest.raises(PaletteChanged):
        service.collect(source, values, uuid4())
    TrashService(library).move_to_trash([source])
    with pytest.raises(LibraryError):
        service.collect(source, values, NewPalette("黄昏"))
    assert not service.catalog().targets


def test_half_batch_rollback_including_new_group_and_undo(library: Library) -> None:
    service = SavedPaletteService(library)
    values = ("#FF0000", "#00FF00", "#0000FF")
    source = picture(library, values)
    db_path = library.root / "library.db"
    with transaction(db_path, write=True) as db:
        db.execute("""
            CREATE TRIGGER fail_second BEFORE INSERT ON saved_swatches WHEN NEW.position = 1
            BEGIN SELECT RAISE(ABORT, 'injected'); END
        """)
    with pytest.raises(LibraryError):
        service.collect(source, values, NewPalette("草地", "场景"))
    with transaction(db_path, write=True) as db:
        for table in ("palette_groups", "saved_palettes", "saved_swatches"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        db.execute("DROP TRIGGER fail_second")
        db.execute("""
            CREATE TRIGGER fail_undo BEFORE DELETE ON saved_swatches WHEN OLD.position = 1
            BEGIN SELECT RAISE(ABORT, 'injected'); END
        """)
    result = service.collect(source, values, NewPalette("草地", "场景"))
    with pytest.raises(LibraryError):
        service.undo(result.undo)
    assert service.catalog() == result.catalog
    with transaction(db_path, write=True) as db:
        db.execute("DROP TRIGGER fail_undo")
    assert service.undo(result.undo).swatches == ()


def test_cache_rebuild_backup_restore_and_purge_keep_colors(library: Library, tmp_path: Path) -> None:
    values = ("#FF0000", "#00FF00")
    source = picture(library, values)
    saved = SavedPaletteService(library).collect(source, values, NewPalette("试色")).catalog
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("DELETE FROM palettes")
    assert PaletteService(library).get(source) is None
    assert SavedPaletteService(library).catalog() == saved
    PaletteService(library).extract(source)
    trash = TrashService(library)
    trash.move_to_trash([source])
    assert SavedPaletteService(library).catalog() == saved
    backup = BackupService()
    copy = backup.restore(backup.create(library, tmp_path / "备份").root, tmp_path / "恢复库")
    assert SavedPaletteService(LibraryService().open(copy.root)).catalog() == saved
    trash.delete_permanently([source], confirmed=True)
    after = SavedPaletteService(LibraryService().open(library.root)).catalog()
    assert after.swatches == tuple(replace(c, asset_id=None) for c in saved.swatches)
    assert PaletteService(library).counts() == (0, 0)


def test_concurrent_collect_is_idempotent(library: Library) -> None:
    service = SavedPaletteService(library)
    values = ("#FF0000", "#00FF00", "#0000FF")
    source = picture(library, values)
    palette = service.collect(source, values[:1], NewPalette("光影")).catalog.current
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: service.collect(source, values, palette.id), range(6)))
    assert sum(r.added for r in results) == 2
    assert tuple(c.hex for c in service.catalog().swatches) == values
    assert service.catalog().current.revision == 2
