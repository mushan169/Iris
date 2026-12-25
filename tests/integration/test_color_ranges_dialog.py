"""Multi-color filters are edited locally and only applied on confirmation."""

import math
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QDialog, QWidget

from iris.domain.saved_palettes import PaletteCatalog, PaletteTarget, SavedSwatch, UNGROUPED
from iris.services import ColorFilter, ColorRange, LibraryService
from iris.ui.asset_model import AssetModel
from iris.ui.color_ranges import ColorRangesDialog
from iris.ui.palette_manager import PaletteManager
from iris.ui.style import STYLE


@pytest.fixture
def parent() -> Iterator[QWidget]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    window = QWidget()
    window.setStyleSheet(STYLE)
    try:
        yield window
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_manual_hex_picker_and_reapplying_closed_bounds(
    parent: QWidget, monkeypatch: pytest.MonkeyPatch,
) -> None:
    initial = ColorRange(ColorFilter("#173A62", 1e-6), math.nextafter(0.7, 1), 0.9)
    dialog = ColorRangesDialog(parent, ranges=(initial,))
    dialog.open()
    assert dialog.palette is None and len(dialog.rows) == 2
    blue, orange = dialog.rows
    assert blue.value.text() == initial.color.hex and not orange.value.text()
    orange.value.setText("ee8940")
    orange.minimum.setText("10.25%")
    orange.maximum.setText("30")
    orange.tolerance.setText("0")
    dialog.add.click()
    white = dialog.rows[2]
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor())
    white.pick.click()
    assert not white.value.text()
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("white"))
    white.pick.click()
    assert white.value.text() == "#FFFFFF"
    white.minimum.setText("5")
    white.maximum.setText("5")
    QTest.keyClick(white.maximum, Qt.Key.Key_Return)
    expected = (
        initial, ColorRange(ColorFilter("#EE8940", 0), 0.1025, 0.3),
        ColorRange(ColorFilter("#FFFFFF"), 0.05, 0.05),
    )
    assert dialog.result() == QDialog.DialogCode.Accepted and dialog.ranges == expected
    again = ColorRangesDialog(parent, ranges=expected)
    again.open()
    again.rows[1].remove.click()
    assert len(again.rows) == 2 and again.rows[1].value.text() == "#FFFFFF"
    again.rows[0].remove.click()
    assert not again.rows[0].value.text() and len(again.rows) == 2
    QTest.keyClick(again, Qt.Key.Key_Escape)
    assert not again.ranges and dialog.ranges == expected


def test_reject_invalid_conditions_without_closing(parent: QWidget) -> None:
    dialog = ColorRangesDialog(parent)
    dialog.open()
    first, second = dialog.rows
    first.value.setText("#0000FF")
    second.value.setText("#FF8800")
    for field, value, problem in (
        (first.value, "#FF88000", "HEX"),
        (second.value, "nothex", "HEX"),
        (first.tolerance, "nan", "容差"),
        (first.tolerance, "100.01", "容差"),
        (second.minimum, "-1", "下限"),
        (second.maximum, "103", "上限"),
        (first.maximum, "", "上限"),
    ):
        before = field.text()
        field.setText(value)
        dialog.confirm.click()
        assert dialog.isVisible() and not dialog.ranges and problem in dialog.error.text()
        field.setText(before)
        assert not dialog.error.text()
    first.minimum.setText("70")
    first.maximum.setText("60")
    dialog.confirm.click()
    assert "下限" in dialog.error.text() and not dialog.ranges
    first.maximum.setText("70")
    second.minimum.setText("30.1")
    dialog.confirm.click()
    assert "100%" in dialog.error.text() and not dialog.ranges
    second.minimum.setText("30")
    dialog.confirm.click()
    assert len(dialog.ranges) == 2 and not dialog.isVisible()


def test_choose_beyond_first_five_in_compact_manager_and_cancel(parent: QWidget, tmp_path: Path) -> None:
    model = AssetModel(parent)
    model.library = LibraryService().create(tmp_path / "练习")
    colors = tuple(SavedSwatch(uuid4(), f"#{i:02X}3366", f"颜色 {i}", None) for i in range(32))
    target = PaletteTarget(uuid4(), UNGROUPED, "海风", 1, len(colors))
    catalog = PaletteCatalog((target,), target, colors)
    manager = PaletteManager(parent, model, catalog, None)
    manager.resize(820, 480)
    manager.open()
    QApplication.processEvents()
    assert manager.multi.isVisible() and manager.multi.isEnabled()
    assert manager.multi.parentWidget().rect().contains(manager.multi.geometry())
    manager.export.click()
    assert not manager.multi.isEnabled()
    manager.back.click()
    manager.multi.click()
    editor = manager.range_dialog
    assert editor.palette.count() == len(colors)
    editor.cancel.click()
    assert manager.range_dialog is None and manager.isVisible() and not manager.search_ranges

    manager.multi.click()
    editor = manager.range_dialog
    palette = editor.palette

    def pick(index: int) -> None:
        item = palette.item(index)
        palette.scrollToItem(item)
        QApplication.processEvents()
        point = palette.visualItemRect(item).center()
        assert palette.viewport().rect().contains(point)
        QTest.mouseClick(palette.viewport(), Qt.MouseButton.LeftButton, pos=point)

    for i in (31, 1, 7, 26, 6):
        pick(i)
    assert len(editor.rows) == 5 and not editor.add.isEnabled()
    pick(23)
    assert len(editor.rows) == 5 and "5" in editor.error.text()
    pick(7)
    assert len(editor.rows) == 4 and editor.add.isEnabled()
    palette.setCurrentRow(21)
    QTest.keyClick(palette, Qt.Key.Key_Space)
    QApplication.processEvents()
    assert editor.width() <= 820 and editor.height() <= 480
    assert editor.rect().contains(editor.confirm.geometry())
    editor.confirm.click()
    assert manager.result() == QDialog.DialogCode.Accepted and not manager.isVisible()
    assert manager.catalog == catalog and not manager.modified
    assert manager.search_ranges == tuple(
        ColorRange(ColorFilter(colors[i].hex)) for i in (31, 1, 26, 6, 21)
    )
