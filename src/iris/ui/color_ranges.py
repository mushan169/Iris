"""Edit a temporary combination of image colors, optionally from a personal palette."""

from decimal import Decimal
from html import escape

from PySide6.QtCore import QModelIndex, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QKeyEvent, QPainter, QPen, QResizeEvent
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLayout, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from iris.domain.colors import MAX_COLORS, ColorFilter, ColorRange, normalize_hex, validate_color_ranges
from iris.domain.saved_palettes import SavedSwatch
from iris.ui.colors import choose_color, color_number
from iris.ui.controls import button
from iris.ui.style import icon
from iris.ui.theme import themed_style


_STYLE = """
QDialog#rangeEditor QLineEdit {
    background: #202127; border: 1px solid #44454f; border-radius: 6px;
    padding: 0 7px; min-height: 32px; selection-background-color: #544575;
    placeholder-text-color: #9596a5;
}
QDialog#rangeEditor QLineEdit#rangeHex { font-family: "Consolas"; font-size: 15px; }
QDialog#rangeEditor QLineEdit:focus { border-color: #b9a7ff; }
QDialog#rangeEditor QPushButton#removeRange { padding: 0; border-color: transparent; background: transparent; }
QDialog#rangeEditor QPushButton#removeRange:hover { background: #45343e; }
QDialog#rangeEditor QPushButton#removeRange:focus { border-color: #b9a7ff; }
QDialog#rangeEditor QPushButton#addRange { color: #d9cfff; padding: 0 10px; min-height: 30px; }
QDialog#rangeEditor QPushButton#addRange:disabled { color: #81838e; }
QDialog#rangeEditor QLabel#rangeHint { color: #b7b8c7; font-size: 12px; }
QDialog#rangeEditor QListWidget { background: #212229; border-radius: 7px; padding: 3px; }
"""


