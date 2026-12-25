"""Ordered palette tiles. A drag proposes one change, the database owns the order."""

from collections.abc import Callable
from html import escape
from uuid import UUID

from PySide6.QtCore import QEvent, QModelIndex, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction, QColor, QContextMenuEvent, QFont, QFontMetrics, QKeyEvent, QMouseEvent, QPainter,
    QPaintEvent, QPen, QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
)

from iris.domain.saved_palettes import SavedSwatch
from iris.ui.palette_popups import PaletteMenu
from iris.ui.style import icon
from iris.ui.theme import ui_color


class _Tile(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return self.parent().gridSize()

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        color: SavedSwatch = index.data(Qt.ItemDataRole.UserRole)
        rect = option.rect.adjusted(3, 3, -3, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected or hovered:
            painter.setPen(QPen(ui_color("#bba9ff"), 2) if selected else Qt.PenStyle.NoPen)
            painter.setBrush(ui_color("#29263a" if selected else "#25262e"))
            painter.drawRoundedRect(rect, 9, 9)
        swatch = rect.adjusted(5, 5, -5, -54)
        painter.setPen(QColor(255, 255, 255, 38))
        painter.setBrush(QColor(color.hex))
        painter.drawRoundedRect(swatch, 6, 6)
        name = QRect(swatch.left(), swatch.bottom() + 6, swatch.width(), 21)
        if color.name:
            painter.setPen(ui_color("#f0ecfb"))
            text = option.fontMetrics.elidedText(color.name, Qt.TextElideMode.ElideRight, name.width())
            painter.drawText(name, Qt.AlignmentFlag.AlignCenter, text)
            name.translate(0, 20)
        else:
            name.translate(0, 7)
        code_font = QFont("Consolas")
        code_font.setPixelSize(13)
        if QFontMetrics(code_font).horizontalAdvance(color.hex) > name.width():
            code_font.setPixelSize(max(9, name.width() // 7))
        painter.setFont(code_font)
        painter.setPen(ui_color("#d2c5ff" if selected else "#b1b2c4"))
        painter.drawText(name, Qt.AlignmentFlag.AlignCenter, color.hex)
        painter.restore()


class SwatchGrid(QListWidget):
    moved = Signal(object, int)
    rename = Signal()
    copy = Signal()
    source = Signal()
    remove = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("swatchGrid")
        self.setAccessibleName("调色盘色块，拖动排序，双击命名，右键或 Shift+F10 显示操作")
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.setEditTriggers(QListWidget.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setMinimumHeight(112)
        self.setItemDelegate(_Tile(self))
        self._press: QPoint | None = None
        self._cursor = QPoint()
        self._drop = -1
        self._scroll = QTimer(self)
        self._scroll.setInterval(24)
        self._scroll.timeout.connect(self._pan)
        self.itemDoubleClicked.connect(lambda _: self.rename.emit())
        self._menu_item: QListWidgetItem | None = None
        self.menu = PaletteMenu(self)
        self._action("编辑色名\tF2", "edit", self.rename.emit)
        self._action("复制 HEX\tCtrl+C", "copy", self.copy.emit)
        self._source = self._action("查看来源", "image", self.source.emit)
        self.menu.addSeparator()
        self._previous = self._action("前移", "prev", lambda: self._move_to(self.currentRow() - 1))
        self._next = self._action("后移", "next", lambda: self._move_to(self.currentRow() + 1))
        self._first = self._action("移到最前", "up", lambda: self._move_to(0))
        self._last = self._action("移到最后", "down", lambda: self._move_to(self.count() - 1))
        self.menu.addSeparator()
        self._action("移除颜色\tDelete", "minus", self.remove.emit)
        self.currentItemChanged.connect(self._cancel_menu)

    def _action(self, text: str, symbol: str, callback: Callable[[], None]) -> QAction:
        action = self.menu.addAction(icon(symbol), text)

        def invoke() -> None:
            item = self._menu_item
            self._cancel_menu()
            if item is not None and item is self.currentItem() and self.isEnabled() and action.isEnabled():
                callback()

        action.triggered.connect(invoke)
        return action

    def _move_to(self, row: int) -> None:
        swatch = self.currentItem().data(Qt.ItemDataRole.UserRole)
        self.moved.emit(swatch.id, row)

    def _cancel_menu(self) -> None:
        self._menu_item = None
        if self.menu.isVisible():
            self.menu.close()

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self._cancel_menu()
            self._cancel_drag()
        super().changeEvent(event)

    def _popup(self, point: QPoint | None = None) -> None:
        # Native menus may also be requested after a right-button release.
        if not self.isEnabled() or self.menu.isVisible():
            return
        self._cancel_drag()
        item = self.itemAt(point) if point is not None else self.currentItem()
        if not item:
            return
        if point is None:
            self.scrollToItem(item)
            point = self.visualItemRect(item).center()
        self.setCurrentItem(item)
        self._menu_item = item
        swatch = item.data(Qt.ItemDataRole.UserRole)
        self._source.setEnabled(bool(swatch.asset_id and not swatch.source_trashed))
        for action in (self._previous, self._first):
            action.setEnabled(self.currentRow() > 0)
        for action in (self._next, self._last):
            action.setEnabled(self.currentRow() < self.count() - 1)
        self.menu.popup(self.viewport().mapToGlobal(point))

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self._popup(None if event.reason() == QContextMenuEvent.Reason.Keyboard else event.pos())
        event.accept()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        # Reserving the scrollbar gutter even when hidden avoids an extra row
        # alternately appearing and disappearing when Qt updates the viewport.
        width = max(1, self.width() - self.verticalScrollBar().sizeHint().width() - 4)
        columns = max(1, width // 100)
        cell = max(1, width // columns)
        height = min(210, self.height() - 12) if self.count() <= columns else min(158, cell + 48)
        size = QSize(cell, max(112, height))
        if self.gridSize() != size:
            self.setGridSize(size)

    def populate(self, colors: tuple[SavedSwatch, ...], selected: UUID | None = None) -> None:
        self._cancel_drag()
        self.clear()
        row = 0
        for i, color in enumerate(colors):
            item = QListWidgetItem(color.name or color.hex, self)
            item.setData(Qt.ItemDataRole.UserRole, color)
            item.setToolTip(f"<qt>{escape(color.name)}  {color.hex}</qt>")
            if color.id == selected:
                row = i
        self._fit()
        if colors:
            self.setCurrentRow(row)
            self.scrollToItem(self.currentItem())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Menu or (
            key == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.ShiftModifier
        ):
            self._popup()
        elif key == Qt.Key.Key_Escape and self._press is not None:
            self._cancel_drag()
        elif self.currentRow() < 0:
            super().keyPressEvent(event)
        elif key in (Qt.Key.Key_F2, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.rename.emit()
        elif key == Qt.Key.Key_Delete and not event.isAutoRepeat():
            self.remove.emit()
        elif key == Qt.Key.Key_C and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.copy.emit()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._cancel_drag()
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        point = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton and self.itemAt(point):
            self._press = point
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            super().mouseMoveEvent(event)
            return
        self._cursor = event.position().toPoint()
        if self._drop < 0 and (self._cursor - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        self._scroll.start()
        self._update_drop()

    def _pan(self) -> None:
        if self._press is None:
            return
        y = self._cursor.y()
        if 0 <= y < 24 or self.viewport().height() - 24 < y <= self.viewport().height():
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + (-12 if y < 24 else 12))
            self._update_drop()

    def _update_drop(self) -> None:
        point = self._cursor
        self._drop = -1
        if self.viewport().rect().contains(point) and self.count():
            row = self.indexAt(point).row()
            if row < 0:
                last = self.visualItemRect(self.item(self.count() - 1))
                if point.y() >= last.top():
                    self._drop = self.count() - 1
            else:
                self._drop = row
        self.viewport().update()

    def _cancel_drag(self) -> None:
        self._press = None
        self._drop = -1
        self._scroll.stop()
        self.viewport().unsetCursor()
        self.viewport().update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._popup(event.position().toPoint())
            event.accept()
            return
        source, dest = self.currentItem(), self._drop
        self._cancel_drag()
        super().mouseReleaseEvent(event)
        if source and event.button() == Qt.MouseButton.LeftButton and dest >= 0 and dest != self.row(source):
            self.moved.emit(source.data(Qt.ItemDataRole.UserRole).id, dest)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._drop < 0 or not self.currentItem():
            return
        rect = self.visualItemRect(self.item(self._drop))
        with QPainter(self.viewport()) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(ui_color("#cdbdff"), 3))
            x = rect.right() if self._drop > self.currentRow() else rect.left() + 1
            painter.drawLine(x, rect.top() + 6, x, rect.bottom() - 6)
            painter.setBrush(QColor(self.currentItem().data(Qt.ItemDataRole.UserRole).hex))
            painter.setPen(QPen(QColor("#ffffff"), 1.5))
            painter.drawRoundedRect(QRect(self._cursor + QPoint(6, 6), QSize(40, 40)), 5, 5)
