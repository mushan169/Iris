"""Quick color search, anchored to the search bar without taking space from the grid."""

from functools import partial

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QConicalGradient, QHideEvent, QIcon, QKeyEvent, QPainter, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSlider, QVBoxLayout, QWidget,
)

from iris.domain.colors import normalize_hex
from iris.ui.color_field import HueStrip, SaturationValue
from iris.ui.style import icon
from iris.ui.theme import themed_style


_INITIAL = "#78B8E6"
_PRESETS = (
    ("黑", "#151518"), ("白", "#FFFFFF"), ("浅灰", "#CDCFD2"), ("灰", "#83868B"),
    ("棕", "#906E50"), ("粉", "#DA749E"),
    ("红", "#DA3535"), ("橙", "#EF8B35"), ("黄", "#E2BF34"), ("绿", "#40A575"),
    ("青", "#46ABAE"), ("蓝", "#3074C9"), ("紫", "#7053CA"),
)
_STYLE = """
QFrame#quickColor {
    background: #23242b; border: 1px solid #494a56; border-radius: 11px;
}
QFrame#colorEntry {
    background: #191a20; border: 1px solid #40414d; border-radius: 7px;
}
QLineEdit#hexEntry { background: transparent; border: none; padding: 0;
    min-height: 24px; font-size: 14px; font-weight: 600; }
QPushButton#colorWheel { background: transparent; padding: 0; min-height: 26px;
    border: none; border-left: 1px solid #40414d; border-radius: 0; }
QPushButton#colorWheel:hover, QPushButton#colorWheel:focus { background: #353641; }
QLabel { color: #dddde5; }
QSlider::groove:horizontal { background: #545560; }
QSlider::sub-page:horizontal { background: #545560; }
QSlider::handle:horizontal { background: #f4f4fa; }
QSlider::handle:horizontal:hover { background: #cec0ff; }
"""


def wheel_icon() -> QIcon:
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    gradient = QConicalGradient(24, 24, 90)
    for i in range(7):
        gradient.setColorAt(i / 6, QColor.fromHsv(i * 60 % 360, 230, 255))
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(gradient, 9))
        painter.drawEllipse(QRectF(6, 6, 36, 36))
    return QIcon(pixmap)


class ColorButton(QPushButton):
    """A second click can reopen the picker without clearing the applied filter."""

    def __init__(self) -> None:
        self.wheel = wheel_icon()
        super().__init__(self.wheel, "颜色")
        self.setObjectName("colorSwitch")
        self.setIconSize(QSize(17, 17))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setToolTip("选择颜色，直接筛选图片")

    def nextCheckState(self) -> None:
        self.setChecked(True)


