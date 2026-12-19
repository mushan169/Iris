"""Navigation buttons and virtual folders share one row highlight."""

from collections.abc import Iterator
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QHoverEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from iris.domain.folders import Folder
from iris.ui.folders import FolderPanel
from iris.ui.style import NAV_HOVER, NAV_SELECTED, NAV_SELECTED_HOVER, STYLE


@pytest.fixture
def panel() -> Iterator[FolderPanel]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    sidebar = FolderPanel(lambda: ())
    sidebar.setStyleSheet(STYLE)
    sidebar.resize(222, 640)
    parent = Folder(uuid4(), None, "人物", 123456)
    child = Folder(uuid4(), parent.id, "姿态与动态练习", 17)
    sidebar.populate((parent, child, *(Folder(uuid4(), None, f"练习 {i}", i) for i in range(40))))
    app.processEvents()
    try:
        yield sidebar
    finally:
        sidebar.close()
        sidebar.deleteLater()
        app.processEvents()


def check_row(widget: QWidget, center: int, color: str) -> None:
    image = widget.grab().toImage()
    scale = image.devicePixelRatio()
    # Sample both ends, outside the text, counts and branch icons.
    for x in (3, widget.width() - 4):
        assert image.pixelColor(round(x * scale), round(center * scale)).name() == color


def test_folder_hover_and_selection_match_navigation_buttons(panel: FolderPanel) -> None:
    tree = panel.tree
    view = tree.viewport()
    first = tree.topLevelItem(0)
    count = tree.visualRect(tree.indexFromItem(first, 1))
    QTest.mouseMove(panel.smart, panel.smart.rect().center())
    check_row(panel.smart, panel.smart.height() // 2, NAV_HOVER)
    check_row(panel.all_assets, panel.all_assets.height() // 2, NAV_SELECTED)
    arrow = QPoint(tree.indentation() // 2, count.center().y())
    QTest.mouseMove(view, arrow)
    check_row(view, arrow.y(), NAV_HOVER)
    # Deliver the exact count-column position even in a small virtual screen.
    point = count.center()
    QApplication.sendEvent(view, QHoverEvent(
        QEvent.Type.HoverMove, QPointF(point), QPointF(view.mapToGlobal(point)), QPointF(arrow),
    ))
    check_row(view, point.y(), NAV_HOVER)
    QTest.mouseMove(view, QPoint(34, count.center().y()))
    check_row(view, count.center().y(), NAV_HOVER)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=count.center())
    assert panel.folder_id == panel.folders[0].id and not panel.all_assets.isChecked()
    check_row(view, count.center().y(), NAV_SELECTED_HOVER)
    QTest.mouseMove(panel.boards, panel.boards.rect().center())
    check_row(view, count.center().y(), NAV_SELECTED)
    assert view.grab().toImage().pixelColor(0, 0).name() != NAV_SELECTED
    panel.trash.click()
    check_row(panel.trash, panel.trash.height() // 2, NAV_SELECTED)


def test_hover_stays_under_pointer_while_tree_scrolls(panel: FolderPanel) -> None:
    tree = panel.tree
    view = tree.viewport()
    row = tree.visualItemRect(tree.topLevelItem(2))
    QTest.mouseMove(view, row.center())
    before = tree.itemAt(row.center())
    tree.verticalScrollBar().setValue(row.height())
    QApplication.processEvents()
    assert tree.itemAt(row.center()) is not before
    check_row(view, row.center().y(), NAV_HOVER)
    color = view.grab().toImage()
    previous_y = tree.visualItemRect(before).center().y()
    assert color.pixelColor(4, round(previous_y * color.devicePixelRatio())).name() != NAV_HOVER


def test_branch_hit_target_and_large_counts(panel: FolderPanel) -> None:
    tree = panel.tree
    first = tree.topLevelItem(0)
    rect = tree.visualItemRect(first)
    assert tree.columnWidth(1) >= tree.fontMetrics().horizontalAdvance(first.text(1)) + 9
    point = QPoint(rect.left() - tree.indentation() // 2, rect.center().y())
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert not first.isExpanded()
    tree.setCurrentItem(first)
    QTest.keyClick(tree, Qt.Key.Key_Right)
    assert first.isExpanded()
    QTest.keyClick(tree, Qt.Key.Key_Down)
    assert panel.folder_id == panel.folders[1].id
