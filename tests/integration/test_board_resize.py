"""Resizing a reference board changes the visible area, not its image positions."""

from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from iris.services import BoardItem, ImportService, LibraryService
from iris.ui.board_canvas import BoardCanvas


@pytest.fixture
def board(tmp_path: Path) -> Iterator[tuple[BoardCanvas, UUID]]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "窗口.irislib")
    source = tmp_path / "宽幅.png"
    with Image.new("RGB", (160, 40), "teal") as image:
        image.save(source)
    result = ImportService(library).import_file(source)
    assert result.operation and result.status == "imported"
    canvas = BoardCanvas(library)
    canvas.resize(850, 420)
    canvas.show()
    try:
        yield canvas, result.operation.asset.id
    finally:
        canvas.stop()
        canvas.tasks.pool.waitForDone(5000)
        canvas.close()
        canvas.deleteLater()
        app.processEvents()


def loaded(canvas: BoardCanvas) -> None:
    loop = QEventLoop()
    timer = QTimer(loop, singleShot=True, interval=5000)
    timer.timeout.connect(loop.quit)
    canvas.updated.connect(loop.quit)
    timer.start()
    while timer.isActive() and any(piece.loading for piece in canvas.ordered()):
        loop.exec()
    canvas.updated.disconnect(loop.quit)
    assert all(not piece.image.isNull() for piece in canvas.ordered())


def assert_fixed(canvas: BoardCanvas) -> None:
    view = canvas.viewportTransform()
    layout = tuple(p.snapshot() for p in canvas.ordered())
    edited, scaled = QSignalSpy(canvas.edited), QSignalSpy(canvas.scaled)
    for width, height in ((510, 360), (1101, 645), (320, 220)):
        canvas.resize(width, height)
        QApplication.processEvents()
        assert canvas.viewportTransform() == view
        assert tuple(p.snapshot() for p in canvas.ordered()) == layout
    assert edited.count() == scaled.count() == 0


def test_initial_fit_uses_the_first_visible_viewport(board: tuple[BoardCanvas, UUID]) -> None:
    canvas, _ = board
    canvas.hide()
    canvas.resize(320, 220)
    canvas.load((BoardItem(uuid4(), None, 60, 85, 1, 0, 0, "missing"),))
    canvas.show()
    QApplication.processEvents()
    bounds = canvas.mapFromScene(canvas.scene().itemsBoundingRect()).boundingRect()
    assert canvas.viewport().rect().contains(bounds)
    assert_fixed(canvas)


def test_open_and_fit_keep_images_at_the_same_pixels_on_resize(board: tuple[BoardCanvas, UUID]) -> None:
    canvas, key = board
    canvas.load((
        BoardItem(uuid4(), key, -80, 230, 1.3, -10, 0),
        BoardItem(uuid4(), key, 220, 145, 0.8, 20, 1, stretch_x=-1.2),
    ))
    loaded(canvas)
    original = canvas.transform()
    assert_fixed(canvas)
    canvas.fit()
    assert canvas.transform() != original
    bounds = canvas.mapFromScene(canvas.scene().itemsBoundingRect()).boundingRect()
    assert canvas.viewport().rect().contains(bounds)
    assert_fixed(canvas)


@pytest.mark.parametrize("steps", [1, -100])
def test_wheel_and_pan_preserve_view_on_resize(board: tuple[BoardCanvas, UUID], steps: int) -> None:
    canvas, key = board
    canvas.append_at((key,), QPointF())
    loaded(canvas)
    view = canvas.viewport()
    start = QPoint(45, 70)
    before = canvas.mapFromScene(QPointF())
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, start + QPoint(60, 35), 10)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=start + QPoint(60, 35))
    assert canvas.mapFromScene(QPointF()) == before + QPoint(60, 35)
    wheel = QWheelEvent(
        QPointF(start), QPointF(view.mapToGlobal(start)), QPoint(), QPoint(0, 120 * steps),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.ScrollUpdate, False,
    )
    QApplication.sendEvent(view, wheel)
    assert canvas.transform().m11() == pytest.approx(1.15 if steps == 1 else 0.0001)
    assert_fixed(canvas)


def test_last_thumbnail_cannot_undo_resize(board: tuple[BoardCanvas, UUID]) -> None:
    canvas, key = board
    canvas.append((key,))
    # Queued worker results cannot run until we return to the GUI event loop.
    assert canvas.ordered()[0].loading
    view = canvas.viewportTransform()
    canvas.resize(960, 390)
    loaded(canvas)
    assert canvas.viewportTransform() == view
    canvas.fit()
    assert canvas.viewportTransform() != view
