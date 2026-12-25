"""Temporary selection in upright image pixels and its independent color readout."""

from functools import partial

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPen, QResizeEvent
from PySide6.QtWidgets import (
    QApplication, QGraphicsView, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolTip, QWidget,
)

from iris.domain.colors import MAX_COLORS
from iris.services import ColorSwatch, ImageRegion
from iris.ui.controls import button
from iris.ui.style import icon
from iris.ui.theme import themed_style


def _corners(rect: QRectF) -> tuple[QPointF, ...]:
    return rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()


class RegionView(QGraphicsView):
    """Keep the selection out of the scene so the overview still sees just the original."""

    region_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._selecting = False
        self._box = QRectF()
        self._anchor: QPointF | None = None
        self._move_offset: QPointF | None = None

    def set_selecting(self, enabled: bool) -> None:
        self._selecting = enabled
        mode = self.DragMode.NoDrag if enabled else self.DragMode.ScrollHandDrag
        self.setDragMode(mode)
        # Keep mouse tracking for AnchorUnderMouse when returning to pan mode.
        self.setMouseTracking(True)
        self.clear_region()

    def clear_region(self) -> None:
        self._box = QRectF()
        self._anchor = self._move_offset = None
        if self._selecting:
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self.viewport().update()
        self.region_changed.emit(None)

    def highlight(self, region: ImageRegion) -> None:
        """Show a saved region while retaining normal pan and zoom controls."""
        self._box = QRectF(region.left, region.top, region.right - region.left, region.bottom - region.top)
        self.viewport().update()

    def _pixel(self, pos: QPointF) -> QPointF:
        # viewportTransform already includes centering, zoom, scroll and the 1:1 DPI adjustment.
        point = self.viewportTransform().inverted()[0].map(pos)
        bounds = self.sceneRect()
        return QPointF(
            max(0, min(round(point.x()), bounds.width())),
            max(0, min(round(point.y()), bounds.height())),
        )

    def _handle(self, pos: QPointF) -> int | None:
        if self._box.isEmpty():
            return None
        rect = self.viewportTransform().mapRect(self._box)
        corners = _corners(rect)
        distances = [(corner - pos).manhattanLength() for corner in corners]
        if min(distances) <= min(11, (rect.width() + rect.height()) / 3):
            return distances.index(min(distances))
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._selecting or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        pos = event.position()
        point = self._pixel(pos)
        handle = self._handle(pos)
        if handle is not None:
            self._anchor = _corners(self._box)[(handle + 2) % 4]
        elif self.viewportTransform().mapRect(self._box).contains(pos):
            self._anchor = point
            self._move_offset = point - self._box.topLeft()
        else:
            self._anchor = point
            self._box = QRectF()
        self.region_changed.emit(None)
        self.viewport().update()
        event.accept()

    def _drag(self, pos: QPointF) -> None:
        point = self._pixel(pos)
        if self._move_offset is not None:
            origin = point - self._move_offset
            self._box.moveTo(
                max(0, min(origin.x(), self.sceneRect().width() - self._box.width())),
                max(0, min(origin.y(), self.sceneRect().height() - self._box.height())),
            )
        elif self._anchor is not None:
            self._box = QRectF(self._anchor, point).normalized()
        self.viewport().update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._selecting:
            super().mouseMoveEvent(event)
            return
        pos = event.position()
        if self._anchor is not None:
            self._drag(pos)
        else:
            handle = self._handle(pos)
            cursor = Qt.CursorShape.CrossCursor
            if handle is not None:
                cursor = Qt.CursorShape.SizeBDiagCursor if handle % 2 else Qt.CursorShape.SizeFDiagCursor
            elif self.viewportTransform().mapRect(self._box).contains(pos):
                cursor = Qt.CursorShape.SizeAllCursor
            self.viewport().setCursor(cursor)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._anchor is None or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        self._drag(event.position())
        self._anchor = self._move_offset = None
        if not self._box.isEmpty():
            self.region_changed.emit(ImageRegion(*map(round, self._box.getCoords())))
        event.accept()

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        if self._box.isEmpty():
            return
        painter.save()
        painter.resetTransform()
        transform = self.viewportTransform()
        box = transform.mapRect(self._box)
        shade = QPainterPath()
        shade.addRect(transform.mapRect(self.sceneRect()))
        shade.addRect(box)
        painter.fillPath(shade, QColor(9, 8, 20, 120))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        dark, light = QColor("#332e47"), QColor("#eee9ff")
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for color, width in ((dark, 3), (light, 1.5)):
            painter.setPen(QPen(color, width))
            painter.drawRect(box)
        if self._selecting:
            painter.setPen(QPen(dark, 1))
            painter.setBrush(light)
            for corner in _corners(box):
                painter.drawRoundedRect(QRectF(corner.x() - 4, corner.y() - 4, 8, 8), 1.5, 1.5)
        painter.restore()


class RegionBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("regionBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        themed_style(self, """
            QWidget#regionBar { background: #1e1f25; border-top: 1px solid #34353e; }
            QWidget#regionBar QLabel { color: #cac8d9; font-size: 12px; }
            QWidget#regionBar QPushButton { padding: 0 3px; font-size: 12px; min-height: 36px; }
            QWidget#regionBar QPushButton#swatch { padding: 0; }
            QWidget#regionBar QPushButton#regionSearch:enabled {
                background: #39314e; color: #e1d8ff; border-color: #66578a;
            }
            QWidget#regionBar QPushButton#regionSearch:hover:enabled {
                background: #51436c; border-color: #b9a7ff;
            }
        """)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(4)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.status, 1)
        self.palette: tuple[ColorSwatch, ...] = ()
        self.swatches: list[QPushButton] = []
        for index in range(MAX_COLORS):
            chip = button("", "swatch", "swatch")
            chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            chip.setMaximumWidth(104)
            chip.clicked.connect(partial(self._copy, index))
            row.addWidget(chip, 10)
            self.swatches.append(chip)
        self.reset = QPushButton("重选")
        self.reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset.setFixedWidth(48)
        self.reset.setToolTip("清空选区，重新框选")
        row.addWidget(self.reset)
        self.board = button("放入参考板", "board")
        self.board.setAccessibleName("将选区放入参考板")
        self.board.setToolTip("将选区放入当前参考板，未打开参考板时新建草稿。按 Ctrl+S 保存布局")
        row.addWidget(self.board)
        self.search = button("局部搜图", "spark", "regionSearch")
        self.search.setFixedWidth(92)
        row.addWidget(self.search)
        self.search_notice = QLabel()
        self.search_notice.setTextFormat(Qt.TextFormat.PlainText)
        self.search_notice.setWordWrap(True)
        self.search_notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.search_notice.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.search_notice.setStyleSheet("""
            background: rgba(36, 33, 50, 240); color: #f0edff; padding: 8px 14px;
            border: 1px solid #746395; border-radius: 8px;
        """)
        self.display(None)
        self.hide()

    def search_status(self, busy: bool, message: str) -> None:
        self.board.setEnabled(bool(self.palette) and not busy)
        self.search.setText("取消搜图" if busy else "局部搜图")
        self.search.setIcon(icon("close" if busy else "spark", "#d6c9ff"))
        self.search.setToolTip("取消本次搜图并保留选区" if busy else
                               "使用「AI 搜图」中的本地模型和当前筛选查找相似整图，排除来源素材")
        self.search_notice.setText(message)
        self._size_notice()
        self.search_notice.setVisible(bool(message))

    def _size_notice(self) -> None:
        notice = self.search_notice
        if notice.text():
            width = min(self.width() - 32, notice.fontMetrics().horizontalAdvance(notice.text()) + 40)
            notice.setFixedSize(width, notice.heightForWidth(width))

    def display(
        self, region: ImageRegion | None, palette: tuple[ColorSwatch, ...] | None = None, error: str = "",
    ) -> None:
        self.palette = palette or ()
        self.reset.setEnabled(region is not None)
        self.search.setEnabled(bool(self.palette))
        self.search_status(False, "")
        if region is None:
            message = "在图上拖动框选，松开后提色    ·    Esc 退出"
        elif palette is None:
            message = error or "正在提取选区主色…"
        elif not palette:
            message = "选区内没有可见像素，请重新框选。"
        else:
            message = f"选区主色\n{region.right - region.left} × {region.bottom - region.top}"
        self.status.setText(message)
        self.status.setToolTip(message if not palette else "拖动框内移动，拖动四角缩放，单击色块复制 HEX")
        self.status.setMinimumWidth(self.status.sizeHint().width() if palette else 0)
        for i, chip in enumerate(self.swatches):
            chip.setVisible(i < len(self.palette))
            if i < len(self.palette):
                color = self.palette[i]
                chip.setIcon(icon("swatch", color.hex))
                label = f"{color.hex}   {color.weight:.2%}"
                chip.setToolTip(f"{label}   ·   点击复制 HEX")
                chip.setAccessibleName(f"复制选区主色 {label}")
        self._labels()

    def _labels(self) -> None:
        row = self.layout()
        narrow = self.width() < 620
        inset = 6 if narrow else 10
        row.setContentsMargins(inset, 8, inset, 8)
        row.setSpacing(2 if narrow else 4)
        self.board.setText("上板" if narrow else "放入参考板")
        self.board.setFixedWidth(58 if narrow else 102)
        self.reset.setFixedWidth(40 if narrow else 48)
        self.search.setFixedWidth(84 if narrow else 92)
        margins = row.contentsMargins()
        available = self.width() - margins.left() - margins.right() - self.reset.width() - self.search.width()
        available -= self.board.width() + row.spacing() * (len(self.palette) + 3)
        compact = bool(self.palette) and available - self.status.minimumWidth() < 64 * len(self.palette)
        self.status.setVisible(not compact)
        if not compact:
            available -= self.status.minimumWidth()
        for chip, color in zip(self.swatches, self.palette):
            percent = f"{color.weight:.0%}" if color.weight >= .01 else "<1%"
            chip.setText(f"{color.hex}\n{percent}" if available >= 96 * len(self.palette) else percent)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._labels()
        self._size_notice()

    def _copy(self, index: int) -> None:
        if index < len(self.palette):
            chip = self.swatches[index]
            code = self.palette[index].hex
            QApplication.clipboard().setText(code)
            QToolTip.showText(chip.mapToGlobal(chip.rect().center()), f"已复制 {code}", chip)
