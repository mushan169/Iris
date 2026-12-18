"""Open saved queries from the sidebar and edit them without changing the live search."""

from dataclasses import replace
from functools import partial
from html import escape
from uuid import UUID

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
    QSizePolicy, QStyleOptionButton, QVBoxLayout, QWidget,
)

from iris.domain.assets import AssetQuery
from iris.domain.colors import ColorFilter
from iris.domain.folders import Folder
from iris.services.smart_folders import SmartFolder, SmartFolderService
from iris.ui.controls import MenuButton, button, restore_text
from iris.ui.search import Choice, SearchBar
from iris.ui.style import icon


class SmartMenu(MenuButton):
    opened = Signal(object)
    edit = Signal(object)

    def __init__(self) -> None:
        super().__init__("smart")
        self.setObjectName("allAssets")
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setAccessibleName("智能文件夹")
        self.setMenu(QMenu(self))
        self.manage = QMenu("编辑或删除…", self.menu())
        self.manage.setIcon(icon("edit"))
        self.active: SmartFolder | None = None
        self.entries: tuple[SmartFolder, ...] = ()
        self.set_active(None)

    def initStyleOption(self, option: QStyleOptionButton) -> None:
        super().initStyleOption(option)
        # MenuButton draws its own arrow. Align the icon with the other sidebar rows.
        option.features &= ~QStyleOptionButton.ButtonFeature.HasMenu

    def populate(self, entries: tuple[SmartFolder, ...]) -> None:
        self.entries = entries
        menu = self.menu()
        self.manage.clear()
        menu.clear()
        menu.addAction(icon("plus"), "新建智能文件夹…", lambda: self.edit.emit(None))
        if entries:
            menu.addMenu(self.manage)
            menu.addSeparator()
            for entry in entries:
                name = self.fontMetrics().elidedText(entry.name, Qt.TextElideMode.ElideRight, 300)
                name = name.replace("&", "&&")
                if not entry.available:
                    name += "   ·   范围失效"
                action = menu.addAction(icon("smart"), name)
                action.setData(str(entry.id))
                action.triggered.connect(lambda checked=False, item=entry: self.opened.emit(item))
                self.manage.addAction(name, lambda checked=False, item=entry: self.edit.emit(item))

    def set_active(self, entry: SmartFolder | None, *, modified: bool = False) -> None:
        self.active = entry
        self.setChecked(entry is not None)
        if entry is None:
            self.setText("  智能文件夹")
            self.setToolTip("按保存的条件重新筛选素材")
        else:
            label = self.fontMetrics().elidedText(entry.name, Qt.TextElideMode.ElideRight, 82)
            self.setText("  " + label.replace("&", "&&") + (" *" if modified else ""))
            hint = "临时修改了筛选，重新打开可还原" if modified else "按当前素材动态匹配"
            self.setToolTip(f"<qt>智能文件夹 · {escape(entry.name)}<br>{hint}</qt>")


def _choice(source: Choice, width: int, value: object) -> Choice:
    options = [(source.itemText(i), source.itemData(i)) for i in range(source.count())]
    result = Choice(source.accessibleName(), width, options)
    if value is not None:
        index = result.findData(value)
        if index < 0:  # A tag may have been added in another window.
            result.addItem(str(value), value)
            index = result.count() - 1
        result.setCurrentIndex(index)
    return result


