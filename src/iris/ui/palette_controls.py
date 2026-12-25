"""Group navigation and inline editors shared by the palette manager."""

from html import escape
from uuid import UUID

from PySide6.QtCore import QModelIndex, QPoint, QRect, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QContextMenuEvent, QIcon, QKeyEvent, QMouseEvent, QPainter, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTreeWidgetItem, QWidget,
)

from iris.domain.colors import normalize_hex
from iris.domain.saved_palettes import PaletteCatalog, PaletteTarget, UNGROUPED
from iris.ui.colors import choose_color
from iris.ui.controls import restore_text
from iris.ui.folders import NavigationTree
from iris.ui.palette_popups import PaletteGroupBox
from iris.ui.style import icon
from iris.ui.theme import ui_color


def label(text: str, kind: str = "", *, elide: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(kind)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if elide:
        widget.setMinimumWidth(0)
        widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return widget


def palette_icon(palette: PaletteTarget) -> QIcon:
    if not palette.preview:
        return icon("board", "#9493a3")
    canvas = QPixmap(64, 64)
    canvas.fill(Qt.GlobalColor.transparent)
    with QPainter(canvas) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(4):
            painter.setBrush(QColor(palette.preview[i % len(palette.preview)]))
            painter.drawRoundedRect(2 + i % 2 * 32, 2 + i // 2 * 32, 28, 28, 6, 6)
    return QIcon(canvas)


class PaletteTree(NavigationTree):
    selected = Signal(str, object)
    command = Signal(str, QPoint)
    moved = Signal(object, str)
    drag_status = Signal(str, str)
    _TOOLS = 32

    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("调色盘分组，拖动调色盘移组，F2 重命名，右键查看更多操作")
        self.setColumnCount(3)
        self.setSelectionBehavior(self.SelectionBehavior.SelectRows)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setIndentation(15)
        self.setExpandsOnDoubleClick(False)
        self._more = icon("more", "#bdbaca")
        self._press: tuple[UUID, QPoint] | None = None
        self._dragging = False
        self._cursor = QPoint()
        self._drop_group = ""
        self._scroll = QTimer(self)
        self._scroll.setInterval(28)
        self._scroll.timeout.connect(self._pan)
        self.groups: dict[str, QTreeWidgetItem] = {}
        self.palettes: dict[UUID, QTreeWidgetItem] = {}
        self.currentItemChanged.connect(self._select)

    def _select(self, item: QTreeWidgetItem | None) -> None:
        if item is not None:
            group = item.parent() or item
            self.selected.emit(group.text(0), item.data(0, Qt.ItemDataRole.UserRole))

    def display(self, catalog: PaletteCatalog, group: str, target: UUID | None) -> None:
        self.cancel_drag()
        collapsed = {name for name, item in self.groups.items() if item.childCount() and not item.isExpanded()}
        with QSignalBlocker(self):
            self.clear()
            self.groups.clear()
            self.palettes.clear()
            self._depth = 2
            self._largest_count = 0
            for name in catalog.groups:
                item = QTreeWidgetItem(self, [name])
                item.setIcon(0, icon("folder", "#bcb4d9"))
                item.setToolTip(0, f"<qt>{escape(name)}</qt>")
                item.setToolTip(2, "分组操作")
                self.groups[name] = item
            for palette in sorted(catalog.targets, key=lambda p: p.name.casefold()):
                item = QTreeWidgetItem(self.groups[palette.group], [palette.name, f"{palette.count} 色"])
                item.setData(0, Qt.ItemDataRole.UserRole, palette.id)
                item.setIcon(0, palette_icon(palette))
                badge = " · 当前收藏目标" if palette.id == target else ""
                item.setToolTip(0, f"<qt>{escape(palette.label + badge)}</qt>")
                item.setToolTip(2, "调色盘操作")
                self._largest_count = max(self._largest_count, palette.count, len(catalog.targets))
                self.palettes[palette.id] = item
            for name, item in self.groups.items():
                item.setText(1, str(item.childCount()))
                item.setExpanded(name not in collapsed)
            self._fit_names()
            selected = self.palettes[catalog.current.id] if catalog.current else self.groups.get(group)
            if selected:
                if selected.parent():
                    selected.parent().setExpanded(True)
                self.setCurrentItem(selected)
                self.scrollToItem(selected)

    def _fit_names(self) -> None:
        width = self.fontMetrics().horizontalAdvance(f"{self._largest_count} 色") + 12
        self.setColumnWidth(2, self._TOOLS)
        self.setColumnWidth(1, width)
        self.setColumnWidth(0, max(85, self.viewport().width() - width - self._TOOLS))

    def drawRow(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        super().drawRow(painter, option, index)
        row = option.rect
        item = self.itemFromIndex(index)
        hovered = self._hover_y is not None and row.top() <= self._hover_y <= row.bottom()
        if self._dragging:
            if self._drop_group and self._drop_group == (item.parent() or item).text(0):
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(ui_color("#b9a7ff"), 1) if not item.parent() else Qt.PenStyle.NoPen)
                painter.setBrush(QColor(174, 147, 255, 45))
                painter.drawRoundedRect(row.adjusted(1, 1, -1, -1), 6, 6)
                painter.restore()
        elif item.parent() is None or hovered or item.isSelected():
            right = self.columnViewportPosition(2)
            self._more.paint(painter, right + 6, row.center().y() - 9, 20, 20)

    def _request(self, point: QPoint, action: str = "menu") -> None:
        if QApplication.activePopupWidget():
            return
        item = self.itemAt(point)
        if not item:
            if action == "menu":
                self.command.emit("blank", self.viewport().mapToGlobal(point))
            return
        self.setCurrentItem(item, 0)
        self.command.emit(action, self.viewport().mapToGlobal(point))

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        if event.reason() == QContextMenuEvent.Reason.Keyboard and self.currentItem():
            self._request(self.visualItemRect(self.currentItem()).center())
        else:
            self._request(event.pos())
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if self._press and key == Qt.Key.Key_Escape:
            self.cancel_drag()
            return
        if self.currentItem():
            at = self.visualItemRect(self.currentItem()).center()
            if key == Qt.Key.Key_Menu or (
                key == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.ShiftModifier
            ):
                self._request(at)
                return
            if key in (Qt.Key.Key_F2, Qt.Key.Key_Delete):
                if not event.isAutoRepeat():
                    self._request(at, "edit" if key == Qt.Key.Key_F2 else "delete")
                return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.cancel_drag()
        point = event.position().toPoint()
        item = self.itemAt(point)
        # Qt normally selects on press. Wait for release so a menu or drag cannot
        # start a background read that disables and rebuilds the pressed row.
        if event.button() == Qt.MouseButton.RightButton:
            return
        if item and event.button() == Qt.MouseButton.LeftButton:
            if self.columnAt(point.x()) == 2:
                return
            if item.parent():
                self.begin_palette_press(item.data(0, Qt.ItemDataRole.UserRole), point)
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton and self.columnAt(point.x()) != 2:
            item = self.itemAt(point)
            if item and point.x() >= self.visualItemRect(item).left():
                self._request(point, "edit")

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._press or not event.buttons() & Qt.MouseButton.LeftButton:
            super().mouseMoveEvent(event)
            return
        self.track_palette(event.position().toPoint())

    def begin_palette_press(self, key: UUID, point: QPoint) -> None:
        self._press = key, point

    def track_palette(self, point: QPoint) -> None:
        if not self._press:
            return
        self._cursor = point
        if not self._dragging:
            if (self._cursor - self._press[1]).manhattanLength() < QApplication.startDragDistance():
                return
            self._dragging = True
            self._scroll.start()
            self.drag_status.emit(self.palettes[self._press[0]].text(0), "")
        self._update_drop()

    def _pan(self) -> None:
        if self.viewport().rect().contains(self._cursor):
            y = self._cursor.y()
            if y < 24 or y >= self.viewport().height() - 24:
                bar = self.verticalScrollBar()
                bar.setValue(bar.value() + (-12 if y < 24 else 12))
                self._update_drop()

    def _update_drop(self) -> None:
        previous = self._drop_group
        self._drop_group = ""
        item = self.itemAt(self._cursor) if self.viewport().rect().contains(self._cursor) else None
        if item and self._press:
            group = item.parent() or item
            if group is not self.palettes[self._press[0]].parent():
                self._drop_group = group.text(0)
        if self._drop_group != previous and self._press:
            self.drag_status.emit(self.palettes[self._press[0]].text(0), self._drop_group)
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor if self._drop_group
                                  else Qt.CursorShape.ForbiddenCursor)
        self.viewport().update()

    def cancel_drag(self) -> bool:
        if not self._press:
            return False
        if self._dragging:
            self.drag_status.emit("", "")
        self._press = None
        self._dragging = False
        self._drop_group = ""
        self._scroll.stop()
        self.viewport().unsetCursor()
        self.viewport().update()
        return True

    def release_palette(self, point: QPoint) -> UUID | None:
        """Return the clicked id only when neither a drag nor a cancellation occurred."""
        if not self._press:
            return None
        key, _ = self._press
        dragging = self._dragging
        if dragging:
            self._cursor = point
            self._update_drop()
        group = self._drop_group
        self.cancel_drag()
        if group:
            self.moved.emit(key, group)
        return None if dragging else key

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        if self._press and event.button() == Qt.MouseButton.LeftButton:
            key = self.release_palette(point)
            if key and self.itemAt(point) is self.palettes[key]:
                self.setCurrentItem(self.palettes[key], 0)
            return
        if event.button() == Qt.MouseButton.RightButton or (
            event.button() == Qt.MouseButton.LeftButton and self.columnAt(point.x()) == 2
        ):
            self._request(point)
            return
        super().mouseReleaseEvent(event)


class _PaletteRow(QStyledItemDelegate):
    """Show the four cached preview colors without opening every palette."""

    def __init__(self, parent: QListWidget) -> None:
        super().__init__(parent)
        self._more = icon("more", "#c9c8d7")

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        target: PaletteTarget = index.data(Qt.ItemDataRole.UserRole)
        rect = option.rect.adjusted(0, 2, -2, -3)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        state = option.state
        background = "#272831" if state & QStyle.StateFlag.State_MouseOver else "#202127"
        painter.setBrush(ui_color("#333047" if state & QStyle.StateFlag.State_Selected else background))
        painter.setPen(ui_color("#393a43"))
        painter.drawRoundedRect(rect, 8, 8)
        x, y = rect.left() + 14, rect.center().y()
        for i in range(4):
            sample = QRect(x + 36 * i, y - 17, 32, 34)
            if i < len(target.preview):
                painter.setBrush(QColor(target.preview[i]))
                painter.setPen(QColor(255, 255, 255, 40))
            else:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(ui_color("#393a43"))
            painter.drawRoundedRect(sample, 5, 5)
        name = QRect(x + 160, y - 21, rect.width() - 230, 21)
        painter.setPen(ui_color("#f3f3f7"))
        painter.drawText(name, Qt.AlignmentFlag.AlignVCenter, option.fontMetrics.elidedText(
            target.name, Qt.TextElideMode.ElideRight, name.width(),
        ))
        name.translate(0, 22)
        current = index.data(Qt.ItemDataRole.UserRole + 1)
        painter.setPen(ui_color("#c6b7ff" if current else "#a6a8b5"))
        painter.drawText(name, Qt.AlignmentFlag.AlignVCenter,
                         f"{target.count} 色" + ("   ·   当前收藏目标" if current else ""))
        self._more.paint(painter, rect.right() - 30, y - 9, 20, 20)
        painter.restore()


class PaletteOverview(QListWidget):
    requested = Signal(object, str, QPoint)

    def __init__(self, tree: PaletteTree) -> None:
        super().__init__()
        self._tree = tree
        self.setObjectName("paletteOverview")
        self.setAccessibleName("组内调色盘，点击打开，拖到左侧分组移动，右键查看更多操作")
        self.setMouseTracking(True)
        self.setItemDelegate(_PaletteRow(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def display(self, catalog: PaletteCatalog, group: str, target: UUID | None) -> None:
        self.clear()
        members = (p for p in catalog.targets if p.group == group)
        for palette in sorted(members, key=lambda p: p.name.casefold()):
            item = QListWidgetItem(palette.name, self)
            item.setSizeHint(QSize(0, 74))
            item.setData(Qt.ItemDataRole.UserRole, palette)
            item.setData(Qt.ItemDataRole.UserRole + 1, palette.id == target)
            item.setToolTip(f"<qt>{escape(palette.label)}</qt>")

    def _request(self, point: QPoint, action: str) -> None:
        if (item := self.itemAt(point)) and not QApplication.activePopupWidget():
            self.requested.emit(item.data(Qt.ItemDataRole.UserRole).id, action,
                                self.viewport().mapToGlobal(point))

    def _tree_point(self, point: QPoint) -> QPoint:
        return self._tree.viewport().mapFromGlobal(self.viewport().mapToGlobal(point))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._tree.cancel_drag()
        super().mousePressEvent(event)
        point = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton and (item := self.itemAt(point)):
            key = item.data(Qt.ItemDataRole.UserRole).id
            self._tree.begin_palette_press(key, self._tree_point(point))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._tree.track_palette(self._tree_point(event.position().toPoint()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        point = event.position().toPoint()
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.RightButton:
            self._request(point, "menu")
        elif event.button() == Qt.MouseButton.LeftButton:
            key = self._tree.release_palette(self._tree_point(point))
            if key and (item := self.itemAt(point)) and item.data(Qt.ItemDataRole.UserRole).id == key:
                self._request(point, "menu" if point.x() >= self.viewport().width() - 42 else "open")

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self._request(event.pos(), "menu")
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._tree.cancel_drag():
            return
        commands = {Qt.Key.Key_Return: "open", Qt.Key.Key_Enter: "open", Qt.Key.Key_Menu: "menu",
                    Qt.Key.Key_F2: "edit", Qt.Key.Key_Delete: "delete"}
        if event.key() == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.ShiftModifier:
            commands[Qt.Key.Key_F10] = "menu"
        if self.currentItem() and event.key() in commands:
            if not event.isAutoRepeat():
                self._request(self.visualItemRect(self.currentItem()).center(), commands[event.key()])
            return
        super().keyPressEvent(event)


class PaletteEditor(QWidget):
    """One inline row for new items, names, group changes and destructive confirmations."""

    submitted = Signal()
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("paletteForm")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.mode = ""
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(8)
        self.title = label("", "formTitle")
        self.title.setWordWrap(True)
        self.title.setMinimumWidth(0)
        self.pick = QPushButton()
        self.pick.setFixedWidth(38)
        self.pick.setToolTip("打开选色器")
        self.pick.setAccessibleName("打开选色器")
        self.pick.clicked.connect(self._pick)
        self.value = QLineEdit()
        self.value.setAccessibleName("HEX 色值")
        self.value.setPlaceholderText("#RRGGBB")
        self.value.setFixedWidth(103)
        self.value.setObjectName("hexEntry")
        self.value.textChanged.connect(self._sample)
        self.value.returnPressed.connect(self.submitted)
        self.name = QLineEdit()
        self.name.setClearButtonEnabled(True)
        self.name.setMinimumWidth(72)
        self.name.returnPressed.connect(self.submitted)
        self.groups = PaletteGroupBox()
        self.groups.setMinimumWidth(92)
        self.groups.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.groups.setAccessibleName("选择分组")
        self.cancel = QPushButton("取消")
        self.cancel.clicked.connect(self.cancelled)
        self.confirm = QPushButton()
        self.confirm.clicked.connect(self.submitted)
        for control in (self.title, self.pick, self.value, self.name, self.groups, self.cancel, self.confirm):
            row.addWidget(control)
        row.setStretch(3, 2)
        row.setStretch(4, 2)
        self.hide()

    def begin(
        self, mode: str, title: str, *, name: str = "", group: str = UNGROUPED,
        groups: tuple[str, ...] = (), accept: str = "保存", danger: bool = False,
    ) -> None:
        self.mode = mode
        # Keep the action and the color count in view even for a pasted, very long name.
        shown = self.title.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, 480) if danger else title
        self.title.setText(shown)
        self.title.setToolTip(f"<qt>{escape(title)}</qt>")
        self.title.setSizePolicy(QSizePolicy.Policy.Expanding if danger else QSizePolicy.Policy.Preferred,
                                 QSizePolicy.Policy.Preferred)
        self.pick.setVisible(mode == "add")
        self.value.setVisible(mode == "add")
        self.value.clear()
        self._sample()
        self.name.setVisible(not danger and mode != "move")
        self.name.setAccessibleName("名称")
        self.name.setPlaceholderText("色名（可选）" if mode in ("add", "color") else "输入名称")
        restore_text(self.name, name)
        self.groups.setVisible(bool(groups))
        self.groups.clear()
        self.groups.addItems(groups)
        self.groups.setCurrentText(group)
        self.confirm.setText(accept)
        self.confirm.setObjectName("danger" if danger else "primary")
        self.confirm.style().unpolish(self.confirm)
        self.confirm.style().polish(self.confirm)
        self.show()
        if danger:
            self.cancel.setFocus()
        elif mode == "move":
            self.groups.setFocus()
        elif mode == "add":
            self.value.setFocus()
        else:
            self.name.selectAll()
            self.name.setFocus()

    def finish(self) -> None:
        self.mode = ""
        self.hide()

    def _sample(self) -> None:
        raw = self.value.text().strip()
        try:
            value = normalize_hex(raw if raw.startswith("#") else "#" + raw)
        except ValueError:
            self.pick.setIcon(icon("palette"))
            self.pick.setStyleSheet("")
        else:
            self.pick.setIcon(QIcon())
            self.pick.setStyleSheet(f"background: {value}; border: 1px solid #898995;")

    def _pick(self) -> None:
        current = self.value.text().strip().removeprefix("#")
        color = QColor("#" + current)
        chosen = choose_color(self, color if color.isValid() else QColor("#B9A7FF"), "添加颜色")
        if chosen.isValid():
            self.value.setText(chosen.name().upper())
            self.name.setFocus()
