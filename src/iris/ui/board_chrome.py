"""Canvas overlays and native move/resize gestures for a frameless reference board."""

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QMouseEvent, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QProxyStyle, QPushButton, QSlider, QStyle,
    QStyleHintReturn, QStyleOption, QVBoxLayout, QWidget,
)

from iris.ui.controls import button
from iris.ui.style import icon
from iris.ui.theme import themed_style, ui_color

if TYPE_CHECKING:
    from iris.ui.boards import BoardDialog


_STYLE = """
QWidget#boardBar {
    background: rgba(34, 35, 42, 247); border-bottom: 1px solid #393b47;
}
QWidget#boardBar QLabel { font-size: 12px; color: #bfbfce; background: transparent; }
QWidget#boardBar QPushButton {
    padding: 0; min-height: 0; background: transparent; border: none; border-radius: 6px;
}
QWidget#boardBar QPushButton:hover { background: #42444e; }
QWidget#boardBar QPushButton:checked { background: #514675; }
QWidget#boardBar QPushButton#boardClose:hover { background: #be4555; }
QWidget#boardBar QSlider::groove:horizontal { background: #111216; height: 5px; border-radius: 2px; }
QWidget#boardBar QSlider::sub-page:horizontal { background: #716497; }
QWidget#boardBar QSlider::handle:horizontal {
    width: 13px; margin: -4px 0; border-radius: 6px; background: #d4c7fc;
}
"""


def _window_icon(name: str) -> QIcon:
    if name in ("menu", "close", "minus"):
        return icon(name)
    pixmap = QPixmap(72, 72)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as p:
        p.scale(4, 4)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(ui_color("#dcdeea"), 1.35, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if name == "pin":
            p.translate(9, 9)
            p.rotate(35)
            p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in (
                (-3, -6), (3, -6), (3, -1), (5, 1), (5, 2), (-5, 2), (-5, 1), (-3, -1), (-3, -6),
            )]))
            p.drawLine(0, 2, 0, 7)
        elif name == "maximize":
            p.drawRoundedRect(QRectF(3.5, 3.5, 11, 11), 1.5, 1.5)
        else:
            p.drawRoundedRect(QRectF(3, 6, 9, 9), 1, 1)
            p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in (
                (6, 4), (6, 3), (15, 3), (15, 12), (14, 12),
            )]))
    return QIcon(pixmap)


def _control(name: str, label: str) -> QPushButton:
    control = QPushButton(_window_icon(name), "")
    control.setToolTip(label)
    control.setAccessibleName(label)
    control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    control.setFixedSize(32, 28)
    control.setIconSize(QSize(18, 18))
    return control


class _Grip(QWidget):
    """A narrow, transparent edge. Native resizing supports snapping and mixed display scales."""

    def __init__(self, dialog: QWidget, edges: Qt.Edge, cursor: Qt.CursorShape) -> None:
        super().__init__(dialog)
        self.edges = edges
        self.setCursor(cursor)
        self._origin: tuple[QPoint, QRect] | None = None

    def place(self) -> None:
        w, h = self.window().width(), self.window().height()
        left, right = self.edges & Qt.Edge.LeftEdge, self.edges & Qt.Edge.RightEdge
        top, bottom = self.edges & Qt.Edge.TopEdge, self.edges & Qt.Edge.BottomEdge
        x = 0 if left else w - 5 if right else 5
        y = 0 if top else h - 5 if bottom else 5
        self.setGeometry(x, y, 5 if left or right else w - 10, 5 if top or bottom else h - 10)
        self.setVisible(not self.window().isMaximized() and not self.window().isFullScreen())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            window = self.window()
            if not window.windowHandle().startSystemResize(self.edges):
                self._origin = event.globalPosition().toPoint(), window.geometry()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._origin is None:
            return
        start, rect = self._origin
        shift = event.globalPosition().toPoint() - start
        target = QRect(rect)
        minimum = self.window().minimumSize()
        if self.edges & Qt.Edge.LeftEdge:
            target.setLeft(min(rect.left() + shift.x(), rect.right() - minimum.width() + 1))
        if self.edges & Qt.Edge.RightEdge:
            target.setWidth(max(minimum.width(), rect.width() + shift.x()))
        if self.edges & Qt.Edge.TopEdge:
            target.setTop(min(rect.top() + shift.y(), rect.bottom() - minimum.height() + 1))
        if self.edges & Qt.Edge.BottomEdge:
            target.setHeight(max(minimum.height(), rect.height() + shift.y()))
        self.window().setGeometry(target)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._origin = None


