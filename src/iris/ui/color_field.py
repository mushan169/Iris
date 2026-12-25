"""Immediate HSV controls for the colour search popup."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QLinearGradient, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget


def _limit(value: int, maximum: int) -> int:
    return min(maximum, max(0, value))


class _Field(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._hue = 0

    def _pick(self, at: QPointF) -> None:
        raise NotImplementedError

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pick(event.position())
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._pick(event.position())
        else:
            super().mouseMoveEvent(event)


class SaturationValue(_Field):
    picked = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName("饱和度与明度")
        self.setAccessibleDescription("左右调节饱和度，上下调节明度，按住 Shift 加快")
        self._saturation = 255
        self._value = 255

    def sizeHint(self) -> QSize:
        return QSize(200, 200)

    def set_hsv(self, hue: int, saturation: int, value: int) -> None:
        self._hue, self._saturation, self._value = hue, saturation, value
        self.update()

    def _select(self, saturation: int, value: int) -> None:
        self.set_hsv(self._hue, _limit(saturation, 255), _limit(value, 255))
        self.picked.emit(self._saturation, self._value)

    def _pick(self, at: QPointF) -> None:
        self._select(
            round(at.x() * 255 / max(1, self.width() - 1)),
            round(255 - at.y() * 255 / max(1, self.height() - 1)),
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        directions = {
            Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0),
            Qt.Key.Key_Down: (0, -step), Qt.Key.Key_Up: (0, step),
        }
        if event.key() in directions:
            dx, dy = directions[event.key()]
            self._select(self._saturation + dx, self._value + dy)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        saturation = QLinearGradient(0.5, 0, w - 0.5, 0)
        saturation.setColorAt(0, Qt.GlobalColor.white)
        saturation.setColorAt(1, QColor.fromHsv(self._hue, 255, 255))
        shade = QLinearGradient(0, 0.5, 0, h - 0.5)
        shade.setColorAt(0, Qt.GlobalColor.transparent)
        shade.setColorAt(1, Qt.GlobalColor.black)
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), saturation)
            painter.fillRect(self.rect(), shade)
            # Keep the entire ring inside the field even for white, black and pure hues.
            x = 0.5 + self._saturation * (w - 1) / 255
            y = 0.5 + (255 - self._value) * (h - 1) / 255
            center = QPointF(max(7, min(w - 7, x)), max(7, min(h - 7, y)))
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor.fromHsv(self._hue, self._saturation, self._value))
            painter.setPen(QPen(QColor(0, 0, 0, 200), 3))
            painter.drawEllipse(center, 5, 5)
            painter.setPen(QPen(Qt.GlobalColor.white, 1.5))
            painter.drawEllipse(center, 5, 5)


class HueStrip(_Field):
    picked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName("色相")
        self.setAccessibleDescription("上下调节色相，按住 Shift 加快")

    def sizeHint(self) -> QSize:
        return QSize(18, 200)

    def set_hue(self, hue: int) -> None:
        self._hue = hue
        self.update()

    def _select(self, hue: int) -> None:
        self.set_hue(_limit(hue, 359))
        self.picked.emit(self._hue)

    def _pick(self, at: QPointF) -> None:
        self._select(round(359 - at.y() * 359 / max(1, self.height() - 1)))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        if event.key() == Qt.Key.Key_Up:
            self._select(self._hue + step)
        elif event.key() == Qt.Key.Key_Down:
            self._select(self._hue - step)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        w, h = self.width(), self.height()
        rainbow = QLinearGradient(0, 0.5, 0, h - 0.5)
        for hue in (359, 300, 240, 180, 120, 60, 0):
            rainbow.setColorAt(1 - hue / 359, QColor.fromHsv(hue, 255, 255))
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(rainbow)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(QRectF(self.rect()), 3, 3)
            y = max(2, min(h - 2, 0.5 + (359 - self._hue) * (h - 1) / 359))
            painter.fillRect(QRectF(0, y - 2, w, 4), QColor(0, 0, 0, 165))
            painter.fillRect(QRectF(0, y - 1, w, 2), Qt.GlobalColor.white)