class SmartDialog(QDialog):
    requested = Signal(object)

    def __init__(
        self, parent: QWidget, service: SmartFolderService, folders: tuple[Folder, ...],
        search: SearchBar, folder_id: UUID | None, entry: SmartFolder | None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.entry = entry
        self.saved: SmartFolder | None = None
        self.setWindowTitle("编辑智能文件夹" if entry else "新建智能文件夹")
        query = entry.query if entry else search.query()
        scope = entry.folder_id if entry else folder_id
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        heading = QLabel(self.windowTitle())
        heading.setObjectName("editTitle")
        layout.addWidget(heading)
        hint = QLabel("打开时匹配所有条件。只保存筛选规则，AI 搜图和排序不计入条件。")
        hint.setObjectName("muted")
        layout.addWidget(hint)

        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.name = QLineEdit()
        restore_text(self.name, entry.name if entry else "")
        self.name.setPlaceholderText("例如   四星剪影")
        self.name.setAccessibleName("智能文件夹名称")
        form.addWidget(QLabel("名称"), 0, 0)
        form.addWidget(self.name, 0, 1, 1, 3)
        paths: dict[UUID, str] = {}
        for folder in folders:
            prefix = paths[folder.parent_id] + " / " if folder.parent_id else ""
            paths[folder.id] = prefix + folder.name
        self.scope = Choice("查找范围", 392, [
            ("全部素材", None), *((path, str(key)) for key, path in paths.items()),
        ])
        if scope is not None:
            self.scope.setCurrentIndex(self.scope.findData(str(scope)))
        form.addWidget(QLabel("范围"), 1, 0)
        form.addWidget(self.scope, 1, 1, 1, 3)
        self.field = _choice(search.field, 156, query.field)
        self.text = QLineEdit()
        restore_text(self.text, query.text)
        self.text.setPlaceholderText("关键词（可选）")
        self.text.setAccessibleName("关键词")
        form.addWidget(QLabel("搜索"), 2, 0)
        form.addWidget(self.field, 2, 1)
        form.addWidget(self.text, 2, 2, 1, 2)
        self.tag = _choice(search.tag, 156, query.tag)
        self.rating = _choice(search.rating, 156, query.rating)
        self.orientation = _choice(search.orientation, 156, query.orientation)
        self.format = _choice(search.format, 156, query.format)
        self.color = QLineEdit(query.color.hex if query.color else "")
        self.color.setFixedWidth(156)
        self.color.setAccessibleName("主色色值")
        self.color.setPlaceholderText("#RRGGBB（可选）")
        self.color.setClearButtonEnabled(True)
        self.tolerance = QLineEdit(str(query.color.tolerance) if query.color else "15")
        self.tolerance.setFixedWidth(156)
        self.tolerance.setAccessibleName("颜色容差")
        self.tolerance.setToolTip("Lab 色差上限，范围为 0 到 100")
        self.tolerance.setEnabled(bool(query.color))
        self.color.textChanged.connect(lambda value: self.tolerance.setEnabled(bool(value.strip())))
        for row, (left, first, right, second) in enumerate((
            ("标签", self.tag, "评分", self.rating),
            ("方向", self.orientation, "格式", self.format),
            ("主色", self.color, "容差", self.tolerance),
        ), 3):
            form.addWidget(QLabel(left), row, 0)
            form.addWidget(first, row, 1)
            form.addWidget(QLabel(right), row, 2, Qt.AlignmentFlag.AlignRight)
            form.addWidget(second, row, 3)
        layout.addLayout(form)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setObjectName("editError")
        self.error.setWordWrap(True)
        self.error.setVisible(False)
        layout.addWidget(self.error)
        if self.scope.currentIndex() < 0:
            self.show_error("原文件夹已删除，请重新选择范围。")
        actions = QHBoxLayout()
        self.remove = button("删除…", "trash", "danger")
        self.remove.setVisible(entry is not None)
        self.remove.setAutoDefault(False)
        self.remove.clicked.connect(self._delete)
        actions.addWidget(self.remove)
        actions.addStretch()
        self.cancel = QPushButton("取消")
        self.cancel.clicked.connect(self.reject)
        self.save = button("保存并打开", "check", "primary")
        self.save.setDefault(True)
        self.save.clicked.connect(self._save)
        actions.addWidget(self.cancel)
        actions.addWidget(self.save)
        layout.addLayout(actions)
        self.name.setFocus()
        self.name.selectAll()

    def show_error(self, message: str) -> None:
        self.setEnabled(True)
        self.error.setText(message)
        self.error.show()

    def _save(self) -> None:
        if self.scope.currentIndex() < 0:
            self.show_error("请选择有效的查找范围。")
            return
        scope = self.scope.currentData()
        folder_id = UUID(scope) if scope else None
        color = None
        if value := self.color.text().strip():
            try:
                color = ColorFilter(value, float(self.tolerance.text()))
            except ValueError:
                self.show_error("请使用 #RRGGBB 色值，容差范围为 0 到 100。")
                return
        query = AssetQuery(
            text=self.text.text().replace("\x00", "").strip(), field=self.field.currentData(),
            tag=self.tag.currentData(), rating=self.rating.currentData(),
            orientation=self.orientation.currentData(), format=self.format.currentData(), color=color,
        )
        name = self.name.text().strip()
        if not name or not (query.active or folder_id):
            self.show_error("请填写名称，并选择一个文件夹或至少一项筛选条件。")
            return
        if self.entry:
            record = replace(self.entry, name=name, query=query, folder_id=folder_id, available=True)
            work = partial(self.service.update, record)
        else:
            work = partial(self.service.create, name, query, folder_id=folder_id)
        self.setEnabled(False)
        self.requested.emit(work)

    def _delete(self) -> None:
        if self.entry is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("删除智能文件夹")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"删除智能文件夹「{self.entry.name}」？")
        box.setInformativeText("只会删除这条规则，所有素材和归类都会保留。")
        remove = box.addButton("删除规则", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() == remove:
            self.setEnabled(False)
            self.requested.emit(partial(
                self.service.delete, self.entry.id, revision=self.entry.revision, confirmed=True,
            ))
        box.deleteLater()

    def reject(self) -> None:
        if self.isEnabled():
            super().reject()
