"""A board uses image centres in scene units, independently of the viewport zoom."""

from collections import deque
from dataclasses import replace
from functools import partial
from math import ceil, sqrt
from uuid import UUID, uuid4

from PySide6.QtCore import QPointF, QRectF, Qt, Signal, Slot
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsObject, QGraphicsScene, QGraphicsView, QStyleOptionGraphicsItem, QWidget,
)

from iris.domain.library import Library
from iris.services import ImageService, Raster
from iris.services.boards import BoardItem, MAX_COORDINATE, MAX_SCALE, MIN_SCALE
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
        self.item = item
        self.image = QPixmap()
        self.loading = item.status == "active"
        self.message = _PLACEHOLDERS.get(item.status, "载入中…")
        self.marker = QPixmap()
        if item.status in _PLACEHOLDERS:
            self.marker = icon("trash" if item.status == "trashed" else "image", _WARNING).pixmap(96)
            self.setToolTip("恢复素材后刷新参考板" if item.status == "trashed" else "已保留位置，可选中后移出")
        self._rect = QRectF(-_EDGE / 2, -_EDGE / 2, _EDGE, _EDGE)
        flag = self.GraphicsItemFlag
        self.setFlags(flag.ItemIsSelectable | flag.ItemIsMovable | flag.ItemSendsGeometryChanges)
        self.setPos(item.x, item.y)
        self.setScale(item.scale)
        self.setRotation(item.rotation)
        self.setZValue(item.z_order)
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def snapshot(self) -> BoardItem:
        return replace(
            self.item, x=self.x(), y=self.y(), scale=self.scale(),
            rotation=self.rotation(), z_order=int(self.zValue()),
        )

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

    def boundingRect(self) -> QRectF:
        return self._rect.adjusted(-2, -2, 2, 2)

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None,
    ) -> None:
        if self.image.isNull():
            painter.setBrush(QColor("#24262f"))
            painter.setPen(QPen(QColor("#525464"), 1.5, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(self._rect, 8, 8)
            if self.loading:
                painter.setPen(QColor("#9d9fab"))
                painter.drawText(self._rect, Qt.AlignmentFlag.AlignCenter, self.message)
            else:
                painter.drawPixmap(QRectF(-15, -28, 30, 30), self.marker, QRectF(self.marker.rect()))
                painter.setPen(QColor(_WARNING))
                painter.drawText(QRectF(-110, 6, 220, 28), Qt.AlignmentFlag.AlignCenter, self.message)
        else:
            painter.drawPixmap(self._rect, self.image, QRectF(self.image.rect()))
        if self.isSelected():
            outline = QPen(QColor("#c7b7ff"), 2)
            outline.setCosmetic(True)
            painter.setPen(outline)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._rect)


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
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setAccessibleName("参考板画布，拖动图片调整位置，拖动空白平移")
        self.pieces: dict[UUID, Piece] = {}
        self.images = ImageService(library)
        self.tasks = Tasks(self, 2)
        self.tasks.finished.connect(self._received, Qt.ConnectionType.QueuedConnection)
        self._revision = 0
        self._pending: deque[UUID] = deque()
        self._running = 0
        self._fitting = True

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
        if not self.pieces:
            painter.setPen(QColor("#b4b5c2"))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter,
                             "在素材库中选中图片，再打开参考板添加")
        painter.restore()

    def stop(self) -> None:
        self._revision += 1
        self.tasks.pool.clear()
        self._pending.clear()
        self._running = 0

    def load(self, items: tuple[BoardItem, ...]) -> None:
        self.stop()
        self.pieces.clear()
        self.scene().clear()
        self._insert(items)

    def _insert(self, items: tuple[BoardItem, ...]) -> None:
        for item in items:
            piece = Piece(item)
            self.pieces[item.id] = piece
            piece.changed.connect(self.edited)
            self.scene().addItem(piece)
            if piece.loading:
                self._pending.append(item.id)
        self._pump()
        self.fit()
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
        self._pump()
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

    def fit(self) -> None:
        self._fitting = True
        self.resetTransform()
        if self.pieces:
            bounds = self.scene().itemsBoundingRect().adjusted(-24, -24, 24, 24)
            self.fitInView(bounds, Qt.AspectRatioMode.KeepAspectRatio)
        else:
            self.centerOn(0, 0)
        self.scaled.emit(self.transform().m11())
        self.viewport().update()

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 ** (event.angleDelta().y() / 120)
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and self.scene().selectedItems():
            self.resize_pieces(factor)
        else:
            self._fitting = False
            zoom = self.transform().m11()
            ratio = min(12, max(0.0001, zoom * factor)) / zoom
            self.scale(ratio, ratio)
            self.scaled.emit(self.transform().m11())
        event.accept()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._fitting:
            self.fit()
