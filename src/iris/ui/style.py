"""Shared colours and original vector artwork for the desktop browser."""

from functools import lru_cache
from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor, QIcon, QIconEngine, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
)

from iris.ui.theme import ui_color

NAV_HOVER = "#303139"
NAV_SELECTED = "#3c3753"
NAV_SELECTED_HOVER = "#47405f"
NAV_FOCUS = "#a796e4"

_NAVIGATION = f"""
QPushButton#folderLink, QPushButton#folderTool {{
    color: #d6d6e2; background: transparent; border: 1px solid transparent; border-radius: 7px;
}}
QPushButton#folderLink {{ text-align: left; padding: 0 3px 0 14px; }}
QPushButton#folderTool {{ padding: 0; }}
QPushButton#folderLink:hover, QPushButton#folderTool:hover {{ background: {NAV_HOVER}; }}
QPushButton#folderLink:checked {{ color: #f2edff; background: {NAV_SELECTED}; }}
QPushButton#folderLink:checked:hover, QPushButton#folderLink:pressed, QPushButton#folderTool:pressed {{
    background: {NAV_SELECTED_HOVER};
}}
QPushButton#folderLink:focus, QPushButton#folderTool:focus {{ border-color: {NAV_FOCUS}; }}
QPushButton#folderLink:disabled, QPushButton#folderTool:disabled {{
    color: #838592; background: transparent; border-color: transparent;
}}
QLabel#folderHeading {{ color: #a6a8b5; font-size: 12px; font-weight: 600; }}
QTreeWidget {{ background: transparent; border: none; outline: none; show-decoration-selected: 1; }}
QTreeWidget::item {{ height: 36px; }}
"""

