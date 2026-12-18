"""A virtualised grid. Only painted cells request a pixmap."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from PySide6.QtCore import QMimeData, QModelIndex, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QKeyEvent, QPainter, QPainterPath, QPen, QResizeEvent
from PySide6.QtWidgets import QLabel, QListView, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from iris.domain.library import Library
from iris.ui.asset_model import AssetModel

ASSET_MIME = "application/x-iris-asset-selection"


@dataclass(frozen=True, slots=True)
class AssetDrag:
    library: Library
    ids: tuple[UUID, ...]
    token: bytes


class TileDelegate(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return self.parent().gridSize()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        box = option.rect.adjusted(7, 8, -7, -30)
        tile = index.data(Qt.ItemDataRole.DecorationRole)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(box.toRectF(), 7, 7)
        painter.fillPath(shape, QColor("#2d2e36" if hover else "#22232a"))
        if tile:
            size = tile.size().scaled(box.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(box.topLeft(), size)
            target.moveCenter(box.center())
            painter.save()
            painter.setClipPath(shape)
            painter.drawPixmap(target, tile)
            painter.restore()
        else:
            error = index.data(Qt.ItemDataRole.UserRole)
            painter.setPen(QColor("#edb2a9" if error else "#878996"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, "无法读取" if error else "···")
        if selected or hover:
            painter.setPen(QPen(QColor("#bfadff" if selected else "#797b89"), 2 if selected else 1))
            painter.drawPath(shape)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#bfadff"))
            x, y = box.right() - 16, box.top() + 16
            painter.drawEllipse(x - 9, y - 9, 18, 18)
            painter.setPen(QPen(QColor("#241d3d"), 2))
            painter.drawLine(x - 4, y, x - 1, y + 3)
            painter.drawLine(x - 1, y + 3, x + 5, y - 3)
        painter.setPen(QColor("#cbbcff" if selected else "#c8c9d1"))
        label = QRect(box.left(), box.bottom() + 5, box.width(), 22)
        score = index.data(AssetModel.SCORE_ROLE)
        if score is not None and label.width() > 100:
            painter.setPen(QColor("#bfb0ff"))
            painter.drawText(label, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{score:.3f}")
            label.adjust(0, 0, -51, 0)
            painter.setPen(QColor("#cbbcff" if selected else "#c8c9d1"))
        text = option.fontMetrics.elidedText(index.data(), Qt.TextElideMode.ElideMiddle, label.width())
        alignment = Qt.AlignmentFlag.AlignCenter if score is None else (
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        )
        painter.drawText(label, alignment, text)
        painter.restore()


class AssetGrid(QListView):
    preview = Signal(int)
    drag_finished = Signal()

    def __init__(self, model: AssetModel) -> None:
        super().__init__()
        self._width = 216
        self.active_drag: AssetDrag | None = None
        self.setModel(model)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setDragDropMode(QListView.DragDropMode.DragOnly)
        self.setAcceptDrops(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSelectionMode(QListView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        # A stable gutter keeps a newly inserted row from changing the column count.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setItemDelegate(TileDelegate(self))
        self.setAccessibleName("素材网格")
        self.doubleClicked.connect(lambda index: self.preview.emit(index.row()))
        model.repaint_needed.connect(self.viewport().update)
        self.set_width(self._width)

    def startDrag(self, supportedActions: Qt.DropAction) -> None:
        model = self.model()
        if (self.active_drag or not model.library or model.trashed or not self.isEnabled()
                or not supportedActions & Qt.DropAction.CopyAction):
            return
        ids = tuple(model.asset(index.row()).id for index in self.selectedIndexes())
        if not ids:
            return
        selection = AssetDrag(model.library, ids, uuid4().bytes)
        # Only a single-use token leaves the grid. Never export paths or asset IDs.
        mime = QMimeData()
        mime.setData(ASSET_MIME, selection.token)
        drag = QDrag(self)
        drag.setMimeData(mime)
        badge = QLabel(f"{len(ids)} 张素材")
        badge.setStyleSheet("background: #bfadff; color: #241d3d; padding: 5px 10px; border-radius: 6px;")
        badge.adjustSize()
        drag.setPixmap(badge.grab())
        drag.setHotSpot(QPoint(-12, -12))
        self.active_drag = selection
        try:
            drag.exec(Qt.DropAction.CopyAction)
        finally:
            self.active_drag = None
            self.drag_finished.emit()

    def set_width(self, width: int) -> None:
        self._width = width
        # Qt's icon layout wraps the last cell when its right edge exactly
        # matches the viewport (e.g. four columns beside the folder panel).
        available = max(1, self.viewport().width() - 1)
        columns = max(1, round(available / width))
        cell = available // columns
        grid = QSize(cell, round(cell * 0.76) + 38)
        if grid != self.gridSize():
            self.setGridSize(grid)
        self.model().set_size("medium" if cell * self.devicePixelRatioF() > 256 else "small")

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.set_width(self._width)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            if self.currentIndex().isValid():
                self.preview.emit(self.currentIndex().row())
        elif event.key() == Qt.Key.Key_Escape:
            self.clearSelection()
        else:
            super().keyPressEvent(event)