class _OpacityStyle(QProxyStyle):
    """Let Qt start a continuous drag anywhere along this slider's track."""

    def styleHint(
        self, hint: QStyle.StyleHint, option: QStyleOption | None = None,
        widget: QWidget | None = None, returnData: QStyleHintReturn | None = None,
    ) -> int:
        if hint == QStyle.StyleHint.SH_Slider_AbsoluteSetButtons:
            return Qt.MouseButton.LeftButton.value
        return super().styleHint(hint, option, widget, returnData)


class BoardBar(QWidget):
    """The bar floats above all panels, leaving the viewport unchanged."""

    def __init__(self, dialog: "BoardDialog") -> None:
        super().__init__(dialog)
        self.dialog = dialog
        self.setObjectName("boardBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        themed_style(self, _STYLE)
        self.setFixedHeight(40)
        self.hide()
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 6, 6, 6)
        row.setSpacing(2)
        self.menu = _control("menu", "参考板菜单")
        self.title = QLabel()
        self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setMinimumWidth(0)
        self.title.setMargin(4)
        self.opacity_label = QLabel()
        self.opacity_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        opacity_style = _OpacityStyle()
        opacity_style.setParent(self.opacity)
        self.opacity.setStyle(opacity_style)
        self.opacity.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.opacity.setAccessibleName("软件不透明度")
        self.opacity.setCursor(Qt.CursorShape.PointingHandCursor)
        self.opacity.setFixedHeight(26)
        self.opacity.setRange(20, 100)
        self.opacity.valueChanged.connect(self._change_opacity)
        self.opacity.setValue(100)
        self.pin = _control("pin", "窗口置顶    Ctrl+T")
        self.pin.setCheckable(True)
        self.pin.clicked.connect(dialog._pin)
        self.minimize = _control("minus", "最小化")
        self.minimize.clicked.connect(dialog.showMinimized)
        self.maximize = _control("maximize", "最大化")
        self.maximize.clicked.connect(self._toggle_maximized)
        self.close_button = _control("close", "关闭参考板")
        self.close_button.setObjectName("boardClose")
        self.close_button.clicked.connect(dialog.reject)
        row.addWidget(self.menu)
        row.addWidget(self.title, 1)
        row.addWidget(self.opacity_label)
        row.addSpacing(6)
        row.addWidget(self.opacity)
        row.addSpacing(6)
        for control in (self.pin, self.minimize, self.maximize, self.close_button):
            row.addWidget(control)
        self._move_start: QPoint | None = None
        self._hide = QTimer(self, singleShot=True, interval=180)
        self._hide.timeout.connect(self._hide_idle)
        edge, cursor = Qt.Edge, Qt.CursorShape
        self.grips = [
            _Grip(dialog, edges, shape) for edges, shape in (
                (edge.LeftEdge, cursor.SizeHorCursor), (edge.RightEdge, cursor.SizeHorCursor),
                (edge.TopEdge, cursor.SizeVerCursor), (edge.BottomEdge, cursor.SizeVerCursor),
                (edge.TopEdge | edge.LeftEdge, cursor.SizeFDiagCursor),
                (edge.BottomEdge | edge.RightEdge, cursor.SizeFDiagCursor),
                (edge.TopEdge | edge.RightEdge, cursor.SizeBDiagCursor),
                (edge.BottomEdge | edge.LeftEdge, cursor.SizeBDiagCursor),
            )
        ]
        dialog.setAttribute(Qt.WidgetAttribute.WA_Hover)
        dialog.installEventFilter(self)
        dialog.windowTitleChanged.connect(self._update_title)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange and hasattr(self, "maximize"):
            self.pin.setIcon(_window_icon("pin"))
            self._layout()

    def _hide_idle(self) -> None:
        if self.opacity.isSliderDown() or self._move_start is not None:
            self._hide.start()
        else:
            self.hide()

    def _change_opacity(self, value: int) -> None:
        self.dialog.setWindowOpacity(value / 100)
        self.opacity_label.setText(self._opacity_text(value))
        hint = f"软件不透明度  {value}%"
        self.opacity.setToolTip(hint)
        self.opacity_label.setToolTip(hint)

    def _opacity_text(self, value: int) -> str:
        return f"不透明度  {value}%" if self.width() >= 460 else f"{value}%"

    def _toggle_maximized(self) -> None:
        if self.dialog.isFullScreen():
            self.dialog._fullscreen()
        elif self.dialog.isMaximized():
            self.dialog.showNormal()
        else:
            self.dialog.showMaximized()

    def _update_title(self) -> None:
        space = self.width() - self.opacity.width() - self.opacity_label.width() - 220
        name = self.dialog.windowTitle().removesuffix("  ·  绘画参考板")
        self.title.setText(self.fontMetrics().elidedText(
            name, Qt.TextElideMode.ElideRight, space,
        ) if space >= 80 else "")

    def _layout(self) -> None:
        self.resize(self.dialog.width(), self.height())
        self.opacity.setFixedWidth(min(120, max(60, self.width() // 5)))
        self.opacity_label.setText(self._opacity_text(self.opacity.value()))
        # The label has room for three digits so dragging never shifts the track.
        metrics = self.opacity_label.fontMetrics()
        self.opacity_label.setFixedWidth(metrics.horizontalAdvance(self._opacity_text(100)) + 2)
        self._update_title()
        big = self.dialog.isMaximized() or self.dialog.isFullScreen()
        self.maximize.setIcon(_window_icon("restore" if big else "maximize"))
        label = "退出全屏" if self.dialog.isFullScreen() else "还原" if big else "最大化"
        self.maximize.setToolTip(label)
        self.maximize.setAccessibleName(label)
        for grip in self.grips:
            grip.place()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind in (QEvent.Type.Resize, QEvent.Type.WindowStateChange, QEvent.Type.Show):
            self._layout()
        elif kind == QEvent.Type.HoverMove:
            y = event.position().y()
            if y <= self.height():
                self._hide.stop()
                if y <= 10 and not QApplication.mouseButtons():
                    self.show()
            elif self.isVisible() and not self._hide.isActive():
                self._hide.start()
        elif kind in (QEvent.Type.Leave, QEvent.Type.WindowDeactivate):
            self._hide.start()
        return False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self.dialog.isFullScreen():
            if not self.dialog.windowHandle().startSystemMove() and not self.dialog.isMaximized():
                self._move_start = event.position().toPoint()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._move_start is not None:
            self.dialog.move(event.globalPosition().toPoint() - self._move_start)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._move_start = None

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximized()


class EmptyGuide(QWidget):
    """Keep the prompt centred over the canvas, independently of scene movement."""

    def __init__(self, canvas: QWidget) -> None:
        super().__init__(canvas)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        self.art = QLabel()
        self.art.setPixmap(self._artwork())
        self.art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label = QLabel("从素材网格或资源管理器拖入图片")
        themed_style(label, "color: #b4b5c2; font-size: 14px;")
        self.browse = button(" 浏览…", "folder", "primary")
        self.browse.setAccessibleName("浏览本地图片")
        self.browse.setFixedSize(114, 36)
        self.browse.setToolTip("选择本地图片，导入当前素材库并放到画布")
        for control in (self.art, label, self.browse):
            column.addWidget(control, alignment=Qt.AlignmentFlag.AlignCenter)
        self.hide()
        canvas.installEventFilter(self)

    @staticmethod
    def _artwork() -> QPixmap:
        art = QPixmap(384, 252)
        art.setDevicePixelRatio(3)
        art.fill(Qt.GlobalColor.transparent)
        with QPainter(art) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor("#626475"), 2, Qt.PenStyle.DashLine))
            p.drawRoundedRect(QRectF(12, 24, 104, 55), 6, 6)
            p.setPen(QPen(QColor("#aea2dc"), 2.5))
            p.setBrush(QColor("#302b43"))
            p.drawRoundedRect(QRectF(31, 4, 66, 49), 5, 5)
            p.drawEllipse(QPointF(48, 19), 5, 5)
            p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in (
                (31, 43), (48, 32), (59, 40), (76, 23), (97, 39),
            )]))
        return art

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.art.setVisible(watched.height() >= 250)
            self.adjustSize()
            self.move(watched.rect().center() - self.rect().center())
        return False
