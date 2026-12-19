"""A virtualised grid. Only painted cells request a pixmap."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from PySide6.QtCore import (
    QEvent, QMimeData, QModelIndex, QPersistentModelIndex, QPoint, QRect, QRectF, QSize, QSizeF, Qt, Signal,
)
from PySide6.QtGui import QColor, QDrag, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen, QResizeEvent
from PySide6.QtWidgets import QLabel, QListView, QStyle, QStyledItemDelegate, QStyleOptionViewItem

from iris.domain.library import Library
from iris.ui.asset_model import AssetModel
from iris.ui.gallery_layout import CAPTION, GAP, gallery_sizes

ASSET_MIME = "application/x-iris-asset-selection"


@dataclass(frozen=True, slots=True)
class AssetDrag:
    library: Library
    ids: tuple[UUID, ...]
    token: bytes


class TileDelegate(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return self.parent().cell_size(index.row())

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        pad = GAP // 2
        box = option.rect.adjusted(pad, pad, -pad, -pad - CAPTION)
        if box.isEmpty():
            return
        tile = index.data(Qt.ItemDataRole.DecorationRole)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        target = QRectF(box)
        if tile:
            target.setSize(QSizeF(tile.size()).scaled(target.size(), Qt.AspectRatioMode.KeepAspectRatio))
            target.moveCenter(QRectF(box).center())
        radius = min(5.0, target.width() / 4, target.height() / 4)
        shape = QPainterPath()
        shape.addRoundedRect(target, radius, radius)
        if tile:
            painter.save()
            painter.setClipPath(shape)
            if tile.hasAlphaChannel():
                painter.fillPath(shape, QColor("#24252c"))
            painter.drawPixmap(target, tile, QRectF(tile.rect()))
            painter.restore()
        else:
            painter.fillPath(shape, QColor("#24252c"))
            error = index.data(Qt.ItemDataRole.UserRole)
            painter.setPen(QColor("#edb2a9" if error else "#9698a6"))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, "无法读取" if error else "···")
        if selected or hover:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#bfadff" if selected else "#9294a3"), 2 if selected else 1))
            painter.drawRoundedRect(target.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)
        if selected and min(target.width(), target.height()) >= 36:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#bfadff"))
            x, y = round(target.right()) - 15, round(target.top()) + 15
            painter.drawEllipse(x - 9, y - 9, 18, 18)
            painter.setPen(QPen(QColor("#241d3d"), 2))
            painter.drawLine(x - 4, y, x - 1, y + 3)
            painter.drawLine(x - 1, y + 3, x + 5, y - 3)
        self._caption(painter, index, box, selected, hover)
        painter.restore()

    @staticmethod
    def _caption(painter: QPainter, index: QModelIndex, box: QRect, selected: bool, hover: bool) -> None:
        label = QRect(box.left(), box.bottom() + 7, box.width(), 19)
        painter.setPen(QColor("#d0c4ff" if selected else "#ffffff" if hover else "#e1e1e9"))
        name = index.data().replace("\n", " ").replace("\r", " ")
        text = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, label.width())
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, text)
        font = painter.font()
        font.setPixelSize(11)
        painter.setFont(font)
        label.translate(0, 18)
        w, h = index.model().display_size(index.row())
        dimensions = f"{w} × {h}"
        metrics = painter.fontMetrics()
        if metrics.horizontalAdvance(dimensions) > label.width():
            dimensions = f"{w}×{h}"
        score = index.data(AssetModel.SCORE_ROLE)
        if score is not None:
            both = f"{dimensions}   ·   {score:.3f}"
            dimensions = both if metrics.horizontalAdvance(both) <= label.width() else f"{score:.3f}"
        if metrics.horizontalAdvance(dimensions) <= label.width():
            painter.setPen(QColor("#bfb0ff" if score is not None else "#a3a4b1"))
            painter.drawText(label, Qt.AlignmentFlag.AlignCenter, dimensions)


class AssetGrid(QListView):
    preview = Signal(int)
    drag_finished = Signal()

    def __init__(self, model: AssetModel) -> None:
        super().__init__()
        self._width = 216
        self._sizes: list[QSize] = []
        self._anchor: tuple[QPersistentModelIndex, int] | None = None
        self.active_drag: AssetDrag | None = None
        self.setModel(model)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setDragDropMode(QListView.DragDropMode.DragOnly)
        self.setAcceptDrops(False)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSelectionMode(QListView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        # Reserve the scrollbar gutter so loading another page never changes the row width.
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setItemDelegate(TileDelegate(self))
        self.setAccessibleName("素材网格")
        self.doubleClicked.connect(lambda index: self.preview.emit(index.row()))
        model.repaint_needed.connect(self.viewport().update)
        model.modelReset.connect(self._reflow)
        model.rowsInserted.connect(self._reflow)
        model.orientation_changed.connect(self._relayout_images)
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

    def cell_size(self, row: int) -> QSize:
        model = self.model()
        if len(self._sizes) != model.rowCount():
            dimensions = (model.display_size(i) for i in range(model.rowCount()))
            # Qt wraps a cell whose right edge exactly matches the viewport.
            available = max(1, self.viewport().width() - 1)
            self._sizes = gallery_sizes(dimensions, available, round(self._width * 0.76))
        return self._sizes[row]

    def _reflow(self) -> None:
        self._sizes.clear()
        self.scheduleDelayedItemsLayout()

    def _remember_position(self) -> None:
        if self._anchor or not self._sizes or not self.isVisible():
            return
        index = self.currentIndex()
        viewport = self.viewport().rect()
        if not (index.isValid() and self.selectionModel().isSelected(index)
                and viewport.intersects(self.visualRect(index))):
            index = self.indexAt(QPoint(1, 1))
        if index.isValid():
            self._anchor = QPersistentModelIndex(index), self.visualRect(index).top()

    def doItemsLayout(self) -> None:
        anchor, self._anchor = self._anchor, None
        super().doItemsLayout()
        if anchor and anchor[0].isValid():
            index, top = anchor
            rect = self.visualRect(QModelIndex(index))
            # Keep the current image (or the first visible row) in view after
            # changing the number of images per line.
            top = max(CAPTION + 24 - rect.height(), min(top, self.viewport().height() - 24))
            scroll = self.verticalScrollBar()
            scroll.setValue(scroll.value() + rect.top() - top)

    def _relayout_images(self) -> None:
        self._remember_position()
        self._reflow()

    def set_width(self, width: int) -> None:
        self._remember_position()
        self._width = width
        self._update_resolution()
        self._reflow()

    def _update_resolution(self) -> None:
        self.model().set_size("medium" if self._width * self.devicePixelRatioF() > 256 else "small")

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.DevicePixelRatioChange and self.model() is not None:
            self._update_resolution()

    def resizeEvent(self, event: QResizeEvent) -> None:
        if event.size().width() != event.oldSize().width():
            self._remember_position()
            self._sizes.clear()
        super().resizeEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        # Right-clicking a selected tile must not collapse an extended selection.
        if event.button() == Qt.MouseButton.RightButton:
            index = self.indexAt(event.position().toPoint())
            if index.isValid():
                if not self.selectionModel().isSelected(index):
                    self.setCurrentIndex(index)
                self.setFocus()
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            if self.currentIndex().isValid():
                self.preview.emit(self.currentIndex().row())
        elif event.key() == Qt.Key.Key_Escape:
            self.clearSelection()
        else:
            super().keyPressEvent(event)
