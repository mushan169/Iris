"""Swatch context actions with synthetic items only, without clipboard or file access."""

from collections.abc import Iterator
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction, QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.domain.saved_palettes import SavedSwatch
from iris.ui.palette_grid import SwatchGrid


@pytest.fixture
def grid() -> Iterator[SwatchGrid]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    widget = SwatchGrid()
    widget.resize(630, 350)
    widget.show()
    widget.populate((
        SavedSwatch(uuid4(), "#E4C69D", "晨光", None),
        SavedSwatch(uuid4(), "#ADD3EE", "天青", uuid4(), "天空.png"),
        SavedSwatch(uuid4(), "#52B1A7", "碧海", uuid4(), "海面.png", source_trashed=True),
        SavedSwatch(uuid4(), "#21374B", "深海", None),
    ))
    app.processEvents()
    try:
        yield widget
    finally:
        widget.menu.close()
        widget.close()
        widget.deleteLater()
        app.processEvents()


def action(grid: SwatchGrid, name: str) -> QAction:
    return next(a for a in grid.menu.actions() if a.text().partition("\t")[0] == name)


def popup(grid: SwatchGrid, row: int) -> None:
    point = grid.visualItemRect(grid.item(row)).center()
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.RightButton, pos=point)
    assert grid.menu.isVisible() and grid.currentRow() == row


@pytest.mark.parametrize(("name", "signal"), [
    ("编辑色名", "rename"), ("复制 HEX", "copy"), ("查看来源", "source"), ("移除颜色", "remove"),
])
def test_nonselected_swatch_receives_only_clicked_command(grid: SwatchGrid, name: str, signal: str) -> None:
    commands = []
    for command in ("rename", "copy", "source", "remove"):
        getattr(grid, command).connect(lambda cmd=command: commands.append((cmd, grid.currentRow())))
    assert grid.currentRow() == 0
    shown = []
    grid.menu.aboutToShow.connect(lambda: shown.append(grid.currentRow()))
    popup(grid, 1)
    # Some desktops send a platform context event after the right-button release.
    point = grid.visualItemRect(grid.item(1)).center()
    QApplication.sendEvent(grid.viewport(), QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, point, grid.viewport().mapToGlobal(point),
    ))
    assert shown == [1] and not commands
    position = grid.menu.actionGeometry(action(grid, name)).center()
    QTest.mouseClick(grid.menu, Qt.MouseButton.LeftButton, pos=position)
    assert commands == [(signal, 1)] and not grid.menu.isVisible()


@pytest.mark.parametrize(("name", "row", "target"), [
    ("前移", 2, 1), ("后移", 1, 2), ("移到最前", 2, 0), ("移到最后", 1, 3),
])
def test_menu_requests_one_reorder_without_mutating_grid(grid: SwatchGrid, name: str, row: int, target: int) -> None:
    proposals = []
    grid.moved.connect(lambda key, pos: proposals.append((key, pos)))
    swatch = grid.item(row).data(Qt.ItemDataRole.UserRole)
    popup(grid, row)
    action(grid, name).trigger()
    assert proposals == [(swatch.id, target)]
    assert grid.currentRow() == row and grid.item(row).data(Qt.ItemDataRole.UserRole) == swatch


def test_keyboard_context_menu_and_disabled_actions(grid: SwatchGrid) -> None:
    QTest.keyClick(grid, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    assert grid.menu.isVisible()
    assert not any(action(grid, name).isEnabled() for name in ("前移", "移到最前", "查看来源"))
    assert action(grid, "后移").isEnabled()
    QTest.keyClick(grid.menu, Qt.Key.Key_Escape)
    assert not grid.menu.isVisible()
    grid.setCurrentRow(3)
    QTest.keyClick(grid, Qt.Key.Key_Menu)
    assert grid.menu.isVisible()
    assert not any(action(grid, name).isEnabled() for name in ("后移", "移到最后", "查看来源"))
    assert action(grid, "前移").isEnabled()
    grid.menu.close()
    popup(grid, 2)
    assert not action(grid, "查看来源").isEnabled()


def test_blank_area_and_stale_menu_never_apply_commands_to_another_item(grid: SwatchGrid) -> None:
    removed = []
    grid.remove.connect(lambda: removed.append(grid.currentRow()))
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.RightButton, pos=QPoint(400, 300))
    assert not grid.menu.isVisible() and grid.currentRow() == 0
    popup(grid, 1)
    delete = action(grid, "移除颜色")
    grid.setCurrentRow(2)
    assert not grid.menu.isVisible()
    delete.trigger()
    popup(grid, 0)
    grid.setEnabled(False)
    assert not grid.menu.isVisible()
    grid.setEnabled(True)
    delete.trigger()
    popup(grid, 3)
    grid.populate((SavedSwatch(uuid4(), "#FF6600", "橘", None),))
    assert not grid.menu.isVisible()
    delete.trigger()
    assert not removed
    popup(grid, 0)
    assert not any(action(grid, name).isEnabled() for name in ("前移", "后移", "移到最前", "移到最后"))
    grid.populate(())
    QTest.keyClick(grid, Qt.Key.Key_Menu)
    assert not grid.menu.isVisible()
