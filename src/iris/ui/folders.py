"""Virtual folder navigation and dialogs. All edits run on the window's task queue."""

from collections.abc import Callable
from functools import partial
from html import escape
from uuid import UUID

from PySide6.QtCore import QEvent, QModelIndex, QPoint, QPointF, QRect, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QPainter, QPen, QPolygonF, QResizeEvent
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMenu, QMessageBox,
    QPushButton, QStyleOptionViewItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from iris.domain.folders import Folder
from iris.services import FolderService
from iris.ui.controls import button
from iris.ui.smart_folders import SmartMenu
from iris.ui.style import NAV_FOCUS, NAV_HOVER, NAV_SELECTED, NAV_SELECTED_HOVER, icon
from iris.ui.theme import ui_color


class NavigationTree(QTreeWidget):
    """Two-column sidebar with a single hit target across each row."""

    def __init__(self) -> None:
        super().__init__()
        self.setHeaderHidden(True)
        self.setColumnCount(2)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.setHorizontalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.setIndentation(16)
        self._hover_y: int | None = None
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._depth = 0
        self._largest_count = 0
        self.setUniformRowHeights(True)
        self.currentItemChanged.connect(self.reveal_current)

    def viewportEvent(self, event: QEvent) -> bool:
        # Both columns and the expansion arrow share a single hover target.
        if event.type() in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove):
            self._hover_y = event.position().toPoint().y()
        elif event.type() == QEvent.Type.HoverLeave:
            self._hover_y = None
            self.viewport().update()
        return super().viewportEvent(event)

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        if dx or self._hover_y is not None:
            self.viewport().update()

    def drawRow(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        # Paint visible rows as one rounded surface. Keep Qt's native item geometry,
        # hit testing, keyboard navigation and accessibility for both columns.
        item = self.itemFromIndex(index)
        row = option.rect
        name = self.visualRect(index)
        count = self.visualRect(index.siblingAtColumn(1))
        enabled = self.isEnabled() and not item.isDisabled()
        selected = item.isSelected()
        hovered = enabled and self._hover_y is not None and row.top() <= self._hover_y <= row.bottom()
        focused = self.hasFocus() and self.currentItem() is item
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected or hovered or focused:
            fill = NAV_SELECTED_HOVER if hovered else NAV_SELECTED
            if not selected:
                fill = NAV_HOVER if hovered else "transparent"
            painter.setBrush(ui_color(fill))
            painter.setPen(QPen(ui_color(NAV_FOCUS), 1) if focused else Qt.PenStyle.NoPen)
            painter.drawRoundedRect(row.toRectF().adjusted(0.5, 1.5, -0.5, -1.5), 7, 7)

        if not enabled:
            painter.setOpacity(0.5)
        if item.childCount():
            painter.save()
            painter.translate(name.left() - self.indentation() / 2, row.center().y())
            if item.isExpanded():
                painter.rotate(90)
            painter.setPen(QPen(ui_color("#babac6"), 1.5, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPolyline(QPolygonF([QPointF(-1.5, -3), QPointF(1.5, 0), QPointF(-1.5, 3)]))
            painter.restore()
        item.icon(0).paint(painter, QRect(name.left(), row.top(), 17, row.height()))
        name.adjust(23, 0, -4, 0)
        painter.setPen(ui_color("#f2edff" if selected else "#d6d6e2"))
        label = option.fontMetrics.elidedText(item.text(0), Qt.TextElideMode.ElideRight, name.width())
        painter.drawText(name, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        painter.setPen(ui_color("#cfc4f6" if selected else "#a6a8b5"))
        painter.drawText(count.adjusted(0, 0, -9, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                         item.text(1))
        painter.restore()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_names()
        if self.currentItem():
            self.scrollToItem(self.currentItem())
            self.reveal_current()

    def _fit_names(self) -> None:
        # Keep a readable name even if indentation takes up the whole viewport.
        required = self.indentation() * self._depth + 86
        self.setColumnWidth(1, max(36, self.fontMetrics().horizontalAdvance(str(self._largest_count)) + 12))
        self.setColumnWidth(0, max(self.viewport().width() - self.columnWidth(1), required))

    def reveal_current(self) -> None:
        item = self.currentItem()
        if item:
            depth = item.data(1, Qt.ItemDataRole.UserRole) or 1
            self.horizontalScrollBar().setValue((depth - 1) * self.indentation())


class FolderTree(NavigationTree):
    def __init__(self) -> None:
        super().__init__()
        self.setAccessibleName("虚拟文件夹")
        self.items: dict[UUID, QTreeWidgetItem] = {}
        self.include_subfolders = False

    def populate(self, folders: tuple[Folder, ...], exclude: UUID | None = None) -> None:
        collapsed = {
            key for key, item in self.items.items() if item.childCount() and not item.isExpanded()
        }
        self.clear()
        self.items.clear()
        self._depth = 0
        symbol = icon("folder", "#bcb4d9")
        for folder in folders:
            # Parents come first. Omitting a parent also excludes every descendant.
            if folder.id == exclude or (folder.parent_id and folder.parent_id not in self.items):
                continue
            parent = self.items[folder.parent_id] if folder.parent_id else self
            item = QTreeWidgetItem(parent, [folder.name])
            depth = 1 + parent.data(1, Qt.ItemDataRole.UserRole) if folder.parent_id else 1
            self._depth = max(self._depth, depth)
            item.setData(1, Qt.ItemDataRole.UserRole, depth)
            item.setData(0, Qt.ItemDataRole.UserRole, folder)
            item.setIcon(0, symbol)
            item.setToolTip(0, f"<qt>{escape(folder.name)}</qt>")
            item.setExpanded(folder.id not in collapsed)
            self.items[folder.id] = item
        self.show_counts(self.include_subfolders)

    def show_counts(self, include_subfolders: bool) -> None:
        """Update counts in place, preserving collapsed rows, focus and selection."""
        self.include_subfolders = include_subfolders
        self._largest_count = 0
        for item in self.items.values():
            folder: Folder = item.data(0, Qt.ItemDataRole.UserRole)
            count = folder.asset_count
            hint = f"直接归类 {count} 张"
            if include_subfolders and item.childCount() and folder.subtree_count is not None:
                count = folder.subtree_count
                hint += f"，含子文件夹共 {count} 张（已去重）"
            item.setText(1, str(count))
            item.setToolTip(1, hint)
            self._largest_count = max(self._largest_count, count)
        self._fit_names()

    def browsing_subfolders(self) -> bool:
        selected = self.selectedItems()
        return bool(self.include_subfolders and selected and selected[0].childCount())

    def selected_folder(self) -> Folder | None:
        selected = self.selectedItems()
        return selected[0].data(0, Qt.ItemDataRole.UserRole) if selected else None


class FolderPicker(QDialog):
    def __init__(
        self, parent: QWidget, folders: tuple[Folder, ...], moving: Folder | None, *, move_assets: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("移动素材" if move_assets else "移动文件夹" if moving else "添加到文件夹")
        self.resize(380, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.addWidget(QLabel("选择目标文件夹" if move_assets else "选择新的上级" if moving else "选择要添加到的文件夹"))
        self.tree = FolderTree()
        self.tree.populate(folders, moving.id if moving else None)
        if moving:
            root = QTreeWidgetItem(["顶层"])
            root.setIcon(0, icon("image"))
            self.tree.insertTopLevelItem(0, root)
            self.tree.setCurrentItem(self.tree.items[moving.parent_id] if moving.parent_id else root)
        layout.addWidget(self.tree)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.confirm = button("移动" if moving or move_assets else "添加", "folder", "primary")
        self.confirm.setEnabled(bool(self.tree.selectedItems()))
        self.confirm.setDefault(True)
        self.confirm.clicked.connect(self.accept)
        self.tree.itemSelectionChanged.connect(
            lambda: self.confirm.setEnabled(bool(self.tree.selectedItems()))
        )
        self.tree.itemDoubleClicked.connect(self.accept)
        actions.addWidget(self.confirm)
        layout.addLayout(actions)


class FolderPanel(QWidget):
    navigate = Signal()
    edit = Signal(object, str, bool)

    def __init__(self, selection: Callable[[], tuple[UUID, ...]]) -> None:
        super().__init__()
        self.selected_ids = selection
        self.selection_count = 0
        self.in_trash = False
        self.service: FolderService
        self.folders: tuple[Folder, ...] = ()
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(222)
        self._compact = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(5)
        scopes = QHBoxLayout()
        scopes.setSpacing(4)
        self.all_assets = button("全部素材", "image", "folderLink")
        self.all_assets.setCheckable(True)
        self.all_assets.clicked.connect(self.show_all)
        scopes.addWidget(self.all_assets, 1)
        self.trash = button("回收站", "trash", "folderLink")
        self.trash.setCheckable(True)
        self.trash.clicked.connect(self.show_trash)
        scopes.addWidget(self.trash, 1)
        layout.addLayout(scopes)
        self.boards = button("参考板", "board", "folderLink")
        self.boards.setToolTip("打开参考板，或将选中的素材带入画布")
        self.palettes = button("调色盘", "palette", "folderLink")
        self.palettes.setToolTip("整理调色盘、手动加色或导出 ACO")
        drawing = QHBoxLayout()
        drawing.setSpacing(4)
        drawing.addWidget(self.boards, 1)
        drawing.addWidget(self.palettes, 1)
        layout.addLayout(drawing)
        self.resources = button("资源导航", "compass", "folderLink")
        self.resources.setCheckable(True)
        self.resources.setToolTip("浏览绘画网站和个人收藏")
        layout.addWidget(self.resources)
        self.library_tools = QWidget()
        layout.addWidget(self.library_tools, 1)
        layout = QVBoxLayout(self.library_tools)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.smart = SmartMenu()
        self.smart_new = button("", "plus", "folderTool")
        self.smart_new.setFixedWidth(30)
        self.smart_new.setToolTip("用当前筛选新建智能文件夹")
        self.smart_new.setAccessibleName("新建智能文件夹")
        self.smart_new.clicked.connect(lambda: self.smart.edit.emit(None))
        saved = QHBoxLayout()
        saved.addWidget(self.smart, 1)
        saved.addWidget(self.smart_new)
        layout.addLayout(saved)
        layout.addSpacing(4)
        bar = QHBoxLayout()
        bar.setContentsMargins(14, 0, 0, 0)
        label = QLabel("虚拟文件夹")
        label.setObjectName("folderHeading")
        bar.addWidget(label)
        bar.addStretch()
        self.more = button("", "more", "folderTool")
        self.create = button("", "plus", "folderTool")
        for control, title in [(self.more, "管理当前文件夹"), (self.create, "新建顶层文件夹")]:
            control.setToolTip(title)
            control.setAccessibleName(title)
            control.setFixedWidth(30)
            bar.addWidget(control)
        layout.addLayout(bar)
        self.create.clicked.connect(lambda: self._name())
        self.menu = QMenu(self)
        self.menu.addAction("新建子文件夹…", lambda: self._name(child=True))
        self.menu.addAction("重命名…", lambda: self._name(rename=True))
        self.menu.addAction("移动到…", self._move)
        self.menu.addSeparator()
        self.menu.addAction("删除文件夹…", self._delete)
        self.more.setMenu(self.menu)
        self.hint = QLabel("点击 ＋ 新建文件夹")
        self.hint.setObjectName("muted")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.hint)
        self.tree = FolderTree()
        self.tree.setMinimumHeight(38)
        self.tree.itemSelectionChanged.connect(self._navigate)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context)
        layout.addWidget(self.tree, 1)
        rule = QLabel()
        rule.setFixedHeight(1)
        rule.setObjectName("rule")
        layout.addWidget(rule)
        self.edit_info = button("编辑素材信息", "edit", "folderLink")
        self.edit_info.setToolTip("编辑选中素材的信息 (Ctrl+E)")
        layout.addWidget(self.edit_info)
        self.add = button("添加到文件夹…", "folder", "folderLink")
        self.remove = button("从当前文件夹移出", "minus", "folderLink")
        self.add.clicked.connect(self._add)
        self.remove.clicked.connect(self._remove)
        layout.addWidget(self.add)
        layout.addWidget(self.remove)
        self.move_to_trash = button("移至回收站", "trash", "folderLink")
        self.restore = button("恢复素材", "restore", "primary")
        self.purge = button("永久删除…", "trash", "danger")
        self.purge.setIcon(icon("trash", "#ffaea5"))
        for action in (self.move_to_trash, self.restore, self.purge):
            layout.addWidget(action)
        self.hide()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        height = event.size().height()
        compact = 2 if height < 338 else 1 if height < 456 else 0
        if self._compact != compact:
            self._compact = compact
            # Leave room for a folder row when both search panels are expanded.
            margin = 2 if compact == 2 else 10
            self.layout().setContentsMargins(12, margin, 12, margin)
            self.layout().setSpacing((5, 2, 0)[compact])
            self.library_tools.layout().setSpacing(self.layout().spacing())
            self.setStyleSheet(("", "QPushButton { min-height: 24px; }",
                                "QPushButton { min-height: 20px; font-size: 12px; }")[compact])

    def set_library_enabled(self, enabled: bool) -> None:
        # An open metadata draft locks the library, but not the website directory.
        for widget in (self.all_assets, self.trash, self.boards, self.palettes, self.library_tools):
            widget.setEnabled(enabled)

    @property
    def folder_id(self) -> UUID | None:
        if self.smart.active:
            return self.smart.active.folder_id
        folder = self.tree.selected_folder()
        return folder.id if folder else None

    def populate(self, folders: tuple[Folder, ...], *, reset: bool = False) -> None:
        previous = None if reset else self.tree.selected_folder()
        if reset:
            self.in_trash = False
            self.smart.set_active(None)
        self.folders = folders
        with QSignalBlocker(self.tree):
            self.tree.populate(folders)
            if previous:
                item = self.tree.items.get(previous.id)
                if item is None and previous.parent_id:
                    item = self.tree.items.get(previous.parent_id)
                if item is not None:
                    self.tree.setCurrentItem(item)
                    self.tree.scrollToItem(item)
                    self.tree.reveal_current()
        self.hint.setVisible(not folders)
        self.update_actions()
        self.show()

    def update_actions(self) -> None:
        active = self.tree.selected_folder() is not None
        browsing = not self.resources.isChecked()
        self.all_assets.setChecked(browsing and not active and not self.in_trash and not self.smart.active)
        self.trash.setChecked(browsing and self.in_trash)
        self.boards.setVisible(not self.in_trash)
        self.palettes.setVisible(not self.in_trash)
        self.boards.setToolTip(
            f"将选中的 {self.selection_count} 张素材带入参考板" if self.selection_count else "打开参考板"
        )
        self.smart.setVisible(not self.in_trash)
        self.smart_new.setVisible(not self.in_trash)
        for action in (self.edit_info, self.add, self.move_to_trash):
            action.setVisible(not self.in_trash)
        for action in (self.restore, self.purge):
            action.setVisible(self.in_trash)
            action.setEnabled(self.selection_count > 0)
        self.move_to_trash.setEnabled(self.selection_count > 0)
        self.more.setEnabled(active)
        self.edit_info.setEnabled(self.selection_count > 0)
        self.edit_info.setText("批量编辑信息" if self.selection_count > 1 else "编辑素材信息")
        self.add.setEnabled(self.selection_count > 0 and bool(self.folders))
        self.remove.setToolTip(
            "仅解除当前文件夹的直接归类，子文件夹中的图片仍会显示 (Delete)"
            if self.tree.browsing_subfolders() else "仅解除当前归类，保留原图和其他归类 (Delete)"
        )
        self.move_to_trash.setToolTip("从所有文件夹移至回收站" if active else "移至回收站 (Delete)")
        self.remove.setVisible(active)
        self.remove.setEnabled(self.selection_count > 0)

    def show_all(self) -> None:
        self._show_scope(trashed=False)

    def select_target(self, folder_id: UUID) -> bool:
        """Select only the captured UUID after refreshing the folder tree."""
        item = self.tree.items.get(folder_id)
        self.in_trash = False
        self.smart.set_active(None)
        with QSignalBlocker(self.tree):
            self.tree.setCurrentItem(item)
            if item is not None:
                parent = item.parent()
                while parent is not None:
                    parent.setExpanded(True)
                    parent = parent.parent()
                self.tree.scrollToItem(item)
                self.tree.reveal_current()
        self.update_actions()
        return item is not None

    def show_trash(self) -> None:
        self._show_scope(trashed=True)

    def _show_scope(self, *, trashed: bool) -> None:
        self.clear_tree()
        self.in_trash = trashed
        self._navigate()

    def clear_tree(self) -> None:
        with QSignalBlocker(self.tree):
            self.tree.clearSelection()
            self.tree.setCurrentItem(None)

    def _navigate(self) -> None:
        if self.tree.selected_folder():
            self.in_trash = False
        self.navigate.emit()
        self.update_actions()

    def _context(self, position: QPoint) -> None:
        item = self.tree.itemAt(position)
        if item:
            self.tree.setCurrentItem(item)
            self.menu.popup(self.tree.viewport().mapToGlobal(position))

    def _name(self, *, rename: bool = False, child: bool = False) -> None:
        folder = self.tree.selected_folder()
        if (rename or child) and not folder:
            return
        title = "重命名文件夹" if rename else ("新建子文件夹" if child else "新建顶层文件夹")
        name, ok = QInputDialog.getText(
            self, title, "文件夹名称", text=folder.name if rename and folder else ""
        )
        if ok:
            if rename and folder:
                self.edit.emit(partial(self.service.rename, folder.id, name), "已重命名", False)
            else:
                parent = folder.id if child and folder else None
                self.edit.emit(partial(self.service.create, name, parent), "已新建文件夹", False)

    def _move(self) -> None:
        folder = self.tree.selected_folder()
        if not folder:
            return
        picker = FolderPicker(self, self.folders, folder)
        if picker.exec():
            target = picker.tree.selected_folder()
            parent = target.id if target else None
            if parent != folder.parent_id:
                self.edit.emit(partial(self.service.move, folder.id, parent), "已移动文件夹", False)
        picker.deleteLater()

    def _delete(self) -> None:
        folder = self.tree.selected_folder()
        if not folder:
            return
        if self.tree.items[folder.id].childCount():
            QMessageBox.information(self, "无法删除", "请先移走或删除子文件夹。")
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("删除文件夹")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"删除文件夹「{folder.name}」及其归类关系？")
        dialog.setInformativeText("所有原图和其他文件夹中的归类都会保留。")
        delete = dialog.addButton("删除文件夹", QMessageBox.ButtonRole.DestructiveRole)
        dialog.setDefaultButton(dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole))
        dialog.exec()
        if dialog.clickedButton() == delete:
            self.edit.emit(partial(self.service.delete, folder.id), "已删除文件夹，原图已保留", True)
        dialog.deleteLater()

    def _add(self) -> None:
        ids = self.selected_ids()
        picker = FolderPicker(self, self.folders, None)
        if picker.exec() and (folder := picker.tree.selected_folder()):
            self.edit.emit(partial(self.service.add_assets, folder.id, ids), "已添加", False)
        picker.deleteLater()

    def _remove(self) -> None:
        if self.folder_id:
            self.edit.emit(
                partial(self.service.remove_assets, self.folder_id, self.selected_ids()), "已移出", True
            )
