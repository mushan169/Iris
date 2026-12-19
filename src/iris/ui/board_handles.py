"""Screen-sized transform controls for one selected reference image."""

from dataclasses import dataclass
from math import atan2, copysign, degrees, hypot
from typing import TYPE_CHECKING

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QTransform

from iris.services.boards import MAX_SCALE, MIN_SCALE

if TYPE_CHECKING:
    from iris.ui.board_canvas import Piece


# Nonzero components name the sides controlled by a grip, in image-local axes.
Grip = tuple[int, int]
ROTATE = (0, 0)
_SIDES = ((0, -1), (1, 0), (0, 1), (-1, 0))
_CORNERS = ((-1, -1), (1, -1), (1, 1), (-1, 1))


def _length(vector: QPointF) -> float:
    return hypot(vector.x(), vector.y())


def _angle(vector: QPointF) -> float:
    return degrees(atan2(vector.y(), vector.x()))


@dataclass
class Handles:
    piece: "Piece"
    points: dict[Grip, QPointF]
    stem: QPointF

    @classmethod
    def for_piece(cls, piece: "Piece", transform: QTransform, viewport: QRectF) -> "Handles":
        transform = piece.deviceTransform(transform)
        rect = piece.image_rect()
        center = transform.map(QPointF())
        sides = {
            (x, y): transform.map(QPointF(x * rect.width() / 2, y * rect.height() / 2))
            for x, y in _SIDES
        }
        points: dict[Grip, QPointF] = {}
        width = _length(sides[1, 0] - center) * 2
        height = _length(sides[0, 1] - center) * 2
        # Leave room for dragging the image itself at low zoom.
        if min(width, height) >= 18:
            for x, y in _CORNERS:
                points[x, y] = sides[x, 0] + sides[0, y] - center
            for (x, y), point in sides.items():
                if (height if x else width) >= 40:
                    points[x, y] = point

        # Prefer the top. In a small floating window all four outer grips can be
        # clipped, so allow the rotation grip just inside the image as a fallback.
        safe = viewport.adjusted(11, 11, -11, -11)
        for distance in (29, 22, -29):
            for point in sides.values():
                offset = point - center
                tip = point + offset * (distance / max(_length(offset), 1e-9))
                if safe.contains(tip):
                    points[ROTATE] = tip
                    return cls(piece, points, point)
        return cls(piece, points, center)

    def paint(self, painter: QPainter) -> None:
        painter.save()
        painter.resetTransform()
        light = QColor("#e6deff")
        dark = QColor("#332e47")
        if (tip := self.points.get(ROTATE)) is not None:
            painter.setPen(QPen(light, 1.5))
            painter.drawLine(self.stem, tip)
            painter.setBrush(dark)
            painter.drawEllipse(tip, 10, 10)
            painter.drawArc(QRectF(tip.x() - 5, tip.y() - 5, 10, 10), 40 * 16, 285 * 16)
            arrow = tip + QPointF(4, -3)
            painter.drawLine(arrow, arrow + QPointF(-3, 0))
            painter.drawLine(arrow, arrow + QPointF(0, -3))
        painter.setBrush(light)
        painter.setPen(QPen(dark, 1.2))
        for grip, point in self.points.items():
            if grip == ROTATE:
                continue
            painter.save()
            painter.translate(point)
            painter.rotate(self.piece.rotation())
            x, y = grip
            w, h = (8, 8) if x and y else (6, 10) if x else (10, 6)
            painter.drawRoundedRect(QRectF(-w / 2, -h / 2, w, h), 1.5, 1.5)
            painter.restore()
        painter.restore()

    def hit(self, pos: QPointF) -> Grip | None:
        for grip, point in self.points.items():
            if _length(pos - point) <= (11 if grip == ROTATE else 8):
                return grip
        return None

    def cursor(self, grip: Grip) -> Qt.CursorShape:
        cursor = Qt.CursorShape
        if grip == ROTATE:
            return cursor.OpenHandCursor
        angle = self.piece.rotation() + _angle(QPointF(*grip))
        directions = (cursor.SizeHorCursor, cursor.SizeFDiagCursor, cursor.SizeVerCursor, cursor.SizeBDiagCursor)
        return directions[round(angle / 45) % 4]

    @staticmethod
    def hint(grip: Grip) -> str:
        if grip == ROTATE:
            return "拖动旋转，按住 Shift 以 15° 为步长旋转"
        x, y = grip
        if x and y:
            return "拖动等比缩放图片"
        return "拖动调整图片宽度" if x else "拖动调整图片高度"


class TransformDrag:
    """Measure from press time, preserving the opposite corner or edge."""

    def __init__(self, piece: "Piece", grip: Grip, start: QPointF) -> None:
        self.piece = piece
        self.grip = grip
        self.start = start
        self.center = piece.pos()
        self.initial = piece.snapshot()
        x, y = grip
        rect = piece.image_rect()
        self.span = piece.mapToScene(QPointF(x * rect.width(), y * rect.height())) - self.center

    def move(self, point: QPointF, snap: bool) -> None:
        original = self.initial
        if self.grip == ROTATE:
            delta = _angle(point - self.center) - _angle(self.start - self.center)
            angle = original.rotation + delta
            if snap:
                angle = round(angle / 15) * 15
            self.piece.setRotation((angle + 180) % 360 - 180)
            return

        # Project the pointer movement onto the initial diagonal or local axis.
        dot = QPointF.dotProduct
        ratio = 1 + dot(point - self.start, self.span) / dot(self.span, self.span)
        x, y = self.grip
        sx, sy = original.stretch_x, original.stretch_y
        before = original.scale if x and y else sx if x else sy
        size = copysign(min(MAX_SCALE, max(MIN_SCALE, abs(before) * ratio)), before)
        if x and y:
            self.piece.setScale(size)
        else:
            self.piece.set_stretch(size if x else sx, size if y else sy)
        self.piece.setPos(self.center + self.span * ((size / before - 1) / 2))
