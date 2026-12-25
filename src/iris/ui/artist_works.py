"""Select and review works in one library without changing the main asset grid."""

from uuid import UUID

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from iris.domain.assets import AssetQuery
from iris.domain.library import Library
from iris.services.artists import linked_works
from iris.ui.asset_model import AssetModel
from iris.ui.controls import button
from iris.ui.grid import AssetGrid
from iris.ui.palette_controls import label


class ArtistWorks(QWidget):
    changed = Signal()

    def __init__(self, library: Library, selection: tuple[UUID, ...]) -> None:
        super().__init__()
        self.library = library
        self.selection = selection
        self.ids: tuple[UUID, ...] = ()
        self.model = AssetModel(self)
        self.grid = AssetGrid(self.model)
        self.grid.setDragEnabled(False)
        self.grid.set_width(146)
        self.grid.setAccessibleName("画师作品")
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索本库作品")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._load)
        self.search.hide()
        self.pick = button("从本库挑选", "plus")
        self.pick.setCheckable(True)
        self.pick.toggled.connect(self._switch)
        self.from_main = QPushButton(f"关联主窗口所选 ({len(selection)})")
        self.from_main.setVisible(bool(selection))
        self.from_main.clicked.connect(lambda: self._add(selection))
        self.apply = QPushButton()
        self.apply.clicked.connect(self._apply)
        self.grid.selectionModel().selectionChanged.connect(self._buttons)
        self.status = label("", "muted", elide=True)
        self.cover = QPushButton("设为封面")
        self.cover.setToolTip("将选中的已关联作品移至首位，保存画师后生效")
        self.cover.clicked.connect(self._set_cover)
        self.cover.setEnabled(False)
        self.unavailable = QPushButton("解除失效关联")
        self.unavailable.setToolTip("包括回收站中的作品。保存后，恢复这些作品也不会重新关联。")
        self.unavailable.clicked.connect(self._clear_missing)
        self.unavailable.hide()
        self.model.page_loaded.connect(self._loaded)
        self.model.failed.connect(self._message)
        layout = QVBoxLayout(self)
        tools = QHBoxLayout()
        tools.addWidget(self.pick)
        tools.addWidget(self.from_main)
        tools.addWidget(self.search, 1)
        tools.addStretch()
        tools.addWidget(self.apply)
        layout.addLayout(tools)
        self.empty = label("", "muted")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        layout.addWidget(self.grid, 1)
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.cover)
        footer.addWidget(self.unavailable)
        layout.addLayout(footer)

    def set_ids(self, ids: tuple[UUID, ...]) -> None:
        self.ids = ids
        if self.pick.isChecked():
            self.pick.setChecked(False)
        else:
            self._load()
        self.changed.emit()

    def _switch(self, picking: bool) -> None:
        self.pick.setText("返回已关联" if picking else "从本库挑选")
        self.from_main.setVisible(not picking and bool(self.selection))
        self.search.setVisible(picking)
        if picking:
            self.search.setFocus()
        self._load()

    def _message(self, message: str) -> None:
        self.grid.hide()
        self.empty.setText(message)
        self.empty.show()
        self.apply.setEnabled(False)
        self.cover.setEnabled(False)
        self.unavailable.hide()

    def _load(self) -> None:
        self.status.clear()
        self._message("正在读取作品…")
        self.from_main.setEnabled(not set(self.selection).issubset(self.ids))
        if self.pick.isChecked():
            self.model.load(self.library, query=AssetQuery(text=self.search.text()), defer=True)
        elif self.ids:
            library, ids = self.library, self.ids
            self.model.load(library, page_reader=lambda offset: linked_works(library, ids))
        else:
            self.model.load(None)
            self._loaded(0)
        self._buttons()

    def _loaded(self, total: int) -> None:
        picking = self.pick.isChecked()
        if total:
            self.empty.hide()
            self.grid.show()
        elif picking:
            self._message("没有匹配的作品")
        else:
            self._message("没有可显示的关联作品。可从本库挑选图片后保存。")
        missing = len(self.ids) - total if not picking else 0
        self.unavailable.setVisible(missing > 0)
        self.status.setText(
            f"另有 {missing} 张在回收站中或已删除，保留关联可等待恢复" if missing
            else f"本库 {total} 张    ·    Ctrl 多选，双击看大图" if total else ""
        )
        self._buttons()

    def _buttons(self) -> None:
        selection = self.grid.selectedIndexes()
        count = len(selection)
        is_cover = count == 1 and self.ids[:1] == (self.model.asset(selection[0].row()).id,)
        self.cover.setVisible(not self.pick.isChecked() and bool(self.ids))
        self.cover.setText("当前封面" if is_cover else "设为封面")
        self.cover.setEnabled(not self.pick.isChecked() and count == 1 and not is_cover)
        self.apply.setText(("关联所选" if self.pick.isChecked() else "解除关联") + f" ({count})")
        self.apply.setEnabled(bool(count))

    def _set_cover(self) -> None:
        selection = self.grid.selectedIndexes()
        if self.pick.isChecked() or len(selection) != 1:
            return
        uid = self.model.asset(selection[0].row()).id
        if uid in self.ids and self.ids[0] != uid:
            self.set_ids((uid, *(other for other in self.ids if other != uid)))

    def _apply(self) -> None:
        selected = tuple(self.model.asset(index.row()).id for index in self.grid.selectedIndexes())
        if self.pick.isChecked():
            self._add(selected)
        else:
            removed = set(selected)
            self.set_ids(tuple(uid for uid in self.ids if uid not in removed))

    def _add(self, ids: tuple[UUID, ...]) -> None:
        self.set_ids(tuple(dict.fromkeys(self.ids + ids)))

    def _clear_missing(self) -> None:
        self.set_ids(tuple(self.model.asset(i).id for i in range(self.model.rowCount())))