class QuickColorPicker(QFrame):
    selected = Signal(str)

    def __init__(self, anchor: ColorButton, tolerance: QSlider) -> None:
        super().__init__(anchor)
        self.anchor = anchor
        self.setObjectName("quickColor")
        self.setAccessibleName("按颜色查找图片")
        themed_style(self, _STYLE)
        self._set_rgb(_INITIAL)
        self._drag = QTimer(self)
        self._drag.setSingleShot(True)
        self._drag.timeout.connect(self._publish)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(12)
        plane = QHBoxLayout()
        plane.setSpacing(10)
        self.field = SaturationValue()
        self.hue = HueStrip()
        self.hue.setFixedWidth(18)
        plane.addWidget(self.field, 1)
        plane.addWidget(self.hue)
        layout.addLayout(plane, 1)
        self.field.picked.connect(self._choose_point)
        self.hue.picked.connect(self._choose_hue)

        grid = QGridLayout()
        grid.setSpacing(6)
        self.clear = QPushButton(icon("close", "#dadbe4"), "")
        self.clear.setAccessibleName("仅清除颜色筛选")
        self.clear.setToolTip(self.clear.accessibleName())
        self.presets = []
        for i, (name, value) in enumerate((("", ""), *_PRESETS)):
            item = self.clear if not value else QPushButton()
            if value:
                item.setProperty("hex", value)
                item.setAccessibleName(f"{name}色 {value}")
                item.setToolTip(item.accessibleName())
                item.clicked.connect(partial(self._preset, value))
                self.presets.append(item)
            item.setFixedSize(26, 26)
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            item.setStyleSheet(f"""
                QPushButton {{ background: {value or '#363740'}; border: 1px solid #50ffffff;
                    border-radius: 6px; padding: 0; min-height: 24px; }}
                QPushButton:hover, QPushButton:focus {{ border-color: #efeaff; }}
                QPushButton:pressed {{ border-color: #a895fc; }}
            """)
            grid.addWidget(item, *divmod(i, 7))
        layout.addLayout(grid)
        entry = QFrame()
        entry.setObjectName("colorEntry")
        row = QHBoxLayout(entry)
        row.setContentsMargins(10, 3, 3, 3)
        row.setSpacing(9)
        self.sample = QLabel()
        self.sample.setFixedSize(18, 18)
        row.addWidget(self.sample)
        self.hex_input = QLineEdit()
        self.hex_input.setObjectName("hexEntry")
        self.hex_input.setAccessibleName("十六进制颜色值")
        self.hex_input.setToolTip("输入六位色值，例如 #78B8E6")
        self.hex_input.setMaxLength(32)
        self.hex_input.textEdited.connect(self._typed)
        self.hex_input.editingFinished.connect(self._restore_text)
        row.addWidget(self.hex_input, 1)
        self.more = QPushButton(anchor.wheel, "")
        self.more.setObjectName("colorWheel")
        self.more.setIconSize(QSize(20, 20))
        self.more.setFixedWidth(34)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.setAccessibleName("打开 RGB 取色器")
        self.more.setToolTip(self.more.accessibleName())
        row.addWidget(self.more)
        layout.addWidget(entry)
        accuracy = QHBoxLayout()
        accuracy.setSpacing(12)
        accuracy.addWidget(QLabel("准确度"))
        self.accuracy = tolerance
        # Retain the existing ΔE76 value, including smart folders' fractional
        # thresholds, while making the right end the most precise match.
        tolerance.setInvertedAppearance(True)
        tolerance.setInvertedControls(True)
        tolerance.setAccessibleName("颜色匹配准确度")
        tolerance.setToolTip("越向右匹配越严格，最右侧仅匹配相同色值")
        accuracy.addWidget(tolerance, 1)
        layout.addLayout(accuracy)
        self.set_color(None)
        self.hide()

    @property
    def color(self) -> QColor:
        return QColor(self._code)

    def set_color(self, value: str | None) -> None:
        self.anchor.setIcon(icon("swatch", value) if value else self.anchor.wheel)
        if not value or value != self._code:
            self._set_rgb(value or _INITIAL)
        self._render()

    def _set_rgb(self, code: str) -> None:
        self._code = code
        hue, self._saturation, self._value, _ = QColor(code).getHsv()
        if hue >= 0:
            self._hue = hue

    def _render(self) -> None:
        self.hue.set_hue(self._hue)
        self.field.set_hsv(self._hue, self._saturation, self._value)
        self.sample.setStyleSheet(f"background: {self._code}; border-radius: 5px; border: 1px solid #40ffffff;")
        if not self.hex_input.hasFocus():
            self._restore_text()

    def _restore_text(self) -> None:
        self.hex_input.setText(self._code)

    def _typed(self, value: str) -> None:
        try:
            code = normalize_hex(value if value.startswith("#") else "#" + value)
        except ValueError:
            return
        self._preset(code)

    def _preset(self, code: str) -> None:
        self._set_rgb(code)
        self._render()
        self._publish()

    def _choose_hue(self, hue: int) -> None:
        self._hue = hue
        self._choose_point(self._saturation, self._value)

    def _choose_point(self, saturation: int, value: int) -> None:
        self._saturation, self._value = saturation, value
        self._code = QColor.fromHsv(self._hue, saturation, value).name().upper()
        self._render()
        # Paint every pointer move, but don't launch a query per pixel.
        # A normal click submits on release without waiting for the timer.
        if QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            self._drag.start(80)
        else:
            self._publish()

    def _publish(self) -> None:
        self._drag.stop()
        self.selected.emit(self._code)

    def reveal(self) -> None:
        # A child overlay keeps the first click outside usable by the asset grid.
        host = self.anchor.window()
        if self.parentWidget() is not host:
            self.setParent(host)
        self._restore_text()
        self._position()
        self.show()
        self.raise_()
        self.field.setFocus()
        QApplication.instance().installEventFilter(self)

    def _position(self) -> None:
        host = self.parentWidget()
        below = self.anchor.mapTo(host, QPoint(0, self.anchor.height() + 6))
        width = self.minimumSizeHint().width()
        # The square's preferred width and height shrink together.
        hint = self.sizeHint()
        height = min(hint.height() - hint.width() + width, host.height() - below.y() - 8)
        # Prefer the inspector side so the user can see the matching thumbnails.
        x = max(8, min(below.x(), host.width() - width - 12))
        self.setGeometry(x, below.y(), width, height)

    def hideEvent(self, event: QHideEvent) -> None:
        self._drag.stop()
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget):
            if obj is not self.anchor and obj is not self and not self.isAncestorOf(obj):
                self.hide()
        elif kind == QEvent.Type.MouseButtonRelease and self._drag.isActive():
            self._publish()
        elif kind == QEvent.Type.KeyPress and isinstance(event, QKeyEvent) and event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.anchor.setFocus()
            return True
        elif obj is self.anchor and kind in (QEvent.Type.Resize, QEvent.Type.Move):
            self._position()
        elif obj is self.parentWidget() and kind == QEvent.Type.Resize:
            self._position()
        elif obj is self.anchor and kind in (QEvent.Type.Hide, QEvent.Type.EnabledChange):
            self.hide()
        elif obj is self.parentWidget() and kind in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self.hide()
        return False
