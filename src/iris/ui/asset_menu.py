"""Searchable, selection-aware actions for the grid."""

from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QInputDialog, QLineEdit, QMenu, QWidgetAction,
)

from iris.services import AssetService, ImportService
from iris.ui.folders import FolderPicker
from iris.ui.style import icon
from iris.ui.theme import themed_style

if TYPE_CHECKING:
    from iris.ui.main_window import MainWindow


class AssetMenu(QMenu):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.browser = window
        themed_style(self, """
            QMenu { background: #202127; padding: 6px; border: 1px solid #44454f; }
            QMenu::item { padding: 7px 20px 7px 8px; border-radius: 5px; }
            QMenu::item:selected { background: #3c384d; }
            QMenu::separator { margin: 4px 5px; height: 1px; background: #36373e; }
            QLineEdit { background: transparent; border: none; padding: 7px; }
        """)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索菜单…")
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        field = QWidgetAction(self)
        field.setDefaultWidget(self.search)
        self.addAction(field)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._first)
        self.commands: list[QAction] = []
        self.addSeparator()
        self.preview = self._command("查看原图与详情", "image", self._preview, "Space")
        self.launch = self._command("在默认应用打开", "next", partial(self._files, "open"), "Shift+Enter")
        self.locate = self._command("打开文件所在位置", "folder", partial(self._files, "folder"), "Ctrl+Enter")
        self.addSeparator()
        self.board = self._command("在参考板打开", "board", partial(window._open_boards, add_selection=True))
        self.move_action = self._command("移动到文件夹…", "next", self._move)
        self.add = self._command("添加到文件夹…", "plus", window.folders.add.click, "Ctrl+Shift+J")
        self.addSeparator()
        self.edit = self._command("编辑素材信息", "tag", window.edit_metadata, "Ctrl+E")
        self.artists = self._command("关联画师与匹配作品…", "link", window._open_artists)
        self.rename = self._command("重命名", "edit", self._rename, "F2")
        self.copy = self._command("复制文件", "compare", partial(self._files, "copy"), "Ctrl+C")
        self.path = self._command("复制文件路径", "folder", partial(self._files, "path"), "Ctrl+Alt+C")
        self.duplicate = self._command("创建副本", "plus", self._duplicate, "Ctrl+D")
        self.addSeparator()
        self.remove = self._command("从当前文件夹移出", "minus", window._remove_selection)
        self.trash = self._command("移至回收站", "trash", partial(window._trash_action, "move"))
        self.restore = self._command("恢复素材", "restore", partial(window._trash_action, "restore"))
        self.purge = self._command("永久删除…", "trash", partial(window._trash_action, "purge"))
        self.purge.setIcon(icon("trash", "#ffaea5"))
        self.row = -1
        self.available: list[QAction] = []
        grid = window.grid
        grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        grid.customContextMenuRequested.connect(self.show_at)
        window.model.modelAboutToBeReset.connect(self.close)

    def _command(self, name: str, symbol: str, callback: Callable[[], None], key: str = "") -> QAction:
        action = self.addAction(icon(symbol), name + ("\t" + key if key else ""))
        action.triggered.connect(lambda: callback())
        self.commands.append(action)
        if key and key not in {"Space", "Ctrl+E"}:
            shortcut = QShortcut(QKeySequence(key.replace("Enter", "Return")), self.browser.grid)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda: self._shortcut(callback))
        return action

    def _shortcut(self, callback: Callable[[], None]) -> None:
        window = self.browser
        if not window._busy and not window.model.trashed and window._selected_ids():
            callback()

    def show_at(self, point: QPoint) -> None:
        window = self.browser
        grid = window.grid
        index = grid.indexAt(point)
        if window._busy or not index.isValid():
            return
        self.row = index.row()
        if not grid.selectionModel().isSelected(index):
            grid.setCurrentIndex(index)
        single = len(grid.selectedIndexes()) == 1
        folder = bool(window.folders.tree.selected_folder())
        self.board.setText("添加到当前参考板" if window.boards else "在参考板打开")
        self.board.setEnabled(window.boards is None or not window.boards.busy)
        self.remove.setText("从当前文件夹移出\tDelete")
        self.trash.setText("移至回收站（所有文件夹）…" if folder else "移至回收站\tDelete")
        self.available = [self.preview, self.restore, self.purge] if window.model.trashed else [
            cmd for cmd in self.commands if cmd not in (self.restore, self.purge)
            and (folder or cmd != self.remove)
        ]
        for action in (self.rename, self.launch, self.locate, self.duplicate):
            action.setEnabled(single)
        for action in (self.add, self.move_action):
            action.setEnabled(bool(window.folders.folders))
        self.search.clear()
        self._filter("")
        self.popup(grid.viewport().mapToGlobal(point))
        self.search.setFocus()

    def _filter(self, text: str) -> None:
        word = text.strip().casefold()
        for action in self.commands:
            action.setVisible(action in self.available and word in action.text().casefold())

    def _first(self) -> None:
        for action in self.commands:
            if action.isEnabled() and action.isVisible():
                self.close()
                action.trigger()
                break

    def _preview(self) -> None:
        self.browser.preview.show_row(self.row)

    def _move(self) -> None:
        window = self.browser
        picker = FolderPicker(window, window.folders.folders, None, move_assets=True)
        ids = window._selected_ids()
        if picker.exec() and (folder := picker.tree.selected_folder()):
            window.move_assets(folder.id, ids)
        picker.deleteLater()

    def _rename(self) -> None:
        window = self.browser
        ids = window._selected_ids()
        if len(ids) != 1:
            return
        name = window.grid.selectedIndexes()[0].data()
        updated, ok = QInputDialog.getText(window, "重命名", "素材名称（仅修改库内显示名）", text=name)
        if ok and updated != name:
            window._set_busy(True)
            window.tasks.start("rename", partial(AssetService(window.model.library).rename, ids[0], updated))

    def _duplicate(self) -> None:
        window = self.browser
        ids = window._selected_ids()
        if len(ids) == 1:
            window._set_busy(True)
            service = ImportService(window.model.library)
            window.tasks.start("copy-asset", partial(service.duplicate_asset, ids[0], window.folders.folder_id))

    def _files(self, action: str) -> None:
        window = self.browser
        ids = window._selected_ids()
        if not ids or (action in ("open", "folder") and len(ids) > 1):
            return
        window._set_busy(True)
        window._notice("正在核对库内原图…")
        work = partial(AssetService(window.model.library).original_paths, ids)
        window.tasks.start(("shell", action), work)

    def deliver(self, action: str, paths: tuple[Path, ...]) -> None:
        if action in ("open", "folder"):
            path = paths[0] if action == "open" else paths[0].parent
            opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            self.browser._notice("已打开库内原图所在目录" if opened and action == "folder"
                                 else "已请求打开库内原图" if opened else "无法打开，请检查默认应用")
        elif action == "path":
            QApplication.clipboard().setText("\n".join(map(str, paths)))
            self.browser._notice(f"已复制 {len(paths)} 个库内文件路径")
        else:
            data = QMimeData()
            data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
            QApplication.clipboard().setMimeData(data)
            self.browser._notice(f"已复制 {len(paths)} 个文件")
