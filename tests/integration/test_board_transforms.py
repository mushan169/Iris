"""Exercise viewport handles with synthetic asymmetric artwork and a temporary library."""

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QPointF, Qt, QTimer
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from iris.domain.library import Library
from iris.services import AssetService, ImportService, LibraryService
from iris.services.boards import MIN_SCALE, Board, BoardService
from iris.ui.board_canvas import BoardCanvas


def loaded(canvas: BoardCanvas) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(5000)
    canvas.updated.connect(loop.quit)
    while timer.isActive() and any(p.loading for p in canvas.ordered()):
        loop.exec()
    canvas.updated.disconnect(loop.quit)
    timer.stop()
    assert all(not p.image.isNull() for p in canvas.ordered())


@pytest.fixture
def board(tmp_path: Path) -> Iterator[tuple[Library, UUID, BoardCanvas]]:
    library = LibraryService().create(tmp_path / "变形.irislib")
    source = tmp_path / "左右.png"
    with Image.new("RGB", (120, 80), "red") as image:
        image.paste("blue", (60, 0, 120, 80))
        image.save(source)
    assert ImportService(library).import_file(source).status == "imported"
    key = AssetService(library).list_assets().items[0].id
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    canvas = BoardCanvas(library)
    canvas.resize(960, 720)
    canvas.show()
    try:
        canvas.append_at((key,), QPointF())
        loaded(canvas)
        yield library, key, canvas
    finally:
        canvas.stop()
        canvas.tasks.pool.waitForDone(5000)
        canvas.close()
        canvas.deleteLater()
        app.processEvents()


def drag(canvas: BoardCanvas, start: QPointF, end: QPointF, *, shift: bool = False) -> None:
    mouse = Qt.MouseButton.LeftButton
    modifiers = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    QTest.mousePress(canvas.viewport(), mouse, modifiers, start.toPoint())
    QTest.mouseMove(canvas.viewport(), end.toPoint(), 10)
    QTest.mouseRelease(canvas.viewport(), mouse, modifiers, end.toPoint())


def test_corner_scale_side_stretch_and_reopen(board: tuple[Library, UUID, BoardCanvas]) -> None:
    library, _, canvas = board
    piece = canvas.ordered()[0]
    canvas.rotate_pieces(30)
    canvas.scale(1.25, 1.25)
    canvas.centerOn(0, 0)
    edited = QSignalSpy(canvas.edited)
    points = canvas._handles().points
    anchor, corner = points[-1, -1], points[1, 1]
    drag(canvas, corner, corner + (corner - anchor) * 0.2)
    assert piece.scale() == pytest.approx(1.2, abs=0.005)
    assert (canvas._handles().points[-1, -1] - anchor).manhattanLength() < 0.01
    canvas.flip_selected(True)
    for axis in ((1, 0), (0, 1)):
        points = canvas._handles().points
        opposite = (-axis[0], -axis[1])
        start, fixed = points[axis], points[opposite]
        drag(canvas, start, start + (start - fixed) * 0.15)
        assert (canvas._handles().points[opposite] - fixed).manhattanLength() < 0.01
    assert piece.stretch_x == pytest.approx(-1.15, abs=0.005)
    assert piece.stretch_y == pytest.approx(1.15, abs=0.005)
    assert piece.scale() == pytest.approx(1.2, abs=0.005) and piece.rotation() == 30
    assert edited.count() > 0
    snapshot = piece.snapshot()
    service = BoardService(library)
    saved = service.save(Board(uuid4(), "轴向变形", 0, (snapshot,)))
    canvas.load(service.get(saved.id).items)
    loaded(canvas)
    assert canvas.ordered()[0].snapshot() == snapshot


def test_rotate_snap_mirror_and_reset(board: tuple[Library, UUID, BoardCanvas]) -> None:
    _, _, canvas = board
    piece = canvas.ordered()[0]

    def left_colour() -> str:
        image = canvas.viewport().grab().toImage()
        point = canvas.mapFromScene(-50, 0) * image.devicePixelRatio()
        return image.pixelColor(point).name()

    assert left_colour() == "#ff0000"
    canvas.flip_selected(True)
    assert left_colour() == "#0000ff"
    canvas.flip_selected(False)
    center = canvas.viewportTransform().map(piece.pos())
    drag(canvas, canvas._handles().points[0, 0], center + QPointF(90, -45))
    assert piece.rotation() == pytest.approx(63.4, abs=1)
    drag(canvas, canvas._handles().points[0, 0], center + QPointF(90, 10), shift=True)
    assert piece.rotation() == 90
    assert piece.pos() == QPointF() and piece.scale() == 1
    piece.setPos(26, 41)
    canvas.resize_pieces(1.5)
    canvas.reset_selected()
    assert piece.pos() == QPointF(26, 41)
    assert (piece.scale(), piece.stretch_x, piece.stretch_y, piece.rotation()) == (1, 1, 1, 0)


def test_small_window_keeps_rotate_visible_and_clamps_stretch(board: tuple[Library, UUID, BoardCanvas]) -> None:
    _, _, canvas = board
    piece = canvas.ordered()[0]
    canvas.resize(320, 240)
    canvas.fit()
    points = canvas._handles().points
    assert canvas.viewport().rect().contains(points[0, 0].toPoint())
    anchor = points[-1, 0]
    drag(canvas, points[1, 0], anchor - QPointF(10, 0))
    assert piece.stretch_x == MIN_SCALE and piece.stretch_y == 1
    fixed = piece.mapToScene(QPointF(piece.image_rect().left(), 0))
    assert (canvas.viewportTransform().map(fixed) - anchor).manhattanLength() < 0.01


def test_append_and_refresh_keep_view_and_layout(board: tuple[Library, UUID, BoardCanvas]) -> None:
    _, key, canvas = board
    canvas.scale(1.8, 1.8)
    canvas.centerOn(93, 47)
    view = canvas.viewportTransform()
    edited = QSignalSpy(canvas.edited)
    center = QPointF(110, 80)
    canvas.append_at((key, key), center)
    loaded(canvas)
    original, first, second = canvas.ordered()
    assert (first.pos() + second.pos()) / 2 == center
    assert first.isSelected() and second.isSelected() and not original.isSelected()
    assert canvas._handles() is None and edited.count() == 0
    canvas.flip_selected(True)
    canvas.rotate_pieces(-15)
    expected = [p.snapshot() for p in canvas.ordered()]
    count = edited.count()
    canvas.update_assets((key,), "trashed")
    assert all(p.image.isNull() for p in canvas.ordered())
    assert [p.snapshot() for p in canvas.ordered()] == [replace(p, status="trashed") for p in expected]
    canvas.update_assets((key,), "active")
    loaded(canvas)
    assert [p.snapshot() for p in canvas.ordered()] == expected
    # An older thumbnail may still be in transit after the status changes again.
    canvas.update_assets((key,), "trashed")
    canvas.update_assets((key,), "active")
    canvas.update_assets((key,), "missing")
    assert canvas.tasks.pool.waitForDone(5000)
    QApplication.processEvents()
    assert all(p.item.asset_id is None and p.item.status == "missing" and p.image.isNull()
               for p in canvas.ordered())
    assert first.isSelected() and second.isSelected() and not original.isSelected()
    assert canvas.viewportTransform() == view and edited.count() == count
