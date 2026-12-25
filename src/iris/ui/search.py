"""Local keyword and attribute filters for the current library or folder."""

from html import escape

from PySide6.QtCore import QPointF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPaintEvent, QPen, QResizeEvent, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from iris.domain.assets import SUPPORTED_FORMATS, AssetQuery
from iris.ui.color_picker import ColorButton, QuickColorPicker
from iris.ui.colors import ColorBar
from iris.ui.controls import restore_text
from iris.ui.style import icon
from iris.ui.theme import ui_color


class Choice(QComboBox):
    """A compact combo that highlights applied filters and elides long tag names."""

    def __init__(self, label: str, width: int, options: list[tuple[str, object]]) -> None:
        super().__init__()
        self.setAccessibleName(label)
        self.full_width = width
        self.setFixedSize(width, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMaxVisibleItems(12)
        for title, value in options:
            self.addItem(title, value)
        self.currentIndexChanged.connect(self._hint)
        self._hint()

    def _hint(self) -> None:
        self.setToolTip(f"<qt>{self.accessibleName()} · {escape(self.currentText())}</qt>")

    def paintEvent(self, event: QPaintEvent) -> None:
        active = self.currentIndex() > 0
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            bg = "#38334d" if active else ("#303139" if self.underMouse() else "#24252c")
            painter.setBrush(ui_color(bg))
            painter.setPen(ui_color("#a793f5" if self.hasFocus() else "#3f4049"))
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 6, 6)
            fg = "#d3c7ff" if active else "#c8c9d1"
            painter.setPen(ui_color(fg if self.isEnabled() else "#858694"))
            rect = self.rect().adjusted(10, 0, -23, 0)
            label = self.currentText()
            if not active and self.width() < self.full_width:
                label = label.removeprefix("全部")
            text = self.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, rect.width())
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            x, y = self.width() - 14, self.height() // 2
            painter.setPen(QPen(painter.pen().color(), 1.4))
            painter.drawLine(QPointF(x - 4, y - 2), QPointF(x, y + 2))
            painter.drawLine(QPointF(x, y + 2), QPointF(x + 4, y - 2))


