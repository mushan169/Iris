"""Follow R23 from the color toolbar and a personal palette into the paged grid."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.domain.assets import AssetPage
from iris.services import (
    AssetQuery, AssetService, ColorFilter, ColorRange, FolderService, ImportService,
    LibraryService, MetadataPatch, MetadataService, NewPalette, PaletteService, SavedPaletteService,
)
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow
from iris.ui import colors

BLUE = "#173A62"
ORANGE = "#EE8940"
WHITE = "#FFFFFF"
PAIR = (ColorRange(ColorFilter(BLUE, 0), .7, .9), ColorRange(ColorFilter(ORANGE, 0), .1, .3))


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll = QTimer(loop)
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    poll.start(10)
    QTimer.singleShot(10000, loop, loop.quit)
    loop.exec()
    poll.stop()
    assert ready()


@pytest.fixture
def window(tmp_path: Path) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "配色.irislib")
    importer = ImportService(library)
    palettes = PaletteService(library)
    keys = {}
    for name, blue, orange in (("A", 80, 20), ("B", 20, 80), ("C", 100, 0),
                               ("D", 75, 20), ("E", 71, 29)):
        path = tmp_path / f"{name}.png"
        with Image.new("RGB", (100, 75), WHITE) as image:
            image.paste(BLUE, (0, 0, blue, 75))
            if orange:
                image.paste(ORANGE, (blue, 0, blue + orange, 75))
            image.save(path)
        key = keys[name] = importer.import_file(path).operation.asset.id
        if name != "E":
            palettes.extract(key)
    folders = FolderService(library)
    folders.add_assets(folders.create("配色练习").id, [keys[n] for n in "ACDE"])
    MetadataService(library).update([keys[n] for n in "ABCE"], MetadataPatch(add_tags=("冷暖",)))
    saved = SavedPaletteService(library)
    catalog = saved.create_palette(NewPalette("海边"))
    for code in (WHITE, ORANGE, BLUE):
        catalog = saved.add_color(catalog.current, code)
    session = DesktopSession(tmp_path / "session.ini")
    assert session.remember_palette(library.id, catalog.current.id)
    win = MainWindow(session=session)
    win.show()
    try:
        wait_for(lambda: not win._busy)
        win.open_library(library.root)
        wait_for(lambda: win.model.rowCount() == 5 and not win.details.collector.pending)
        yield win
    finally:
        win.close()
        wait_for(lambda: not win.isVisible())
        win.deleteLater()
        app.processEvents()


def names(window: MainWindow) -> list[str]:
    return [window.model.asset(i).image.name for i in range(window.model.rowCount())]


def test_edit_from_toolbar_filter_metadata_index_and_clear(window: MainWindow) -> None:
    model, search, panel = window.model, window.search, window.folders
    window.resize(840, 520)
    search.palette_button.click()
    bar = search.colors
    wait_for(bar.index.isEnabled)
    bar.multi.click()
    editor = window.color_dialog
    for row, condition in zip(editor.rows, PAIR, strict=True):
        row.value.setText(condition.color.hex.lower())
        row.tolerance.setText("0")
        row.minimum.setText(str(round(condition.min_weight * 100)))
        row.maximum.setText(str(round(condition.max_weight * 100)))
    editor.confirm.click()
    wait_for(lambda: model.total == 2 and model.rowCount() == 2)
    assert model.query == search.query() == AssetQuery(color_ranges=PAIR)
    assert set(names(window)) == {"A.png", "D.png"}
    assert "1 张待提色" in bar.status.text()
    assert bar.conditions[0].text() == "70–90%" and bar.clear.isEnabled()
    bar.conditions[0].click()
    assert window.color_dialog.rows[0].value.text() == BLUE
    window.color_dialog.rows[0].value.setText(WHITE)
    window.color_dialog.cancel.click()
    assert search.query() == model.query and not window._busy
    panel.smart_new.click()
    assert window.smart_dialog is None and "多色" in window.footer.message.text()

    panel.tree.setCurrentItem(next(iter(panel.tree.items.values())))
    search.tag.setCurrentIndex(search.tag.findData("冷暖"))
    wait_for(lambda: model.folder_id is not None and names(window) == ["A.png"])
    assert model.query.tag == "冷暖" and model.query.color_ranges == PAIR
    wait_for(bar.index.isEnabled)
    bar.index.click()
    wait_for(lambda: not window._busy and model.pending_colors == 0 and model.rowCount() == 2)
    assert "0 张待提色" in bar.status.text() and set(names(window)) == {"A.png", "E.png"}
    bar.clear.click()
    wait_for(lambda: model.rowCount() == 3)
    assert model.query == AssetQuery(tag="冷暖") and bar.pick.isVisible()
    assert model.pending_colors is None and all(not model.asset(i).matched_colors for i in range(3))
    search.clear.click()
    wait_for(lambda: model.rowCount() == 4)
    assert not model.query.active and model.folder_id is not None


def test_personal_palette_three_colors_and_result_evidence(window: MainWindow) -> None:
    window.folders.palettes.click()
    wait_for(lambda: window.palette_manager is not None and not window.palette_manager.pending)
    manager = window.palette_manager
    manager.multi.click()
    editor = manager.range_dialog
    strip = editor.palette
    wait_for(lambda: strip.isVisible() and strip.count() == 3)
    for i in (2, 1, 0):
        QTest.mouseClick(strip.viewport(), Qt.MouseButton.LeftButton, pos=strip.visualItemRect(strip.item(i)).center())
    assert [r.value.text() for r in editor.rows] == [BLUE, ORANGE, WHITE]
    for row, bounds in zip(editor.rows, [(70, 90), (10, 30), (5, 10)], strict=True):
        row.tolerance.setText("0")
        row.minimum.setText(str(bounds[0]))
        row.maximum.setText(str(bounds[1]))
    editor.confirm.click()
    wait_for(lambda: window.palette_manager is None and names(window) == ["D.png"])
    model, search = window.model, window.search
    assert search.palette_button.isChecked() and search.colors.isVisible()
    assert model.query.color_ranges == (*PAIR, ColorRange(ColorFilter(WHITE, 0), .05, .1))
    assert [c.hex for c in model.asset(0).matched_colors] == [BLUE, ORANGE, WHITE]
    assert "#FFFFFF    5.00%" in model.index(0).data(Qt.ItemDataRole.ToolTipRole)
    window.grid.setCurrentIndex(model.index(0))
    wait_for(window.details.matches.isVisible)
    assert all(value in window.details.matches.text() for value in (BLUE, ORANGE, WHITE, "75.00%", "5.00%"))
    wait_for(window.details.swatches[0].isVisible)
    window.details.swatches[0].click()
    wait_for(lambda: not model.query.color_ranges and model.rowCount() == 4)
    assert model.query.color.hex == BLUE and not window.details.matches.isVisible()
    search.colors.multi.click()
    assert window.color_dialog.rows[0].value.text() == BLUE
    window.color_dialog.cancel.click()
    assert model.query.color.hex == BLUE


def test_page_order_reset_and_late_reply(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    started, release = Event(), Event()
    calls = []
    original = AssetService.list_assets

    def one_at_a_time(service: AssetService, **kwargs) -> AssetPage:
        if kwargs["query"].color_ranges:
            calls.append((kwargs["offset"], get_ident()))
            kwargs["limit"] = 1
            if kwargs["order"] == "oldest":
                started.set()
                assert release.wait(10)
        return original(service, **kwargs)

    monkeypatch.setattr(AssetService, "list_assets", one_at_a_time)
    model, search = window.model, window.search
    search.palette_button.click()
    window.reload("name")
    search.colors.apply_ranges(PAIR)
    wait_for(lambda: model.total == 2 and model.rowCount() >= 1)
    if model.canFetchMore():
        model.fetchMore()
    wait_for(lambda: model.rowCount() == 2)
    assert names(window) == ["A.png", "D.png"]
    assert {offset for offset, _ in calls} == {0, 1} and all(t != get_ident() for _, t in calls)
    window.reload("oldest")
    try:
        wait_for(started.is_set)
        search.colors.clear.click()
        wait_for(lambda: model.rowCount() == 5 and not model.query.active)
    finally:
        release.set()
    wait_for(lambda: not model.tasks.pool.activeThreadCount())
    assert model.total == 5 and model.pending_colors is None and not search.colors.ranges
    search.palette_button.click()
    search.colors.apply_ranges(PAIR)
    wait_for(lambda: model.total == 2)
    other = LibraryService().create(tmp_path / "第二库")
    window.open_library(other.root)
    wait_for(lambda: model.library == other and not window._busy)
    assert not search.query().active and model.total == 0 and not search.colors.isVisible()


def test_delayed_coverage_read_keeps_selection_and_shows_pending(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, release = Event(), Event()
    inspect = colors._inspect

    def delayed(service, selected):
        if selected is None:
            started.set()
            assert release.wait(10)
        return inspect(service, selected)

    monkeypatch.setattr(colors, "_inspect", delayed)
    bar = window.search.colors
    window.search.palette_button.click()
    try:
        wait_for(started.is_set)
        bar.apply_ranges(PAIR)
        wait_for(lambda: window.model.rowCount() == 2 and window.model.pending_colors == 1)
        window.grid.setCurrentIndex(window.model.index(0))
        wait_for(window.details.matches.isVisible)
    finally:
        release.set()
    wait_for(window.details.swatches[0].isVisible)
    assert window.grid.selectedIndexes() == [window.model.index(0)]
    assert "1 张待提色" in bar.status.text()


def test_five_precise_ranges_fit_narrow_bar_and_reset_empty_page(window: MainWindow) -> None:
    window.resize(840, 520)
    window.search.palette_button.click()
    bar = window.search.colors
    conditions = tuple(
        ColorRange(ColorFilter(code, 0), .00012345, .92454321)
        for code in (BLUE, ORANGE, WHITE, "#123456", "#765432")
    )
    bar.apply_ranges(conditions)
    wait_for(window.empty.isVisible)
    assert "占比" in window.empty.subtitle.text()
    assert bar.minimumSizeHint().width() <= bar.width()
    for button in bar.conditions:
        assert button.isVisible() and bar.rect().contains(button.geometry())
        assert "0.012345–92.454321%" in button.toolTip()
    bar.conditions[-1].click()
    assert window.color_dialog.rows[-1].maximum.text() == "92.454321"
    window.color_dialog.confirm.click()
    assert window.model.query.color_ranges == conditions
    window.empty.primary.click()
    wait_for(lambda: window.model.rowCount() == 5)
    assert not bar.ranges and all(chip.isHidden() for chip in bar.conditions)