STYLE = _NAVIGATION + """
QMainWindow, QDialog, QWidget#canvas, QListView { background: #17181d; }
QWidget { color: #f3f3f7; font-family: "Microsoft YaHei UI"; font-size: 13px; }
QWidget#header { background: #202126; border-bottom: 1px solid #303138; }
QWidget#search { background: #1e1f25; border-bottom: 1px solid #303138; }
QWidget#colorBar { background: #23242b; border-top: 1px solid #303138; }
QWidget#colorBar QPushButton { min-height: 30px; padding: 0 8px; }
QWidget#colorBar QPushButton#multiColor {
    background: #39314e; border-color: #66578a; color: #e1d8ff;
}
QWidget#colorBar QPushButton#multiColor:hover { background: #51436c; border-color: #b9a7ff; }
QWidget#colorBar QPushButton#swatch { padding: 0 3px; font-size: 12px; }
QWidget#colorBar QPushButton#swatch:hover { border-color: #b9a7ff; background: #424452; }
QWidget#colorBar QLabel { color: #bfc0d0; font-size: 12px; }
QColorDialog QSpinBox, QColorDialog QSpinBox QLineEdit { background: #303139; color: #f3f3f7; }
QPushButton#colorSwitch { padding: 0 8px; }
QPushButton#colorSwitch:checked { color: #e5ddff; background: #463d63; border-color: #9986df; }
QWidget#aiBar { background: #22212c; border-bottom: 1px solid #413a56; }
QPushButton#aiSwitch { color: #d9cfff; background: #302c40; border-color: #49415e; padding: 0 10px; }
QPushButton#aiSwitch:checked, QPushButton#aiSwitch:hover { background: #463d63; border-color: #9986df; }
QWidget#aiBar QPushButton { padding: 0 10px; min-height: 30px; }
QWidget#aiBar QLineEdit { background: #17171f; border: 1px solid #524b68; border-radius: 6px;
    padding: 0 9px; min-height: 32px; placeholder-text-color: #aaa6bd; }
QWidget#aiBar QLineEdit:focus { border-color: #bba7ff; }
QLabel#aiStatus { color: #c5bfd9; font-size: 12px; }
QLabel#aiError { color: #ffc1af; font-size: 12px; }
QLineEdit#keywords { background: #16171b; border: 1px solid #40424c; border-radius: 6px;
    padding: 0 7px; min-height: 32px; placeholder-text-color: #9596a5; }
QLineEdit#keywords:focus { border-color: #a793f5; }
QComboBox QAbstractItemView { background: #292a32; border: 1px solid #41424b;
    selection-background-color: #48425e; selection-color: #f3f3f7; padding: 4px; }
QComboBox QAbstractItemView::item { min-height: 28px; padding: 2px 6px; }
QWidget#footer { background: #202126; border-top: 1px solid #303138; }
QWidget#sidebar { background: #1e1f25; border-right: 1px solid #303138; }
QWidget#metadata { background: #1e1f25; border-left: 1px solid #303138; }
QWidget#fields, QWidget#metadata QScrollArea { background: #1e1f25; border: none; }
QWidget#inspector { background: #1e1f25; border-left: 1px solid #34353e; }
QWidget#inspector QScrollArea, QWidget#detailFields { background: #1e1f25; border: none; }
QLabel#detailTitle, QLabel#detailName { font-weight: 600; font-size: 15px; }
QWidget#detailEditor QLineEdit, QWidget#detailEditor QPlainTextEdit {
    background: #191a20; border: 1px solid #a793f5; border-radius: 6px; padding: 6px;
    selection-background-color: #52447a; placeholder-text-color: #999ba9;
}
QWidget#detailEditor QPushButton#inlineSave { background: #b8a5ff; color: #211b34; padding: 0 9px; }
QWidget#detailEditor QPushButton#inlineSave:hover { background: #cebeff; }
QWidget#detailEditor QPushButton#star { padding: 0 1px; }
QLabel#detailLabel { color: #a6a8b5; font-size: 12px; }
QLabel#detailAccent { color: #c9baff; font-size: 12px; }
QWidget#inspector QPushButton { min-height: 24px; padding: 0 5px; border-radius: 5px; }
QWidget#inspector QPushButton#detailAction {
    color: #c9baff; background: transparent; border-color: transparent; font-size: 12px; padding: 0 3px;
}
QWidget#collector QPushButton#detailAction { min-height: 30px; }
QWidget#colorDots, QWidget#sourceBox {
    background: #18191e; border: 1px solid #34353e; border-radius: 7px;
}
QWidget#colorDots { border-radius: 19px; }
QWidget#inspector QPushButton#dotAction, QWidget#inspector QPushButton#sourceTool {
    background: transparent; border: 1px solid transparent; padding: 0; border-radius: 7px; min-height: 30px;
}
QWidget#inspector QPushButton#dotAction { border-radius: 16px; }
QWidget#inspector QPushButton#sourceCopy {
    background: transparent; border: 1px solid transparent; padding: 0; min-height: 30px;
}
QWidget#inspector QPushButton#sourceCopy:hover { background: rgba(185,167,255,18); }
QWidget#inspector QPushButton#sourceCopy:focus { border-color: #a793f5; }
QWidget#inspector QPushButton#dotAction:hover, QWidget#inspector QPushButton#dotAction:checked,
QWidget#inspector QPushButton#sourceTool:hover { background: #393549; }
QWidget#inspector QPushButton#dotAction:focus, QWidget#inspector QPushButton#sourceTool:focus {
    border-color: #a793f5;
}
QWidget#inspector QPushButton#detailHex {
    background: transparent; border-color: transparent; text-align: left;
    font-family: "Consolas"; font-size: 14px; padding: 0 2px; color: #e4e4ec;
}
QWidget#chosenColor { background: #3c3753; border-radius: 5px; }
QLabel#savedColor { color: #99ddc1; font-size: 12px; }
QWidget#collector QPushButton#primary, QWidget#collector QPushButton#paletteNew {
    min-height: 34px; padding: 0 11px;
}
QWidget#collector QPushButton#paletteTarget {
    min-height: 32px; text-align: left; padding: 0 22px 0 8px;
    background: #191a20; color: #e0dfee; font-size: 12px;
}
QWidget#collector QPushButton#paletteTarget:hover:enabled { background: #34323f; border-color: #a793f5; }
QWidget#collector QLineEdit, QWidget#collector QComboBox {
    background: #17181d; border: 1px solid #464752; border-radius: 5px; padding: 6px;
    selection-background-color: #52447a; placeholder-text-color: #9596a5;
}
QWidget#collector QComboBox QLineEdit { padding: 0; border: none; }
QWidget#collector QLineEdit:focus, QWidget#collector QComboBox:focus { border-color: #a793f5; }
QListWidget#paletteList { background: #191a20; border-radius: 8px; padding: 3px; }
QListWidget#paletteList::item { padding: 7px; border-radius: 6px; }
QListWidget#paletteList::item:selected, QListWidget#paletteList::item:hover { background: #3c3753; }
QWidget#inspector QPushButton#detailFolder {
    text-align: left; color: #e0d8ff; background: #2b2938; border-color: #373449; min-height: 28px;
}
QWidget#inspector QPushButton#detailFolder:hover, QWidget#inspector QPushButton#detailHex:hover,
QWidget#inspector QPushButton#detailAction:hover { background: #393549; }
QWidget#inspector QPushButton#detailFolder:focus, QWidget#inspector QPushButton#detailHex:focus,
QWidget#inspector QPushButton#detailAction:focus { border-color: #a793f5; }
QLabel#editTitle { font-size: 17px; font-weight: 600; }
QWidget#compareCard { background: #22232a; border: 1px solid #393a43; border-radius: 10px; }
QLabel#compareDistance { color: #d7cbff; background: #39334e; padding: 5px 10px; border-radius: 6px; }
QLabel#suggestImage { background: #101115; border-radius: 8px; }
QPushButton#suggestChoice { background: #24252d; border: 1px solid #41434e; padding: 0 10px;
    min-height: 42px; text-align: left; }
QPushButton#suggestChoice:hover, QPushButton#suggestChoice:focus { border-color: #b9a7ff; }
QPushButton#suggestChoice:checked { background: #43395e; border-color: #b9a7ff; color: #ece6ff; }
QLabel#editError { color: #ffb6a8; }
QWidget#metadata QLineEdit, QWidget#metadata QPlainTextEdit {
    background: #17181d; border: 1px solid #40424c; border-radius: 6px; padding: 7px;
    selection-background-color: #52447a; placeholder-text-color: #9596a5;
}
QWidget#metadata QLineEdit:focus, QWidget#metadata QPlainTextEdit:focus { border-color: #a793f5; }
QPushButton#star, QPushButton#clearField {
    background: transparent; border: 1px solid transparent; padding: 0 3px; min-height: 22px;
    font-size: 12px; color: #b3afc8; border-radius: 4px;
}
QPushButton#star { min-height: 28px; }
QPushButton#clearField:hover, QPushButton#star:hover { background: #393747; color: #ded4ff; }
QPushButton#clearField:focus, QPushButton#star:focus { border-color: #a793f5; }
QListWidget#tagList { background: transparent; }
QLineEdit { background: #22232a; border: 1px solid #676378; padding: 7px; border-radius: 4px; }
QLabel#title { font-size: 24px; font-weight: 600; }
QLabel#muted { color: #a6a8b5; }
QLabel#rule { background: #393a43; }
QPushButton {
    background: #303139; border: 1px solid #41424b; padding: 0 15px; min-height: 34px;
    border-radius: 7px; font-weight: 500;
}
QPushButton::menu-indicator { width: 0px; }
QPushButton#flat { background: transparent; border-color: transparent; padding: 0 9px; }
QPushButton:hover, QPushButton#flat:hover { background: #3c3d48; }
QPushButton:pressed, QPushButton#flat:pressed { background: #484955; }
QPushButton#primary { background: #b9a7ff; border-color: #b9a7ff; color: #201b33; font-weight: 600; }
QPushButton#primary:hover { background: #c9bbff; }
QPushButton#primary:pressed { background: #aa94ff; }
QPushButton#danger:enabled { color: #ffaea5; background: #38272c; border-color: #613740; }
QPushButton#danger:hover:enabled { color: #ffdfda; background: #582e36; }
QPushButton:focus, QPushButton#flat:focus { border-color: #9d8ce9; }
QPushButton:disabled, QPushButton#flat:disabled, QPushButton#primary:disabled {
    color: #81838e; background: #292a31; border-color: transparent;
}
QMenu { background: #292a32; border: 1px solid #40424b; padding: 5px; }
QMenu::item { padding: 8px 25px; border-radius: 4px; }
QMenu::item:selected { background: #48425e; }
QMenu::item:disabled { color: #81838e; }
QMenu#appMenu { background: #24252c; border: 1px solid #44454f; padding: 6px; min-width: 196px; }
QMenu#appMenu::item { padding: 7px 26px 7px 12px; border-radius: 5px; }
QMenu#appMenu::item:selected { background: #48425e; }
QMenu#appMenu::separator { margin: 4px 6px; height: 1px; background: #3d3e47; }
QPlainTextEdit { background: #22232a; border: 1px solid #393a43; padding: 8px; }
QListView, QGraphicsView { outline: none; border: none; }
QAbstractScrollArea::corner { background: transparent; }
QScrollBar { background: transparent; border: none; }
QScrollBar:vertical { width: 10px; }
QScrollBar:horizontal { height: 10px; }
QScrollBar::handle { background: #51525e; border-radius: 3px; margin: 2px; }
QScrollBar::handle:vertical { min-height: 26px; }
QScrollBar::handle:horizontal { min-width: 26px; }
QScrollBar::handle:hover { background: #777985; }
QScrollBar::handle:pressed { background: #a296cc; }
QScrollBar::handle:disabled { background: transparent; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSlider::groove:horizontal { background: #494a55; height: 4px; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #ac99f7; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; margin: -5px 0; border-radius: 7px; background: #d5caff; }
QSlider::handle:horizontal:hover { background: #ebe5ff; }
QSlider::handle:horizontal:pressed { background: #beadff; }
QProgressBar { background: #434550; border-radius: 3px; border: none; }
QProgressBar::chunk { background: #b9a7ff; border-radius: 3px; }
QToolTip { background: #303139; border: 1px solid #494a55; color: #ffffff; padding: 4px; }
"""