class SearchBar(QWidget):
    changed = Signal(bool)  # Defer reads only while typing.

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("search")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        line = QHBoxLayout()
        layout.addLayout(line)
        line.setContentsMargins(22, 10, 22, 10)
        line.setSpacing(8)
        self.ai = QPushButton(icon("spark", "#c6b7ff"), "AI 搜图")
        self.ai.setObjectName("aiSwitch")
        self.ai.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ai.setCheckable(True)
        self.ai.setToolTip("展开本地语义搜索、以图搜图与索引管理")
        self.palette_button = ColorButton()
        self.colors = ColorBar()
        self.picker = QuickColorPicker(self.palette_button, self.colors.tolerance)
        self.palette_button.clicked.connect(self._toggle_picker)
        self.picker.selected.connect(self.colors.apply_color)
        self.picker.clear.clicked.connect(lambda: self.colors.apply_color(None))
        self.picker.more.clicked.connect(self._custom_color)
        self.colors.changed.connect(self._sync_picker)
        self.colors.changed.connect(self.changed)
        layout.addWidget(self.colors)
        self.field = Choice("搜索范围", 103, [
            ("全部字段", "all"), ("文件名", "name"), ("标签", "tag"),
            ("作者", "author"), ("备注", "note"), ("来源", "source_url"),
        ])
        self.text = QLineEdit()
        self.text.setObjectName("keywords")
        self.text.setAccessibleName("关键词搜索")
        self.text.setToolTip("搜索文件名、标签、作者、备注或来源 (Ctrl+F)")
        self.field.currentIndexChanged.connect(self._placeholder)
        self._placeholder()
        self.text.addAction(icon("search", "#a6a8b5"), QLineEdit.ActionPosition.LeadingPosition)
        self.text.setClearButtonEnabled(True)
        self.text.textChanged.connect(lambda value: self.changed.emit(bool(value)))
        self.text.returnPressed.connect(lambda: self.changed.emit(False))
        self.tag = Choice("完整标签", 118, [("全部标签", None)])
        self.rating = Choice("评分", 90, [("全部评分", None), ("未评分", 0)] + [
            (f"{n} 星", n) for n in range(5, 0, -1)
        ])
        self.orientation = Choice("图片方向", 90, [
            ("全部方向", None), ("横图", "landscape"), ("竖图", "portrait"), ("方图", "square")
        ])
        self.format = Choice("图片格式", 90, [("全部格式", None)] + [
            (fmt, fmt) for fmt in SUPPORTED_FORMATS
        ])
        self.clear = QPushButton("清除")
        self.clear.setObjectName("flat")
        self.clear.setToolTip("清除关键词和属性筛选，保留当前文件夹")
        self.clear.setAccessibleName("清除搜索和筛选")
        self.clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear.clicked.connect(lambda: self.reset())
        self.choices = (self.field, self.tag, self.rating, self.orientation, self.format)
        for choice in self.choices:
            choice.currentIndexChanged.connect(lambda: self.changed.emit(False))
        line.addWidget(self.field)
        line.addWidget(self.text, 1)
        for choice in self.choices[1:]:
            line.addWidget(choice)
        line.addWidget(self.clear)
        line.addWidget(self.palette_button)
        line.addWidget(self.ai)
        escape = QShortcut(QKeySequence("Esc"), self, activated=self.reset)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.hide()

    def _toggle_picker(self) -> None:
        if self.picker.isVisible():
            self.picker.hide()
            if not self.colors.query() and not self.colors.ranges:
                self.palette_button.setChecked(False)
        else:
            self.picker.reveal()

    def _sync_picker(self) -> None:
        color = self.colors.query()
        self.picker.set_color(color.hex if color else None)

    def _custom_color(self) -> None:
        self.picker.hide()
        self.colors.choose(self.picker.color)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        compact = event.size().width() < 960
        for choice, width in zip(self.choices, (80, 90, 68, 68, 78), strict=True):
            choice.setFixedWidth(width if compact else choice.full_width)
        self._placeholder()

    def _placeholder(self) -> None:
        scope = self.field.currentText() if self.field.currentIndex() else "关键词"
        shortcut = "  (Ctrl+F)" if self.width() >= 960 else ""
        self.text.setPlaceholderText(f"搜索{scope}{shortcut}")

    def query(self) -> AssetQuery:
        return AssetQuery(
            text=self.text.text().replace("\x00", "").strip(), field=self.field.currentData(),
            tag=self.tag.currentData(), rating=self.rating.currentData(),
            orientation=self.orientation.currentData(), format=self.format.currentData(),
            color=self.colors.query(), color_ranges=self.colors.ranges,
        )

    def apply_query(self, query: AssetQuery) -> None:
        self.picker.hide()
        with QSignalBlocker(self):
            restore_text(self.text, query.text)
            for choice, value in zip(self.choices, (
                query.field, query.tag, query.rating, query.orientation, query.format,
            ), strict=True):
                if choice is self.tag and value and choice.findData(value) < 0:
                    choice.addItem(value, value)
                choice.setCurrentIndex(choice.findData(value) if value is not None else 0)
            if query.color_ranges:
                self.colors.apply_ranges(query.color_ranges)
            else:
                self.colors.restore_filter(query.color)
            self._sync_picker()

    def set_tags(self, names: tuple[str, ...]) -> None:
        previous = self.tag.currentData()
        with QSignalBlocker(self):
            self.tag.clear()
            self.tag.addItem("全部标签", None)
            for name in names:
                self.tag.addItem(name, name)
            if previous is not None:
                if self.tag.findData(previous) < 0:
                    self.tag.addItem(previous, previous)
                self.tag.setCurrentIndex(self.tag.findData(previous))

    def focus_search(self) -> None:
        self.picker.hide()
        self.text.setFocus()
        self.text.selectAll()

    def reset(self, *, notify: bool = True) -> None:
        self.picker.hide()
        with QSignalBlocker(self):
            self.text.clear()
            self.colors.reset()
            self._sync_picker()
            for choice in self.choices:
                choice.setCurrentIndex(0)
        if notify:
            self.changed.emit(False)
