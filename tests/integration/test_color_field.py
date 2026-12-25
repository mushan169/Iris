"""HSV picking, dragging and gradient orientation at the current Qt scale."""

from collections.abc import Iterator

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget

from iris.ui.color_field import HueStrip, SaturationValue


@pytest.fixture
def fields() -> Iterator[tuple[SaturationValue, HueStrip]]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    window = QWidget()
    layout = QHBoxLayout(window)
    plane, strip = SaturationValue(), HueStrip()
    layout.addWidget(plane, 1)
    layout.addWidget(strip)
    window.show()
    app.processEvents()
    try:
        yield plane, strip
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_click_and_drag_in_resized_fields(fields: tuple[SaturationValue, HueStrip]) -> None:
    plane, strip = fields
    plane.setFixedSize(117, 135)
    strip.setFixedSize(16, 135)
    values, hues = [], []
    plane.picked.connect(lambda s, v: values.append((s, v)))
    strip.picked.connect(hues.append)
    plane.set_hsv(10, 255, 255)
    strip.set_hue(0)
    assert not values and not hues
    left = Qt.MouseButton.LeftButton
    for _ in range(2):
        QTest.mouseClick(plane, left, pos=plane.rect().topRight())
        QTest.mouseClick(strip, left, pos=strip.rect().bottomLeft())
    assert values == [(255, 255)] * 2 and hues == [0, 0]

    QTest.mousePress(plane, left, pos=QPoint(58, 67))
    assert values[-1] == (128, 128)
    QTest.mouseMove(plane, plane.rect().bottomLeft())
    assert values[-1] == (0, 0)
    QTest.mouseRelease(plane, left, pos=plane.rect().bottomLeft())
    QTest.mousePress(strip, left, pos=QPoint(8, 0))
    assert hues[-1] == 359
    QTest.mouseMove(strip, QPoint(8, 67))
    assert hues[-1] == 180
    QTest.mouseRelease(strip, left, pos=QPoint(8, 67))


def test_arrows_and_shift_preserve_hsv_components(fields: tuple[SaturationValue, HueStrip]) -> None:
    plane, strip = fields
    values, hues = [], []
    plane.picked.connect(lambda s, v: values.append((s, v)))
    strip.picked.connect(hues.append)
    plane.set_hsv(180, 252, 0)
    strip.set_hue(355)
    QTest.keyClick(plane, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(plane, Qt.Key.Key_Up)
    QTest.keyClick(plane, Qt.Key.Key_Left)
    QTest.keyClick(plane, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    assert values == [(255, 0), (255, 1), (254, 1), (254, 0)]
    QTest.keyClick(strip, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(strip, Qt.Key.Key_Down)
    assert hues == [359, 358]


def test_painted_gradients_follow_pick_coordinates(fields: tuple[SaturationValue, HueStrip]) -> None:
    plane, strip = fields
    plane.set_hsv(240, 128, 128)
    strip.set_hue(50)
    square = plane.grab().toImage()
    assert square.pixelColor(0, 0).red() >= 252
    assert square.pixelColor(square.width() - 1, 0).blue() >= 252
    assert square.pixelColor(square.width() - 1, 0).red() <= 3
    assert square.pixelColor(0, square.height() - 1).value() <= 3
    rainbow = strip.grab().toImage()
    for hue in (300, 240, 180, 120, 60):
        y = round((1 - hue / 359) * (rainbow.height() - 1))
        actual = rainbow.pixelColor(rainbow.width() // 2, y)
        expected = QColor.fromHsv(hue, 255, 255)
        assert all(abs(a - b) <= 8 for a, b in zip(actual.getRgb(), expected.getRgb()))
