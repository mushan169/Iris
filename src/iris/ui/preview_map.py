"""A small, pannable overview of the original already decoded for preview."""

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsView, QWidget


class PreviewMap(QWidget):
    _PADDING = 6
    _MARGIN = 12

    def __init__(self, canvas: QGraphicsView) -> None:
        super().__init__(canvas.viewport())
        self.canvas = canvas
        self.at_top = False
        self._thumbnail = QPixmap()
        self._key: tuple[int, int, int] | None = None
        self._projection = QTransform()
        self._frame = QRectF()
        self._offset: QPointF | None = None
        self.setAccessibleName("原图导航")
        self.setToolTip("单击定位，拖动白框平移原图")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        canvas.viewport().installEventFilter(self)
        for bar in (canvas.horizontalScrollBar(), canvas.verticalScrollBar()):
            bar.valueChanged.connect(self.refresh)
        self.hide()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.DevicePixelRatioChange):
            # QGraphicsView recomputes the scroll ranges after this filter.
            QTimer.singleShot(0, self, self.refresh)
        return False

    def refresh(self) -> None:
        viewport = self.canvas.viewport().rect()
        items = self.canvas.scene().items()
        item = items[0] if items else None
        bounds = item.sceneBoundingRect() if isinstance(item, QGraphicsPixmapItem) else QRectF()
        if bounds.isEmpty():
            self._thumbnail = QPixmap()
            self._key = None
        bars = self.canvas.horizontalScrollBar(), self.canvas.verticalScrollBar()
        if (bounds.isEmpty() or min(viewport.width(), viewport.height()) < 96
                or not any(bar.maximum() > bar.minimum() for bar in bars)):
            self._offset = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.hide()
            return

        factor = min(min(144, viewport.width() / 4) / bounds.width(),
                     min(144, viewport.height() / 4) / bounds.height())
        width, height = max(1, round(bounds.width() * factor)), max(1, round(bounds.height() * factor))
        pad = self._PADDING
        self.resize(width + 2 * pad, height + 2 * pad)
        top = self._MARGIN if self.at_top else viewport.height() - self.height() - self._MARGIN
        self.move(viewport.width() - self.width() - self._MARGIN, top)
        self._projection = QTransform().translate(pad, pad).scale(width / bounds.width(), height / bounds.height())
        self._projection.translate(-bounds.left(), -bounds.top())
        visible = self.canvas.viewportTransform().inverted()[0].mapRect(QRectF(viewport))
        self._frame = self._projection.mapRect(bounds.intersected(visible))

        # QPixmap is implicitly shared. Only keep a display-sized reduction when panning.
        image = item.pixmap()
        ratio = self.devicePixelRatioF()
        key = image.cacheKey(), round(width * ratio), round(height * ratio)
        if key != self._key:
            self._key = key
            self._thumbnail = image.scaled(
                key[1], key[2], Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation,
            )
        self.show()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        pad = self._PADDING
        bounds = QRectF(self.rect())
        picture = bounds.adjusted(pad, pad, -pad, -pad)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor(255, 255, 255, 44))
            painter.setBrush(QColor(18, 19, 23, 220))
            painter.drawRoundedRect(bounds.adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            painter.drawPixmap(picture, self._thumbnail, QRectF(self._thumbnail.rect()))
            shade = QPainterPath()
            shade.addRect(picture)
            shade.addRect(self._frame)
            painter.fillPath(shade, QColor(0, 0, 0, 106))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#f4f4fa"), 1.3))
            painter.drawRoundedRect(self._frame, 3, 3)

    def _pan(self, point: QPointF) -> None:
        if self._offset is not None:
            self.canvas.centerOn(self._projection.inverted()[0].map(point - self._offset))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            point = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._frame.contains(point):
                self._offset = point - self._frame.center()
            else:
                self._offset = QPointF()
                self._pan(point)
        else:
            event.ignore()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._pan(event.position())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pan(event.position())
            self._offset = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