def _line(p: QPainter, *points: tuple[int, int]) -> None:
    p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))


class _ThemeIcon(QIconEngine):
    def __init__(self, name: str, color: str) -> None:
        super().__init__()
        self.name, self.color = name, color

    def clone(self) -> "_ThemeIcon":
        return _ThemeIcon(self.name, self.color)

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        return _render(self.name, ui_color(self.color).name()).pixmap(size, mode, state)

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        _render(self.name, ui_color(self.color).name()).paint(painter, rect, Qt.AlignmentFlag.AlignCenter, mode, state)


def icon(name: str, color: str = "#dcdeea") -> QIcon:
    if name in ("swatch", "iris", "palette"):
        return _render(name, color)
    return QIcon(_ThemeIcon(name, color))


@lru_cache(maxsize=192)
def _render(name: str, color: str) -> QIcon:
    canvas = QPixmap(96, 96)
    canvas.fill(Qt.GlobalColor.transparent)
    with QPainter(canvas) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(4, 4)
        p.setPen(QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if name == "iris":
            p.translate(12, 12)
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(7):
                p.setBrush(QColor.fromHsv(248 + i * 4, 118 - i * 9, 255))
                p.drawEllipse(QRectF(-2.6, -11.4, 5.2, 8.2))
                p.rotate(360 / 7)
        elif name == "compass":
            p.drawEllipse(QPointF(12, 12), 9.5, 9.5)
            _line(p, (7, 17), (10, 10), (17, 7), (14, 14), (7, 17))
        elif name == "external":
            _line(p, (5, 19), (19, 5))
            _line(p, (7, 5), (19, 5), (19, 17))
        elif name == "smart":
            _line(p, (2, 18), (2, 5), (9, 5), (11, 7), (20, 7), (20, 10))
            _line(p, (2, 18), (2, 10), (13, 10))
            _line(p, (2, 18), (10, 18))
            p.drawEllipse(QPointF(16, 15), 3.8, 3.8)
            _line(p, (19, 18), (22, 21))
        elif name == "board":
            for x, y, w, h in ((3, 3, 8, 12), (14, 3, 7, 7), (14, 13, 7, 8), (3, 18, 8, 3)):
                p.drawRoundedRect(QRectF(x, y, w, h), 1, 1)
        elif name == "inspector":
            p.drawRoundedRect(QRectF(2, 4, 20, 16), 2, 2)
            _line(p, (14, 4), (14, 20))
            for y in (9, 13):
                _line(p, (17, y), (19, y))
        elif name == "tag":
            _line(p, (3, 3), (12, 3), (22, 13), (13, 22), (3, 12), (3, 3))
            p.drawEllipse(QPointF(8, 8), 1.3, 1.3)
        elif name == "compare":
            p.drawRoundedRect(QRectF(8, 8, 13, 13), 2, 2)
            _line(p, (5, 16), (3, 16), (3, 3), (16, 3), (16, 5))
            _line(p, (10, 17), (13, 14), (16, 17), (18, 15))
        elif name == "palette":
            p.setPen(Qt.PenStyle.NoPen)
            for x, y, shade in [(12, 7, "#ffc180"), (7, 16, "#65d9c9"), (17, 16, "#bb9aff")]:
                p.setBrush(QColor(shade))
                p.drawEllipse(QPointF(x, y), 4.8, 4.8)
        elif name == "palette-add":
            outline = QPainterPath(QPointF(11, 21))
            outline.cubicTo(6, 21, 2, 17, 2, 12)
            outline.cubicTo(2, 6, 6, 2, 12, 2)
            outline.cubicTo(17, 2, 22, 6, 22, 10)
            outline.cubicTo(22, 14, 16, 11, 13, 13)
            outline.cubicTo(10, 15, 16, 21, 11, 21)
            p.drawPath(outline)
            _line(p, (16, 18), (22, 18))
            _line(p, (19, 15), (19, 21))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(color))
            for x, y in ((6, 12), (9, 7), (15, 7)):
                p.drawEllipse(QPointF(x, y), 1.4, 1.4)
        elif name == "link":
            p.drawArc(QRectF(2, 6, 12, 12), 90 * 16, 180 * 16)
            p.drawArc(QRectF(10, 6, 12, 12), -90 * 16, 180 * 16)
            for y in (6, 18):
                _line(p, (8, y), (10, y))
                _line(p, (14, y), (16, y))
            _line(p, (8, 12), (16, 12))
        elif name == "export":
            _line(p, (4, 15), (4, 20), (20, 20), (20, 15))
            _line(p, (12, 3), (12, 15))
            _line(p, (7, 10), (12, 15), (17, 10))
        elif name == "copy":
            p.drawRoundedRect(QRectF(8, 8, 12, 13), 2, 2)
            _line(p, (5, 16), (3, 16), (3, 3), (15, 3), (15, 5))
        elif name == "swatch":
            p.setPen(QPen(QColor(255, 255, 255, 52), 1))
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(1, 1, 22, 22), 5, 5)
        elif name == "close":
            _line(p, (6, 6), (18, 18))
            _line(p, (6, 18), (18, 6))
        elif name == "spark":
            _line(p, (10, 4), (12, 10), (19, 13), (12, 15), (10, 22),
                  (8, 15), (2, 13), (8, 10), (10, 4))
            _line(p, (19, 2), (19, 8))
            _line(p, (16, 5), (22, 5))
        elif name == "folder":
            _line(p, (2, 19), (2, 5), (9, 5), (11, 8), (21, 8), (21, 11))
            _line(p, (2, 19), (5, 11), (23, 11), (20, 19), (2, 19))
        elif name in {"star", "starOutline"}:
            if name == "star":
                p.setBrush(QColor(color))
            points = QPolygonF()
            for i in range(10):
                angle, radius = i * pi / 5, (10 if i % 2 == 0 else 4.9)
                points.append(QPointF(12 + sin(angle) * radius, 12 - cos(angle) * radius))
            p.drawPolygon(points)
        elif name == "check":
            _line(p, (4, 12), (10, 18), (20, 6))
        elif name == "edit":
            _line(p, (4, 15), (16, 3), (21, 8), (9, 20), (3, 21), (4, 15))
            _line(p, (13, 6), (18, 11))
        elif name == "menu":
            for y in (6, 12, 18):
                _line(p, (3, y), (21, y))
        elif name == "more":
            p.setBrush(QColor(color))
            for x in (4, 12, 20):
                p.drawEllipse(QPointF(x, 12), 0.9, 0.9)
        elif name == "search":
            p.drawEllipse(QPointF(10, 10), 6.5, 6.5)
            _line(p, (15, 15), (21, 21))
        elif name == "sort":
            _line(p, (3, 6), (14, 6))
            _line(p, (3, 11), (11, 11))
            _line(p, (3, 16), (8, 16))
            _line(p, (18, 5), (18, 19))
            _line(p, (14, 15), (18, 19), (22, 15))
        elif name == "reload":
            p.drawArc(QRectF(4, 4, 16, 16), 40 * 16, 290 * 16)
            _line(p, (14, 7), (19, 7), (19, 2))
        elif name == "trash":
            _line(p, (3, 6), (21, 6))
            _line(p, (9, 6), (9, 3), (15, 3), (15, 6))
            _line(p, (5, 6), (6.5, 21), (17.5, 21), (19, 6))
            for x in (10, 14):
                _line(p, (x, 10), (x, 17))
        elif name == "restore":
            _line(p, (9, 4), (4, 9), (9, 14))
            _line(p, (4, 9), (14, 9))
            p.drawArc(QRectF(9, 9, 10, 10), 90 * 16, -180 * 16)
            _line(p, (14, 19), (7, 19))
        elif name == "image":
            p.drawRoundedRect(QRectF(3, 3, 18, 18), 3, 3)
            p.drawEllipse(QPointF(9, 9), 1.5, 1.5)
            _line(p, (4, 18), (9, 14), (12, 16), (17, 11), (21, 15))
        elif name in {"plus", "minus"}:
            _line(p, (5, 12), (19, 12))
            if name == "plus":
                _line(p, (12, 5), (12, 19))
        elif name == "back":
            _line(p, (10, 5), (3, 12), (10, 19))
            _line(p, (3, 12), (21, 12))
        elif name == "fit":
            p.drawRoundedRect(QRectF(3, 3, 18, 18), 2, 2)
            _line(p, (7, 13), (7, 17), (11, 17))
            _line(p, (13, 7), (17, 7), (17, 11))
            _line(p, (7, 17), (17, 7))
        elif name in {"up", "down"}:
            if name == "up":
                p.translate(0, 24)
                p.scale(1, -1)
            _line(p, (5, 9), (12, 16), (19, 9))
        elif name in {"prev", "next"}:
            if name == "next":
                p.translate(24, 0)
                p.scale(-1, 1)
            _line(p, (15, 5), (8, 12), (15, 19))
    return QIcon(canvas)


