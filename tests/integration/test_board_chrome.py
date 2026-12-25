"""Frameless window controls leave space for the reference canvas."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QWindow
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from iris.services import ImportService, LibraryService
from iris.ui.boards import BoardDialog


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll, timeout = QTimer(), QTimer()
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    poll.start(10)
    timeout.start(5000)
    loop.exec()
    poll.stop()
    timeout.stop()
    assert ready()


@pytest.fixture
def board(tmp_path: Path) -> Iterator[BoardDialog]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "参考板.irislib")
    dialog = BoardDialog(library, ())
    dialog.resize(650, 440)
    dialog.show()
    wait_for(lambda: not dialog.busy and dialog.board is not None)
    try:
        yield dialog
    finally:
        if dialog.isVisible():
            dialog._dirty = False
            dialog.reject()
            wait_for(lambda: not dialog.isVisible())
        dialog.deleteLater()
        app.processEvents()


def reveal(board: BoardDialog) -> None:
    viewport = board.canvas.viewport()
    QTest.mouseMove(viewport, QPoint(85, 90))
    QTest.mouseMove(viewport, QPoint(85, 7))
    wait_for(board.bar.isVisible)


def test_bar_auto_hides_without_moving_canvas(board: BoardDialog) -> None:
    assert board.windowFlags() & Qt.WindowType.FramelessWindowHint
    # Keep the slider under the simulated pointer even on the 225% offscreen display.
    board.resize(480, 320)
    before = board.canvas.viewportTransform()
    assert not board.bar.isVisible()
    assert board.canvas.size() == board.size()
    reveal(board)
    assert board.canvas.viewportTransform() == before and board.canvas.size() == board.size()
    assert board.menu_button.isVisible() and board.bar.pin.isVisible()
    QTest.mouseMove(board.bar.opacity, board.bar.opacity.rect().center())
    QTest.qWait(230)
    assert board.bar.isVisible()
    board.bar.opacity.setValue(54)
    assert board.windowOpacity() == pytest.approx(0.54, abs=0.01)
    QTest.mouseMove(board.canvas.viewport(), QPoint(120, 190))
    wait_for(board.bar.isHidden)
    assert board.canvas.viewportTransform() == before and not board._dirty
    board.resize(320, 220)
    reveal(board)
    assert board.bar.rect().contains(board.bar.close_button.geometry())
    assert board.bar.opacity.width() >= 60
    assert board.empty_guide.geometry().top() > board.bar.height()


def test_opacity_track_click_and_continuous_drag(board: BoardDialog) -> None:
    board.resize(480, 320)
    reveal(board)
    bar, slider = board.bar, board.bar.opacity
    before = board.canvas.viewportTransform()
    track = slider.geometry()
    assert bar.opacity_label.text() == "不透明度  100%"
    assert slider.toolTip() == "软件不透明度  100%"
    assert bar.opacity_label.geometry().right() < track.left() < track.right() < bar.pin.x()
    QTest.mouseClick(slider, Qt.MouseButton.LeftButton, pos=slider.rect().center())
    assert slider.value() == pytest.approx(60, abs=1)
    assert bar.opacity_label.text() == f"不透明度  {slider.value()}%"
    assert board.windowOpacity() == pytest.approx(slider.value() / 100, abs=0.01)

    # Start near the track edge and leave the bar while holding the button.
    QTest.mousePress(slider, Qt.MouseButton.LeftButton, pos=QPoint(1, 3))
    assert slider.isSliderDown() and slider.value() == 20
    assert board.windowOpacity() == pytest.approx(0.20, abs=0.01)
    outside = QPoint(slider.width() - 1, 80)
    QTest.mouseMove(slider, outside)
    QTest.qWait(230)
    assert bar.isVisible() and slider.geometry() == track
    assert slider.value() == 100 and board.windowOpacity() == 1
    QTest.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=outside)
    wait_for(bar.isHidden)
    assert board.canvas.viewportTransform() == before and not board._dirty


def test_opacity_readout_survives_narrow_window_pin_and_fullscreen(board: BoardDialog) -> None:
    board.resize(320, 220)
    reveal(board)
    bar = board.bar
    assert bar.opacity_label.text() == "100%"
    controls = (
        bar.menu, bar.opacity_label, bar.opacity, bar.pin, bar.minimize, bar.maximize, bar.close_button,
    )
    assert all(widget.isVisible() and bar.rect().contains(widget.geometry()) for widget in controls)
    assert all(a.geometry().right() < b.x() for a, b in zip(controls, controls[1:]))
    QTest.mouseClick(bar.opacity, Qt.MouseButton.LeftButton, pos=bar.opacity.rect().center())
    value = bar.opacity.value()
    assert value == pytest.approx(60, abs=1)
    assert bar.opacity_label.text() == f"{value}%" and f"{value}%" in bar.opacity.toolTip()
    bar.pin.click()
    assert board.windowOpacity() == pytest.approx(value / 100, abs=0.01)
    board._fullscreen()
    wait_for(board.isFullScreen)
    reveal(board)
    assert bar.opacity_label.text().endswith(f"{value}%")
    assert board.windowOpacity() == pytest.approx(value / 100, abs=0.01)
    board._fullscreen()
    wait_for(lambda: not board.isFullScreen())
    board.resize(650, 440)
    assert bar.opacity_label.text() == f"不透明度  {value}%"
    assert bar.opacity.value() == value and not board._dirty


def test_title_actions_and_shortcuts_share_state(board: BoardDialog) -> None:
    reveal(board)
    bar = board.bar
    bar.pin.click()
    assert bar.pin.isChecked() and board.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    board._pin()
    assert not bar.pin.isChecked() and not board.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    reveal(board)
    bar.maximize.click()
    wait_for(board.isMaximized)
    assert not any(grip.isVisible() for grip in bar.grips)
    QTest.mouseDClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(65, 18))
    wait_for(lambda: not board.isMaximized())
    assert all(grip.isVisible() for grip in bar.grips)
    board._fullscreen()
    wait_for(board.isFullScreen)
    bar.maximize.click()
    wait_for(lambda: not board.isFullScreen())
    bar.minimize.click()
    wait_for(board.isMinimized)
    board.showNormal()
    bar.close_button.click()
    wait_for(lambda: not board.isVisible())


def test_empty_guide_and_browser_state(board: BoardDialog, tmp_path: Path) -> None:
    requested = QSignalSpy(board.browse_requested)
    guide = board.empty_guide
    canvas = board.canvas
    assert guide.isVisible() and guide.geometry().center() == canvas.rect().center()
    canvas.centerOn(400, 300)
    assert guide.geometry().center() == canvas.rect().center()
    QTest.mouseClick(board.browse, Qt.MouseButton.LeftButton)
    assert requested.count() == 1
    board.set_browser_busy(True)
    board.browse.click()
    assert requested.count() == 1 and not board.browse.isEnabled()
    board.set_browser_busy(False)
    board.begin_import(QPointF(), 1)
    assert not board.browse.isEnabled() and not guide.isVisible()
    board.finish_import(None, "")
    assert guide.isVisible() and board.browse.isEnabled()
    image = tmp_path / "图片.png"
    with Image.new("RGB", (50, 20), "teal") as original:
        original.save(image)
    library = LibraryService().open(tmp_path / "参考板.irislib")
    asset = ImportService(library).import_file(image).operation.asset
    board.place((asset.id,), QPointF(400, 300))
    assert not guide.isVisible()
    board._menu(board.mapToGlobal(QPoint(120, 40)))
    browse = next(action for action in board.menu.actions() if "浏览" in action.text())
    board.menu.hide()
    browse.trigger()
    assert requested.count() == 2
    board.remove.click()
    assert guide.isVisible()


def test_drag_title_and_resize_corner_with_fallback(
    board: BoardDialog, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(QWindow, "startSystemResize", lambda self, edges: False)
    monkeypatch.setattr(QWindow, "startSystemMove", lambda self: False)
    reveal(board)
    before = board.pos()
    QTest.mousePress(board.bar, Qt.MouseButton.LeftButton, pos=QPoint(100, 20))
    QTest.mouseMove(board.bar, QPoint(123, 45))
    QTest.mouseRelease(board.bar, Qt.MouseButton.LeftButton, pos=QPoint(100, 20))
    assert board.pos() == before + QPoint(23, 25)
    grip = next(g for g in board.bar.grips if g.edges == Qt.Edge.BottomEdge | Qt.Edge.RightEdge)
    before = board.size()
    QTest.mousePress(grip, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    QTest.mouseMove(grip, QPoint(22, 32))
    QTest.mouseRelease(grip, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    assert board.width() == before.width() + 20 and board.height() == before.height() + 30
    assert board.canvas.size() == board.size() and not board._dirty
