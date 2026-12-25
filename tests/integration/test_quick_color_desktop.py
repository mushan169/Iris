"""Pick colors in the running browser and check the actual query and image results."""

from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QWidget

from iris.services import ColorFilter, LibraryService, PaletteService
from iris.ui.main_window import MainWindow
from test_palette_desktop import wait_for, window


def click(widget: QWidget) -> None:
    assert widget.isVisible() and widget.isEnabled()
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)


def enter_hex(window: MainWindow, text: str) -> None:
    edit = window.search.picker.hex_input
    click(edit)
    edit.selectAll()
    QTest.keyClicks(edit, text)


@pytest.fixture
def indexed(window: MainWindow) -> MainWindow:
    results = list(PaletteService(window.model.library).index_pending())
    assert len(results) == 3 and all(not item.error for item in results)
    return window


@pytest.mark.parametrize("width,height", [(840, 520), (1140, 765)])
def test_picker_opens_below_button_and_escape_retains_selection(
    indexed: MainWindow, width: int, height: int,
) -> None:
    indexed.resize(width, height)
    search, model = indexed.search, indexed.model
    button, picker = search.palette_button, search.picker
    assert "颜色" in button.text() and not picker.isVisible()
    click(button)
    wait_for(picker.isVisible)
    rect = QRect(picker.mapTo(indexed, QPoint()), picker.size())
    anchor = button.mapTo(indexed, button.rect().bottomLeft())
    assert indexed.rect().contains(rect) and rect.top() > anchor.y()
    assert rect.left() <= anchor.x() + button.width() // 2 <= rect.right()
    assert not model.query.active
    assert len(picker.presets) == 13
    controls = (picker.field, picker.hue, *picker.presets, picker.clear, picker.hex_input, picker.accuracy)
    for widget in controls:
        bounds = QRect(widget.mapTo(picker, QPoint()), widget.size())
        assert widget.isVisible() and picker.rect().contains(bounds)
    swatch = picker.presets[0]
    selected = ColorFilter(swatch.property("hex"), 15)
    click(swatch)
    wait_for(lambda: model.query.color == selected)
    assert picker.isVisible() and search.query().color == selected
    QTest.keyClick(swatch, Qt.Key.Key_Escape)
    wait_for(lambda: not picker.isVisible())
    assert model.query.color == search.query().color == selected
    click(button)
    wait_for(picker.isVisible)
    assert picker.hex_input.text().upper().removeprefix("#") == selected.hex[1:]
    click(search.text)
    wait_for(lambda: not picker.isVisible())
    assert search.text.hasFocus() and search.query().color == selected


def test_field_and_hue_pick_live_results_without_confirmation(indexed: MainWindow) -> None:
    model, picker = indexed.model, indexed.search.picker
    click(indexed.search.palette_button)
    wait_for(picker.isVisible)
    # Red at the foot of the strip, full saturation and brightness at top right.
    hue, field = picker.hue, picker.field
    QTest.mouseClick(hue, Qt.MouseButton.LeftButton, pos=QPoint(hue.width() // 2, hue.height() - 1))
    QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=field.rect().topRight())
    wait_for(lambda: model.query.color == ColorFilter("#FF0000") and model.rowCount() == 2)
    QTest.mouseClick(hue, Qt.MouseButton.LeftButton, pos=QPoint(hue.width() // 2, hue.height() // 3))
    wait_for(lambda: model.rowCount() == 1)
    assert abs(QColor(model.query.color.hex).hue() - 240) <= 3
    assert model.asset(0).image.name == "红.png" and picker.isVisible()


def test_continuous_drag_submits_final_color_on_release(indexed: MainWindow) -> None:
    picker = indexed.search.picker
    click(indexed.search.palette_button)
    field = picker.field
    calls = QSignalSpy(picker.selected)
    QTest.mousePress(field, Qt.MouseButton.LeftButton, pos=field.rect().center())
    for x in range(10, 80, 5):
        QTest.mouseMove(field, QPoint(x, 20))
    QTest.mouseMove(field, field.rect().bottomRight())
    QTest.mouseRelease(field, Qt.MouseButton.LeftButton, pos=field.rect().bottomRight())
    assert calls.count() == 1
    assert indexed.model.query.color == ColorFilter("#000000")
    assert picker.hex_input.text() == "#000000"


def test_hex_and_precision_update_matches_and_clear_preserves_keyword(indexed: MainWindow) -> None:
    search, model = indexed.search, indexed.model
    search.text.setText("红")
    wait_for(lambda: model.rowCount() == 2)
    click(search.palette_button)
    picker = search.picker
    wait_for(picker.isVisible)
    enter_hex(indexed, "#0000ff")
    wait_for(lambda: model.query.color == ColorFilter("#0000FF") and model.rowCount() == 1)
    assert picker.hex_input.hasFocus()
    changes = QSignalSpy(search.changed)
    for invalid in ("ee", "qqqqqq"):
        enter_hex(indexed, invalid)
        assert changes.count() == 0 and search.query().color == ColorFilter("#0000FF")
    enter_hex(indexed, "ff0000")
    wait_for(lambda: model.query.color == ColorFilter("#FF0000") and model.rowCount() == 2)
    QTest.keyClick(picker.accuracy, Qt.Key.Key_Right)
    assert search.query().color.tolerance < 15
    picker.accuracy.setValue(0)
    wait_for(lambda: model.query.color == ColorFilter("#FF0000", 0) and model.rowCount() == 1)
    assert model.asset(0).image.name == "红.png"
    click(picker.clear)
    wait_for(lambda: model.rowCount() == 2 and model.query.color is None)
    assert model.query.text == search.text.text() == "红"


@pytest.mark.parametrize("target", ["trash", "library"])
def test_navigation_dismisses_picker_and_discards_old_filter(
    indexed: MainWindow, tmp_path: Path, target: str,
) -> None:
    search, model = indexed.search, indexed.model
    click(search.palette_button)
    wait_for(search.picker.isVisible)
    enter_hex(indexed, "ff0000")
    wait_for(lambda: model.rowCount() == 2)
    if target == "trash":
        click(indexed.folders.trash)
        wait_for(lambda: model.trashed)
        assert not search.palette_button.isVisible()
    else:
        other = LibraryService().create(tmp_path / "第二库")
        indexed.open_library(other.root)
        wait_for(lambda: model.library == other and not indexed._busy)
    assert not search.picker.isVisible() and not search.query().active and not model.query.active
