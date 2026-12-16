"""Toggle existing tags or add new ones without replacing partial memberships."""

from html import escape
from unicodedata import normalize

from PySide6.QtCore import QModelIndex, QSize, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from iris.domain.metadata import MetadataSelection
from iris.ui.controls import button
from iris.ui.style import icon


class TagDelegate(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        # Leave room for fractional font metrics on high-DPI displays.
        padding = 38 if index.data(Qt.ItemDataRole.DecorationRole) else 22
        return QSize(min(216, option.fontMetrics.horizontalAdvance(index.data()) + padding), 29)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_HasFocus)
        painter.setPen(QColor("#ad99ef") if hover else Qt.PenStyle.NoPen)
        painter.setBrush(index.data(Qt.ItemDataRole.BackgroundRole))
        painter.drawRoundedRect(option.rect.adjusted(1, 1, -1, -1), 6, 6)
        rect = option.rect.adjusted(9, 0, -9, 0)
        symbol = index.data(Qt.ItemDataRole.DecorationRole)
        if symbol:
            symbol.paint(painter, rect.x(), rect.center().y() - 7, 14, 14)
            rect.setLeft(rect.left() + 16)
        painter.setPen(index.data(Qt.ItemDataRole.ForegroundRole).color())
        label = option.fontMetrics.elidedText(index.data(), Qt.TextElideMode.ElideMiddle, rect.width())
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        painter.restore()


class TagList(QListWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("tagList")
        self.setItemDelegate(TagDelegate(self))
        self.setMouseTracking(True)
        self.checked = icon("check", "#e3ddff")
        self.unchecked = icon("plus", "#b5b6c3")
        self.setAccessibleName("标签，按空格切换")
        self.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setSpacing(3)
        self.setFixedHeight(78)
        self.itemClicked.connect(self.toggle)
        self.total = 0
        self.by_key: dict[str, QListWidgetItem] = {}

    def populate(self, data: MetadataSelection) -> None:
        self.clear()
        self.by_key.clear()
        self.total = len(data.asset_ids)
        for tag in sorted(data.tag_usage, key=lambda t: -t.count):
            self._insert(tag.name, tag.count)
        self.setVisible(bool(self.count()))
        self.scrollToTop()

    def _insert(self, name: str, count: int) -> QListWidgetItem:
        item = QListWidgetItem(self)
        item.setData(Qt.ItemDataRole.UserRole, (name, count))
        self.by_key[name.casefold()] = item
        self._render(item, count)
        return item

    def _render(self, item: QListWidgetItem, count: int) -> None:
        name, _ = item.data(Qt.ItemDataRole.UserRole)
        item.setData(Qt.ItemDataRole.UserRole + 1, count)
        if count == self.total:
            label, fg, bg, hint = name, "#e3ddff", "#453960", "全部选中，点击移除"
            item.setIcon(self.checked)
        elif count == 0:
            label, fg, bg, hint = name, "#b5b6c3", "#2e3039", "未选中，点击添加"
            if 0 < item.data(Qt.ItemDataRole.UserRole)[1] < self.total:
                hint = "已设为全部移除，点击恢复原值"
            item.setIcon(self.unchecked)
        else:
            label = f"{name}  {count}/{self.total}"
            fg, bg, hint = "#f7d4a4", "#453930", "部分已有，点击全部添加"
            item.setData(Qt.ItemDataRole.DecorationRole, None)
        item.setText(label)
        item.setForeground(QColor(fg))
        item.setBackground(QColor(bg))
        item.setToolTip(f"<qt>{escape(name)}<br>{hint}</qt>")
        item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{name}，{hint}")

    def toggle(self, item: QListWidgetItem) -> None:
        _, original = item.data(Qt.ItemDataRole.UserRole)
        current = item.data(Qt.ItemDataRole.UserRole + 1)
        if current == self.total:
            target = 0
        elif current == 0 and 0 < original < self.total:
            target = original
        else:
            target = self.total
        self._render(item, target)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return) and self.currentItem():
            self.toggle(self.currentItem())
        else:
            super().keyPressEvent(event)

    def check_name(self, name: str) -> None:
        item = self.by_key.get(name.casefold())
        if item is None:
            item = self._insert(name, 0)
        self._render(item, self.total)
        self.show()
        self.scrollToItem(item)


class TagChoices(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tags = TagList()
        layout.addWidget(self.tags)
        row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("新标签，用逗号分隔")
        self.entry.setAccessibleName("新标签")
        self.entry.returnPressed.connect(self.accept_names)
        row.addWidget(self.entry)
        add = button("", "plus", "flat")
        add.setFixedWidth(36)
        add.setAccessibleName("加入标签")
        add.setToolTip("加入标签 (Enter)")
        add.clicked.connect(self.accept_names)
        row.addWidget(add)
        layout.addLayout(row)

    def populate(self, data: MetadataSelection) -> None:
        self.entry.clear()
        self.tags.populate(data)

    def _names(self) -> list[str]:
        parts = self.entry.text().replace("，", ",").split(",")
        return [normalize("NFC", name.strip()) for name in parts if name.strip()]

    def accept_names(self) -> None:
        for name in self._names():
            self.tags.check_name(name)
        self.entry.clear()

    def changes(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        # Save also accepts names typed without pressing Enter.
        add = {}
        for name in self._names():
            add.setdefault(name.casefold(), name)
        remove = []
        for key, item in self.tags.by_key.items():
            name, before = item.data(Qt.ItemDataRole.UserRole)
            after = item.data(Qt.ItemDataRole.UserRole + 1)
            if after != before and key not in add:
                if after:
                    add[key] = name
                else:
                    remove.append(name)
        return tuple(add.values()), tuple(remove)
