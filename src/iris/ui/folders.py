"""Virtual folder navigation and dialogs. All edits run on the window's task queue."""

from collections.abc import Callable
from functools import partial
from html import escape
from uuid import UUID

from PySide6.QtCore import QPoint, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QResizeEvent
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMenu, QMessageBox,
    QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from iris.domain.folders import Folder
from iris.services import FolderService
from iris.ui.controls import button
from iris.ui.smart_folders import SmartMenu
from iris.ui.style import icon


class FolderTree(QTreeWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setHeaderHidden(True)
        self.setColumnCount(2)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.setHorizontalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.setColumnWidth(1, 36)
        self.setIndentation(15)
        self._depth = 0
        self.setUniformRowHeights(True)
        self.setAccessibleName("虚拟文件夹")
        self.items: dict[UUID, QTreeWidgetItem] = {}
        self.currentItemChanged.connect(self.reveal_current)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_names()
        if self.currentItem():
            self.scrollToItem(self.currentItem())
            self.reveal_current()

    def _fit_names(self) -> None:
        # Keep a readable name even if indentation takes up the whole viewport.
        required = self.indentation() * self._depth + 108
        self.setColumnWidth(0, max(self.viewport().width() - self.columnWidth(1), required))

    def reveal_current(self) -> None:
        item = self.currentItem()
        if item:
            depth = item.data(1, Qt.ItemDataRole.UserRole) or 1
            self.horizontalScrollBar().setValue((depth - 1) * self.indentation())

    def populate(self, folders: tuple[Folder, ...], exclude: UUID | None = None) -> None:
        collapsed = {
            key for key, item in self.items.items() if item.childCount() and not item.isExpanded()
        }
        self.clear()
        self.items.clear()
        self._depth = 0
        symbol = icon("folder", "#bcb1ec")
        for folder in folders:
            # Parents come first. Omitting a parent also excludes every descendant.
            if folder.id == exclude or (folder.parent_id and folder.parent_id not in self.items):
                continue
            parent = self.items[folder.parent_id] if folder.parent_id else self
            item = QTreeWidgetItem(parent, [folder.name, str(folder.asset_count)])
            depth = 1 + parent.data(1, Qt.ItemDataRole.UserRole) if folder.parent_id else 1
            self._depth = max(self._depth, depth)
            item.setData(1, Qt.ItemDataRole.UserRole, depth)
            item.setData(0, Qt.ItemDataRole.UserRole, folder)
            item.setIcon(0, symbol)
            item.setToolTip(0, f"<qt>{escape(folder.name)}</qt>")
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setForeground(1, QColor("#a6a8b5"))
            item.setExpanded(folder.id not in collapsed)
            self.items[folder.id] = item
        self._fit_names()

    def selected_folder(self) -> Folder | None:
        selected = self.selectedItems()
        return selected[0].data(0, Qt.ItemDataRole.UserRole) if selected else None


class FolderPicker(QDialog):
    def __init__(self, parent: QWidget, folders: tuple[Folder, ...], moving: Folder | None) -> None:
        super().__init__(parent)
        self.setWindowTitle("移动文件夹" if moving else "添加到文件夹")
        self.resize(380, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.addWidget(QLabel("选择新的上级" if moving else "选择要添加到的文件夹"))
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
        self.confirm = button("移动" if moving else "添加", "folder", "primary")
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
        self.all_assets = button("全部素材", "image", "scope")
        self.all_assets.setCheckable(True)
        self.all_assets.clicked.connect(self.show_all)
        scopes.addWidget(self.all_assets, 1)
        self.trash = button("回收站", "trash", "scope")
        self.trash.setCheckable(True)
        self.trash.clicked.connect(self.show_trash)
        scopes.addWidget(self.trash, 1)
        layout.addLayout(scopes)
        self.boards = button("  参考板", "board", "allAssets")
        self.boards.setToolTip("打开参考板，或将选中的素材带入画布")
        layout.addWidget(self.boards)
        self.smart = SmartMenu()
        self.smart_new = button("", "plus", "flat")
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
        bar.setContentsMargins(10, 0, 0, 0)
        label = QLabel("虚拟文件夹")
        label.setObjectName("muted")
        bar.addWidget(label)
        bar.addStretch()
        self.more = button("", "more", "flat")
        self.create = button("", "plus", "flat")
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
        self.edit_info = button("编辑素材信息", "edit")
        self.edit_info.setToolTip("编辑选中素材的信息 (Ctrl+E)")
        layout.addWidget(self.edit_info)
        self.add = button("添加到文件夹…", "folder")
        self.remove = button("从当前文件夹移出", "minus", "flat")
        self.add.clicked.connect(self._add)
        self.remove.clicked.connect(self._remove)
        layout.addWidget(self.add)
        layout.addWidget(self.remove)
        self.move_to_trash = button("移至回收站", "trash", "flat")
        self.move_to_trash.setToolTip("将选中的素材从所有视图移至回收站 (Delete)")
        self.restore = button("恢复素材", "restore", "primary")
        self.purge = button("永久删除…", "trash", "danger")
        self.purge.setIcon(icon("trash", "#ffaea5"))
        for action in (self.move_to_trash, self.restore, self.purge):
            layout.addWidget(action)
        self.hide()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        height = event.size().height()
        compact = 2 if height < 308 else 1 if height < 415 else 0
        if self._compact != compact:
            self._compact = compact
            # Leave room for a folder row when both search panels are expanded.
            margin = 2 if compact == 2 else 10
            self.layout().setContentsMargins(12, margin, 12, margin)
            self.layout().setSpacing((5, 2, 0)[compact])
            self.setStyleSheet(("", "QPushButton { min-height: 24px; }",
                                "QPushButton { min-height: 20px; font-size: 12px; }")[compact])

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
        self.all_assets.setChecked(not active and not self.in_trash and not self.smart.active)
        self.trash.setChecked(self.in_trash)
        self.boards.setVisible(not self.in_trash)
        self.boards.setText(f"  参考板   ·   {self.selection_count} 张" if self.selection_count else "  参考板")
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