def illustration() -> QPixmap:
    """A small stack of landscape prints for the two empty states."""
    canvas = QPixmap(840, 480)
    canvas.setDevicePixelRatio(3)
    canvas.fill(Qt.GlobalColor.transparent)
    with QPainter(canvas) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(140, 84)
        for x, angle, colour in [(-28, -14, "#41435d"), (30, 14, "#635d89")]:
            p.save()
            p.translate(x, -5)
            p.rotate(angle)
            p.setBrush(QColor(colour))
            p.setPen(QColor("#807fa3"))
            p.drawRoundedRect(QRectF(-70, -50, 140, 100), 9, 9)
            p.restore()
        p.setBrush(QColor("#ede7fe"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(-74, -51, 148, 108), 9, 9)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(-68, -45, 136, 96), 5, 5)
        p.setClipPath(clip)
        sky = QLinearGradient(0, -45, 0, 25)
        sky.setColorAt(0, QColor("#7979df"))
        sky.setColorAt(0.65, QColor("#f6acb5"))
        sky.setColorAt(1, QColor("#ffd99c"))
        p.fillPath(clip, sky)
        p.setBrush(QColor("#fff0c6"))
        p.drawEllipse(QPointF(19, -10), 14, 14)
        for colour, points in [
            ("#9e76b4", [(-70, 7), (-48, -5), (-16, 16), (9, 6), (37, 16), (70, -5)]),
            ("#645699", [(-70, 20), (-32, 3), (-8, 11), (20, 27), (55, 10), (70, 12)]),
            ("#383867", [(-70, 17), (-38, 25), (-15, 35), (16, 31), (39, 23), (70, 19)]),
            ("#232745", [(-70, 28), (-9, 47), (23, 40), (70, 26)]),
        ]:
            p.setBrush(QColor(colour))
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points + [(70, 55), (-70, 55)]]))
    return canvas