class _Tile(QStyledItemDelegate):
    """Draw the position in the query, independent of keyboard focus in the palette."""

    def __init__(self, parent: QListWidget) -> None:
        super().__init__(parent)
        self.selected: tuple[str, ...] = ()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return self.parent().gridSize()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        code = index.data()
        color = QColor(code)
        selected = code in self.selected
        hovered = option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_HasFocus)
        rect = option.rect.adjusted(4, 4, -4, -4)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected or hovered:
            painter.setPen(QPen(QColor("#bfafff" if selected else "#dedee7"), 1.5))
            painter.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 7, 7)
        painter.setPen(QColor(255, 255, 255, 45))
        painter.setBrush(color)
        painter.drawRoundedRect(rect, 5, 5)
        if selected:
            light = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
            painter.setPen(QColor("#16171b" if light > 146 else "#ffffff"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(self.selected.index(code) + 1))
        painter.restore()


class _Palette(QListWidget):
    def __init__(self, swatches: tuple[SavedSwatch, ...]) -> None:
        super().__init__()
        self.setAccessibleName("点击调色盘颜色加入或移除，数字表示条件顺序")
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(False)
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setHorizontalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(54)
        self.setGridSize(QSize(44, 38))
        self.setUniformItemSizes(True)
        self.tile = _Tile(self)
        self.setItemDelegate(self.tile)
        for color in swatches:
            item = QListWidgetItem(color.hex.upper(), self)
            item.setToolTip(f"<qt>{escape(color.name)}  {item.text()}<br>点击加入或移除</qt>")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.currentItem() and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.itemClicked.emit(self.currentItem())
            return
        super().keyPressEvent(event)


def _line(*widgets: QWidget) -> QHBoxLayout:
    """Align the column labels and editable rows."""
    line = QHBoxLayout()
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(10)
    for item, width in zip(widgets, (38, 116, 92, 95, 12, 95, 34), strict=True):
        item.setFixedWidth(width)
        if isinstance(item, (QLabel, QLineEdit)):
            item.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if isinstance(item, QLabel):
            item.setObjectName("rangeHint")
        line.addWidget(item)
    return line


def _number(field: QLineEdit, name: str, *, percent: bool = False) -> float:
    text = field.text().strip()
    if percent:
        text = text.removesuffix("%").strip()
    if text.replace(".", "", 1).isdecimal():
        value = Decimal(text)
        if value <= 100:
            return float(value / 100 if percent else value)
    field.setFocus()
    field.selectAll()
    raise ValueError(f"{name}须在 0 到 100 之间。")


class _RangeRow(QWidget):
    def __init__(self, condition: ColorRange | None) -> None:
        super().__init__()
        self.pick = button("", "palette")
        self.pick.setToolTip("打开取色器")
        self.pick.clicked.connect(self._choose)
        self.value = QLineEdit(condition.color.hex if condition else "")
        self.value.setPlaceholderText("#RRGGBB")
        self.value.setObjectName("rangeHex")
        self.value.textChanged.connect(self._sample)
        self._sample()
        self.tolerance = QLineEdit(color_number(condition.color.tolerance) if condition else "15")
        self.tolerance.setToolTip("Lab 色差上限（ΔE76）为 0 时精确匹配，数值越大匹配范围越宽")
        self.minimum = QLineEdit(color_number(condition.min_weight, percent=True) if condition else "0")
        self.maximum = QLineEdit(color_number(condition.max_weight, percent=True) if condition else "100")
        self.remove = button("", "close", "removeRange")
        self.setLayout(_line(
            self.pick, self.value, self.tolerance, self.minimum, QLabel("–"), self.maximum, self.remove,
        ))

    def code(self) -> str:
        raw = self.value.text().strip()
        try:
            return normalize_hex(raw if raw.startswith("#") else "#" + raw)
        except ValueError:
            return ""

    def _sample(self) -> None:
        if code := self.code():
            self.pick.setIcon(QIcon())
            self.pick.setStyleSheet(
                f"QPushButton {{ background: {code}; border: 1px solid #868694; padding: 0; }}"
                "QPushButton:hover, QPushButton:focus { border: 2px solid #d3c4ff; }"
            )
        else:
            self.pick.setIcon(icon("palette"))
            self.pick.setStyleSheet("padding: 0;")

    def _choose(self) -> None:
        color = choose_color(self, QColor(self.code() or "#B9A7FF"), "选择筛选颜色")
        if color.isValid():
            self.value.setText(color.name().upper())

    def condition(self) -> ColorRange:
        if not (code := self.code()):
            self.value.setFocus()
            self.value.selectAll()
            raise ValueError("请选色或输入六位 HEX 色值。")
        tolerance = _number(self.tolerance, "容差")
        minimum = _number(self.minimum, "占比下限", percent=True)
        maximum = _number(self.maximum, "占比上限", percent=True)
        if minimum > maximum:
            self.minimum.setFocus()
            self.minimum.selectAll()
            raise ValueError("占比下限不能超过上限。")
        return ColorRange(ColorFilter(code, tolerance), minimum, maximum)


class ColorRangesDialog(QDialog):
    def __init__(
        self, parent: QWidget, ranges: tuple[ColorRange, ...] = (),
        swatches: tuple[SavedSwatch, ...] = (),
    ) -> None:
        super().__init__(parent)
        self.setObjectName("rangeEditor")
        themed_style(self, _STYLE)
        self.setWindowTitle("多色筛选")
        self.ranges: tuple[ColorRange, ...] = ()
        self.rows: list[_RangeRow] = []
        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("按配色找图")
        title.setObjectName("editTitle")
        top.addWidget(title)
        self.count = QLabel()
        self.count.setObjectName("detailAccent")
        top.addWidget(self.count)
        top.addStretch()
        self.add = button("添加颜色", "plus", "addRange")
        self.add.clicked.connect(lambda: self._add().value.setFocus())
        top.addWidget(self.add)
        layout.addLayout(top)
        self.palette = _Palette(swatches) if swatches else None
        if self.palette is not None:
            self.palette.itemClicked.connect(self._toggle)
            source = QHBoxLayout()
            source.addWidget(QLabel("点选盘中颜色"))
            source.addWidget(self.palette, 1)
            layout.addLayout(source)
        layout.addLayout(_line(
            QLabel("选色"), QLabel("HEX 色值"), QLabel("色差容差"),
            QLabel("占比下限 (%)"), QLabel(), QLabel("占比上限 (%)"), QLabel(),
        ))
        self._body = QVBoxLayout()
        self._body.setSpacing(7)
        layout.addLayout(self._body)
        caption = QLabel("每项须命中不同主色。占比按整图可见面积估算，小色块可能未进入前五个主色。")
        caption.setObjectName("rangeHint")
        layout.addWidget(caption)
        rule = QLabel()
        rule.setFixedHeight(1)
        rule.setObjectName("rule")
        layout.addWidget(rule)
        bottom = QHBoxLayout()
        self.tip = QLabel("可选 2–5 色。容差为 0 时精确匹配。")
        self.tip.setObjectName("rangeHint")
        bottom.addWidget(self.tip, 1)
        self.error = QLabel()
        self.error.setObjectName("editError")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        bottom.addWidget(self.error, 1)
        self.cancel = QPushButton("取消")
        self.cancel.clicked.connect(self.reject)
        self.confirm = button("查找素材", "search", "primary")
        self.confirm.clicked.connect(self.accept)
        self.confirm.setDefault(True)
        bottom.addWidget(self.cancel)
        bottom.addWidget(self.confirm)
        layout.addLayout(bottom)
        for i in range(max(2, len(ranges))):
            self._add(ranges[i] if i < len(ranges) else None)
        for item in self.findChildren(QPushButton):
            item.setAutoDefault(False)
        self.rows[1 if len(ranges) == 1 else 0].value.setFocus()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        # Growing from two to five rows can push the actions past a laptop's work area.
        bounds = self.screen().availableGeometry()
        overflow = self.frameGeometry().bottom() - bounds.bottom()
        if self.isVisible() and overflow > 0:
            self.move(self.x(), max(bounds.top(), self.y() - overflow))

    def _add(self, condition: ColorRange | None = None) -> _RangeRow:
        row = _RangeRow(condition)
        self._body.addWidget(row)
        self.rows.append(row)
        row.remove.clicked.connect(lambda: self._remove(row))
        for item in (row.pick, row.remove):
            item.setAutoDefault(False)
        for field in (row.value, row.tolerance, row.minimum, row.maximum):
            field.textChanged.connect(self._changed)
        self._changed()
        return row

    def _remove(self, row: _RangeRow) -> None:
        if len(self.rows) == 2:
            row.value.clear()
            row.value.setFocus()
        else:
            self.rows.remove(row)
            self._body.removeWidget(row)
            row.hide()
            row.deleteLater()
            self._changed()

    def _toggle(self, item: QListWidgetItem) -> None:
        code = item.text()
        for row in self.rows:
            if row.code() == code:
                self._remove(row)
                return
        for row in self.rows:
            if not row.value.text().strip():
                row.value.setText(code)
                return
        if len(self.rows) == MAX_COLORS:
            self._message("最多选 5 色，请先移除一种颜色。")
            return
        self._add(ColorRange(ColorFilter(code)))

    def _message(self, error: str = "") -> None:
        self.error.setText(error)
        self.error.setVisible(bool(error))
        self.tip.setVisible(not error)

    def _changed(self) -> None:
        self._message()
        codes = tuple(row.code() for row in self.rows)
        self.count.setText(f"{sum(map(bool, codes))} / {MAX_COLORS} 色")
        self.add.setEnabled(len(self.rows) < MAX_COLORS)
        if self.palette is not None:
            self.palette.tile.selected = codes
            self.palette.viewport().update()
        for i, row in enumerate(self.rows, 1):
            for control, name in (
                (row.pick, "选色"), (row.value, "HEX 色值"), (row.tolerance, "容差"),
                (row.minimum, "占比下限 (%)"), (row.maximum, "占比上限 (%)"),
            ):
                control.setAccessibleName(f"第 {i} 色{name}")
            action = "清除色值" if len(self.rows) == 2 else "移除此项"
            row.remove.setToolTip(action)
            row.remove.setAccessibleName(f"第 {i} 色{action}")

    def accept(self) -> None:
        values = []
        for i, row in enumerate(self.rows, 1):
            try:
                values.append(row.condition())
            except ValueError as exc:
                self._message(f"第 {i} 色 · {exc}")
                return
        ranges = tuple(values)
        try:
            validate_color_ranges(ranges)
        except ValueError as exc:
            self._message(str(exc))
            return
        self.ranges = ranges
        super().accept()
