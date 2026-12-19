"""A board uses image centres in scene units, independently of the viewport zoom."""

from collections import deque
from dataclasses import replace
from functools import partial
from math import ceil, sqrt
from typing import Literal
from uuid import UUID, uuid4

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal, Slot
from PySide6.QtGui import (
    QColor, QHelpEvent, QMouseEvent, QPainter, QPen, QPixmap, QResizeEvent, QWheelEvent,
)
from PySide6.QtWidgets import (
    QGraphicsObject, QGraphicsScene, QGraphicsView, QStyleOptionGraphicsItem, QToolTip, QWidget,
)

from iris.domain.library import Library
from iris.services import ImageService, Raster
from iris.services.boards import BoardItem, MAX_COORDINATE, MAX_SCALE, MIN_SCALE
from iris.ui.board_handles import Handles, ROTATE, TransformDrag
from iris.ui.style import icon
from iris.ui.tasks import Tasks, pixmap

_EDGE = 224
_PITCH = _EDGE + 22
_PLACEHOLDERS = {"missing": "素材已永久删除", "trashed": "素材在回收站"}
_WARNING = "#f7c7ab"


class Piece(QGraphicsObject):
    changed = Signal()

    def __init__(self, item: BoardItem) -> None:
        super().__init__()
        self._rect = QRectF(-_EDGE / 2, -_EDGE / 2, _EDGE, _EDGE)
        self.stretch_x = item.stretch_x
        self.stretch_y = item.stretch_y
        self.set_asset(item)
        flag = self.GraphicsItemFlag
        self.setFlags(flag.ItemIsSelectable | flag.ItemIsMovable | flag.ItemSendsGeometryChanges)
        self.setPos(item.x, item.y)
        self.setScale(item.scale)
        self.setRotation(item.rotation)
        self.setZValue(item.z_order)
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def set_asset(self, item: BoardItem) -> None:
        self.item = item
        self.image = QPixmap()
        self.loading = item.status == "active"
        self.message = _PLACEHOLDERS.get(item.status, "载入中…")
        self.marker = QPixmap()
        self.setToolTip("")
        if item.status in _PLACEHOLDERS:
            self.marker = icon("trash" if item.status == "trashed" else "image", _WARNING).pixmap(96)
            self.setToolTip("可从回收站恢复素材" if item.status == "trashed" else "已保留位置，可选中后移出")
        self.update()

    def snapshot(self) -> BoardItem:
        return replace(
            self.item, x=self.x(), y=self.y(), scale=self.scale(),
            rotation=self.rotation(), z_order=int(self.zValue()),
            stretch_x=self.stretch_x, stretch_y=self.stretch_y,
        )

    def set_stretch(self, x: float, y: float) -> None:
        if (x, y) != (self.stretch_x, self.stretch_y):
            self.prepareGeometryChange()
            self.stretch_x, self.stretch_y = x, y
            self.update()
            self.changed.emit()

    def received(self, image: Raster | None, error: str) -> None:
        self.loading = False
        if image is None:
            self.message = "无法读取图片"
            self.marker = icon("image", _WARNING).pixmap(96)
            self.setToolTip(error)
        else:
            self.image = pixmap(image)
            factor = _EDGE / max(image.width, image.height)
            w, h = image.width * factor, image.height * factor
            self.prepareGeometryChange()
            self._rect = QRectF(-w / 2, -h / 2, w, h)
        self.update()

    def itemChange(self, change: QGraphicsObject.GraphicsItemChange, value: object) -> object:
        kind = self.GraphicsItemChange
        if change == kind.ItemPositionChange and isinstance(value, QPointF):
            return QPointF(
                min(MAX_COORDINATE, max(-MAX_COORDINATE, value.x())),
                min(MAX_COORDINATE, max(-MAX_COORDINATE, value.y())),
            )
        if self.scene() and change in (
            kind.ItemPositionHasChanged, kind.ItemRotationHasChanged, kind.ItemScaleHasChanged,
        ):
            self.changed.emit()
        return super().itemChange(change, value)

    def image_rect(self) -> QRectF:
        width = self._rect.width() * abs(self.stretch_x)
        height = self._rect.height() * abs(self.stretch_y)
        return QRectF(-width / 2, -height / 2, width, height)

    def boundingRect(self) -> QRectF:
        return self.image_rect().adjusted(-2, -2, 2, 2)

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None,
    ) -> None:
        rect = self.image_rect()
        painter.save()
        if self.image.isNull():
            painter.setBrush(QColor("#24262f"))
            painter.setPen(QPen(QColor("#525464"), 1.5, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(rect, 8, 8)
            ratio = min(1, rect.width() / _EDGE, rect.height() / _EDGE)
            painter.scale(ratio, ratio)
            if self.loading:
                painter.setPen(QColor("#9d9fab"))
                painter.drawText(QRectF(-110, -14, 220, 28), Qt.AlignmentFlag.AlignCenter, self.message)
            else:
                painter.drawPixmap(QRectF(-15, -28, 30, 30), self.marker, QRectF(self.marker.rect()))
                painter.setPen(QColor(_WARNING))
                painter.drawText(QRectF(-110, 6, 220, 28), Qt.AlignmentFlag.AlignCenter, self.message)
        else:
            painter.scale(-1 if self.stretch_x < 0 else 1, -1 if self.stretch_y < 0 else 1)
            painter.drawPixmap(rect, self.image, QRectF(self.image.rect()))
        painter.restore()
        if self.isSelected():
            outline = QPen(QColor("#c7b7ff"), 2)
            outline.setCosmetic(True)
            painter.setPen(outline)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)


class BoardCanvas(QGraphicsView):
    edited = Signal()
    scaled = Signal(float)
    updated = Signal()

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.scene().setItemIndexMethod(QGraphicsScene.ItemIndexMethod.NoIndex)
        bound = MAX_COORDINATE + 10000
        self.setSceneRect(-bound, -bound, 2 * bound, 2 * bound)
        self.setBackgroundBrush(QColor("#14151a"))
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setMouseTracking(True)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setAccessibleName("参考板画布，拖动图片移动，拖角缩放，拖边拉伸，拖圆柄旋转，拖空白平移")
        self.pieces: dict[UUID, Piece] = {}
        self.images = ImageService(library)
        self.tasks = Tasks(self, 2)
        self.tasks.finished.connect(self._received, Qt.ConnectionType.QueuedConnection)
        self._revision = 0
        self._pending: deque[UUID] = deque()
        self._running = 0
        self._fit_pending = False
        self._drag: TransformDrag | None = None
        self.scene().selectionChanged.connect(self._selection_changed)
        self.edited.connect(self._cancel_fit)
        self.edited.connect(self.viewport().update)

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawBackground(painter, rect)
        painter.save()
        origin = self.mapFromScene(QPointF())
        painter.resetTransform()
        painter.setPen(QPen(QColor("#33353f"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPoints([
            QPointF(x, y) for x in range(origin.x() % 24, self.width(), 24)
            for y in range(origin.y() % 24, self.height(), 24)
        ])
        painter.restore()

    def _selection_changed(self) -> None:
        self._drag = None
        self.viewport().update()

    def _handles(self) -> Handles | None:
        selected = self.scene().selectedItems()
        if len(selected) == 1 and not selected[0].loading:
            return Handles.for_piece(selected[0], self.viewportTransform(), QRectF(self.viewport().rect()))
        return None

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        super().drawForeground(painter, rect)
        if handles := self._handles():
            handles.paint(painter)

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and isinstance(event, QHelpEvent):
            handles = self._handles()
            if handles and (grip := handles.hit(QPointF(event.pos()))) is not None:
                QToolTip.showText(event.globalPos(), handles.hint(grip), self.viewport())
                return True
        return super().viewportEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._cancel_fit()
            handles = self._handles()
            if handles and (grip := handles.hit(event.position())) is not None:
                start = self.viewportTransform().inverted()[0].map(event.position())
                self._drag = TransformDrag(handles.piece, grip, start)
                cursor = Qt.CursorShape.ClosedHandCursor if grip == ROTATE else handles.cursor(grip)
                self.viewport().setCursor(cursor)
                event.accept()
                return
        super().mousePressEvent(event)

    def _move_handle(self, event: QMouseEvent) -> None:
        assert self._drag is not None
        point = self.viewportTransform().inverted()[0].map(event.position())
        self._drag.move(point, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag:
            self._move_handle(event)
            return
        super().mouseMoveEvent(event)
        if not event.buttons() and (handles := self._handles()):
            if (grip := handles.hit(event.position())) is not None:
                self.viewport().setCursor(handles.cursor(grip))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag and event.button() == Qt.MouseButton.LeftButton:
            self._move_handle(event)
            self._drag = None
            self.viewport().unsetCursor()
            return
        super().mouseReleaseEvent(event)

    def stop(self) -> None:
        self._cancel_fit()
        self._drag = None
        self._revision += 1
        self.tasks.pool.clear()
        self._pending.clear()
        self._running = 0

    def load(self, items: tuple[BoardItem, ...]) -> None:
        self.stop()
        self.pieces.clear()
        self.scene().clear()
        self._insert(items)

    def _insert(self, items: tuple[BoardItem, ...], *, fit: bool = True) -> None:
        for item in items:
            piece = Piece(item)
            self.pieces[item.id] = piece
            piece.changed.connect(self.edited)
            self.scene().addItem(piece)
            if piece.loading:
                self._pending.append(item.id)
        self._pump()
        if fit:
            self.fit()
        else:
            self._cancel_fit()
            self.viewport().update()
        self.updated.emit()

    def append(self, ids: tuple[UUID, ...]) -> None:
        cols = min(len(ids), ceil(sqrt(len(ids) * 1.45)))
        base = self.scene().itemsBoundingRect()
        left = base.left() + _PITCH / 2 if self.pieces else 0
        top = base.bottom() + _PITCH / 2 + 12 if self.pieces else 0
        self._insert(tuple(
            BoardItem(uuid4(), key, left + (i % cols) * _PITCH, top + (i // cols) * _PITCH,
                      1.0, 0.0, len(self.pieces) + i)
            for i, key in enumerate(ids)
        ))

    def append_at(self, ids: tuple[UUID, ...], center: QPointF) -> None:
        if not ids:
            return
        cols = min(len(ids), ceil(sqrt(len(ids) * 1.45)))
        rows = ceil(len(ids) / cols)
        items = tuple(
            BoardItem(
                uuid4(), key,
                center.x() + (i % cols - (cols - 1) / 2) * _PITCH,
                center.y() + (i // cols - (rows - 1) / 2) * _PITCH,
                1.0, 0.0, len(self.pieces) + i,
            )
            for i, key in enumerate(ids)
        )
        self._insert(items, fit=False)
        self.scene().clearSelection()
        for item in items:
            self.pieces[item.id].setSelected(True)

    def update_assets(
        self, ids: tuple[UUID, ...], status: Literal["active", "trashed", "missing"],
    ) -> None:
        keys = set(ids)
        affected = [p for p in self.pieces.values() if p.item.asset_id in keys and p.item.status != status]
        if not affected:
            return
        # Discard stale worker results without reloading the board or changing selection.
        self.stop()
        for piece in affected:
            asset_id = None if status == "missing" else piece.item.asset_id
            piece.set_asset(replace(piece.item, status=status, asset_id=asset_id))
        self._pending.extend(p.item.id for p in self.pieces.values() if p.loading)
        self._pump()
        self.viewport().update()
        self.updated.emit()

    def _pump(self) -> None:
        # Limit outstanding requests and switch to 256 px thumbnails on large boards.
        size = "medium" if len(self.pieces) <= 64 else "small"
        while self._pending and self._running < 4:
            key = self._pending.popleft()
            piece = self.pieces.get(key)
            if piece and piece.item.asset_id:
                self._running += 1
                self.tasks.start((self._revision, key), partial(
                    self.images.thumbnail, piece.item.asset_id, size,
                ))

    @Slot(object, object, str)
    def _received(self, key: tuple[int, UUID], result: Raster | None, error: str) -> None:
        revision, identity = key
        if revision != self._revision:
            return
        self._running -= 1
        if piece := self.pieces.get(identity):
            piece.received(result, error)
            if piece.isSelected():
                self.viewport().update()
        self._pump()
        if self._fit_pending and not self._pending and not self._running:
            self.fit()
        self.updated.emit()

    def ordered(self) -> list[Piece]:
        return sorted(self.pieces.values(), key=lambda piece: piece.zValue())

    def _layers(self, items: list[Piece]) -> None:
        for z_order, piece in enumerate(items):
            piece.setZValue(z_order)
        self.edited.emit()

    def reorder(self, top: bool) -> None:
        self._layers(sorted(self.ordered(), key=lambda piece: piece.isSelected() == top))

    def remove_selected(self) -> None:
        for piece in self.scene().selectedItems():
            self.pieces.pop(piece.item.id)
            self.scene().removeItem(piece)
            piece.deleteLater()
        self._layers(self.ordered())
        self.updated.emit()
        self.viewport().update()

    def resize_pieces(self, factor: float) -> None:
        for piece in self.scene().selectedItems():
            piece.setScale(min(MAX_SCALE, max(MIN_SCALE, piece.scale() * factor)))

    def rotate_pieces(self, degrees: int) -> None:
        for piece in self.scene().selectedItems():
            angle = piece.rotation() + degrees
            piece.setRotation((angle + 180) % 360 - 180)

    def flip_selected(self, horizontal: bool) -> None:
        for piece in self.scene().selectedItems():
            x, y = piece.stretch_x, piece.stretch_y
            piece.set_stretch(-x if horizontal else x, y if horizontal else -y)

    def reset_selected(self) -> None:
        for piece in self.scene().selectedItems():
            piece.setScale(1)
            piece.setRotation(0)
            piece.set_stretch(1, 1)

    def _cancel_fit(self) -> None:
        self._fit_pending = False

    def fit(self) -> None:
        # Refine once the viewport and actual image sizes are known, unless
        # the user has already resized or adjusted the view.
        self._fit_pending = bool(self._running) or not self.isVisible()
        self.resetTransform()
        if self.pieces:
            bounds = self.scene().itemsBoundingRect().adjusted(-24, -24, 24, 24)
            self.fitInView(bounds, Qt.AspectRatioMode.KeepAspectRatio)
        else:
            self.centerOn(0, 0)
        self.scaled.emit(self.transform().m11())
        self.viewport().update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._drag:
            event.accept()
            return
        factor = 1.15 ** (event.angleDelta().y() / 120)
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and self.scene().selectedItems():
            self.resize_pieces(factor)
        else:
            self._cancel_fit()
            zoom = self.transform().m11()
            ratio = min(12, max(0.0001, zoom * factor)) / zoom
            self.scale(ratio, ratio)
            self.scaled.emit(self.transform().m11())
        event.accept()

    def resizeEvent(self, event: QResizeEvent) -> None:
        if self._fit_pending and not event.oldSize().isValid():
            # A board loaded before show() still used Qt's default viewport.
            super().resizeEvent(event)
            self.fit()
            return
        self._cancel_fit()
        # Qt still recentres a scene that fits inside the viewport at very
        # low zoom. Extend the scrollable area just beyond the visible edges.
        visible = self.mapToScene(self.viewport().rect().adjusted(-2, -2, 2, 2)).boundingRect()
        if not self.sceneRect().contains(visible):
            self.setSceneRect(self.sceneRect().united(visible))
        super().resizeEvent(event)
