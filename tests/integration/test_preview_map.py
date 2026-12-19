"""Exercise the overview using a single synthetic pixmap and real Qt scrolling."""

from collections.abc import Iterator

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.ui.preview import Canvas
from iris.ui.preview_map import PreviewMap


@pytest.fixture
def viewer() -> Iterator[tuple[Canvas, PreviewMap]]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    canvas = Canvas()
    overview = PreviewMap(canvas)
    canvas.scaled.connect(overview.refresh)
    canvas.resize(412, 314)
    canvas.show()
    image = QPixmap(920, 690)
    image.fill(Qt.GlobalColor.red)
    item = canvas.scene().addPixmap(image)
    canvas.setSceneRect(item.boundingRect())
    canvas.fit()
    app.processEvents()
    try:
        yield canvas, overview
    finally:
        canvas.close()
        canvas.deleteLater()
        app.processEvents()


def test_only_shows_when_image_overflows_and_clears(viewer: tuple[Canvas, PreviewMap]) -> None:
    canvas, overview = viewer
    assert not overview.isVisible()
    canvas.zoom(canvas.devicePixelRatioF())
    assert overview.isVisible()
    assert overview.parentWidget() == canvas.viewport()
    canvas.resize(950, 740)
    QApplication.processEvents()
    assert not overview.isVisible()
    canvas.resize(274, 720)
    QApplication.processEvents()
    assert overview.isVisible()
    assert canvas.viewport().rect().contains(overview.geometry())
    assert overview.width() < canvas.viewport().width() / 3
    assert overview._frame.height() == overview.height() - 2 * overview._PADDING
    canvas.fit()
    assert not overview.isVisible()
    canvas.zoom(canvas.devicePixelRatioF())
    assert overview.isVisible()
    canvas.scene().clear()
    overview.refresh()
    assert not overview.isVisible() and overview._thumbnail.isNull()


def test_click_drag_and_scroll_keep_map_pinned(viewer: tuple[Canvas, PreviewMap]) -> None:
    canvas, overview = viewer
    canvas.zoom(canvas.devicePixelRatioF())
    canvas.centerOn(canvas.sceneRect().center())
    origin = overview.pos()
    frame = overview._frame
    assert frame.width() == pytest.approx(
        (overview.width() - 2 * overview._PADDING) * canvas.viewport().width() / 920,
    )
    # The current viewport is unshaded, with the remainder of the image dimmed.
    image = overview.grab().toImage()
    assert image.pixelColor(frame.center().toPoint() * image.devicePixelRatio()).red() == 255
    assert 0 < image.pixelColor(QPoint(12, 12) * image.devicePixelRatio()).red() < 200

    start = frame.center().toPoint() + QPoint(5, 3)
    end = start + QPoint(13, 11)
    QTest.mousePress(overview, Qt.MouseButton.LeftButton, pos=start)
    assert overview._frame == frame
    QTest.mouseMove(overview, end, 10)
    QTest.mouseRelease(overview, Qt.MouseButton.LeftButton, pos=end)
    shift = overview._frame.center() - frame.center()
    assert (shift - QPointF(end - start)).manhattanLength() < 0.25
    assert overview.pos() == origin

    QTest.mouseClick(overview, Qt.MouseButton.LeftButton, pos=QPoint(8, 8))
    bars = canvas.horizontalScrollBar(), canvas.verticalScrollBar()
    assert all(bar.value() == bar.minimum() for bar in bars)
    assert overview._frame.topLeft() == QPointF(overview._PADDING, overview._PADDING)
    for bar in bars:
        bar.setValue(bar.maximum())
    QApplication.processEvents()
    assert overview.pos() == origin
    assert overview._frame.right() == pytest.approx(overview.width() - overview._PADDING)
    assert overview._frame.bottom() == pytest.approx(overview.height() - overview._PADDING)
