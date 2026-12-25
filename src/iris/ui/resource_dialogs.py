"""Edit an isolated website draft or review a proposed import before committing it."""

import re
from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (
    QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from iris.domain.library import LibraryError
from iris.services.resource_links import Directory, ImportPreview, Link, url_key, validate_link
from iris.services.resources import Resource
from iris.ui.controls import button, restore_text
from iris.ui.theme import themed_style


_STYLE = """
QLineEdit, QPlainTextEdit, QComboBox {
    background: #202128; border: 1px solid #42444f; border-radius: 6px;
    selection-background-color: #52447a; placeholder-text-color: #999aad; padding: 7px;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: #b9a7ff; }
QLineEdit:read-only { color: #bbbdcb; background: #1b1c22; }
QComboBox QLineEdit { padding: 0; border: none; }
QScrollArea, QWidget#linkFields { background: #17181d; border: none; }
QTreeWidget { background: #1d1e25; border: 1px solid #393b45; border-radius: 7px; }
QTreeWidget::item { padding: 0 5px; }
QTreeWidget::item:selected { background: #3c3753; color: #f3efff; }
QHeaderView::section { background: #292a33; color: #bbbcca; border: none; padding: 8px 6px; }
"""


def _body(dialog: QDialog, title: str, hint: str) -> QVBoxLayout:
    dialog.setWindowTitle(title)
    themed_style(dialog, _STYLE)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 18, 22, 18)
    layout.setSpacing(10)
    heading = QLabel(title)
    heading.setObjectName("editTitle")
    layout.addWidget(heading)
    summary = QLabel(hint)
    summary.setObjectName("muted")
    summary.setWordWrap(True)
    layout.addWidget(summary)
    return layout


def _actions(layout: QVBoxLayout, dialog: QDialog, text: str) -> tuple[QPushButton, QPushButton]:
    row = QHBoxLayout()
    row.addStretch()
    cancel = QPushButton("取消")
    cancel.clicked.connect(dialog.reject)
    confirm = button(text, "check", "primary")
    confirm.clicked.connect(dialog.accept)
    for control in (cancel, confirm):
        control.setAutoDefault(False)
        row.addWidget(control)
    layout.addLayout(row)
    return cancel, confirm


class LinkEditor(QDialog):
    def __init__(
        self, parent: QWidget, directory: Directory, link: Link | None = None,
        *, submit: Callable[[Link], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._submit = submit
        self.value: Link | None = None
        self._directory = directory
        self._draft = link or Link(Resource("", "", "", ""), custom=True)
        site = self._draft.resource
        custom = self._draft.custom
        title = "添加网站" if link is None else "编辑网站" if custom else "编辑标签与备注"
        layout = _body(self, title, (
            "请填写名称、网址和分类。同一网站的不同页面可以分别保存。"
            if custom else "内置网站的名称和网址由目录提供。标签与备注仅保存在本机。"
        ))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(110)
        fields = QWidget()
        fields.setObjectName("linkFields")
        form = QGridLayout(fields)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        scroll.setWidget(fields)
        layout.addWidget(scroll, 1)

        def field(label: str, widget: QWidget, row: int, column: int = 0, span: int = 3) -> None:
            widget.setAccessibleName(label)
            caption = QLabel(label)
            caption.setBuddy(widget)
            form.addWidget(caption, row, column)
            form.addWidget(widget, row, column + 1, 1, span)

        def line(value: str, hint: str) -> QLineEdit:
            control = QLineEdit()
            restore_text(control, value)
            control.setCursorPosition(0)
            control.setPlaceholderText(hint)
            return control

        self.name = line(site.name, "网站或页面名称")
        self.url = line(site.url, "https://")
        self.name.setReadOnly(not custom)
        self.url.setReadOnly(not custom)
        field("名称", self.name, 0)
        field("网址", self.url, 1)
        if custom:
            self.category = QComboBox()
            self.category.setEditable(True)
            self.category.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self.category.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.category.addItems(list(dict.fromkeys(item.resource.category for item in directory.links)))
            self.category.setEditText(site.category)
            self.category.lineEdit().setPlaceholderText("选择已有分类或输入新分类")
            self.category.setCompleter(None)
            field("分类", self.category, 2)
            self.language = line(site.language if link else "", "例如 中文")
            self.cost = line(site.cost if link else "", "例如 免费")
            field("语言", self.language, 3, 0, 1)
            field("费用", self.cost, 3, 2, 1)
            self.purpose = line(site.purpose, "简要描述这个页面的用途")
            field("用途", self.purpose, 4)
        self.tags = line("，".join(self._draft.tags), "多个标签用逗号分隔")
        field("标签", self.tags, 5)
        self.note = QPlainTextEdit()
        self.note.setPlainText(self._draft.note)
        self.note.setTabChangesFocus(True)
        self.note.setPlaceholderText("记录常用的练习方法或使用心得")
        self.note.setMinimumHeight(62)
        field("备注", self.note, 6)
        self.error = QLabel()
        self.error.setObjectName("editError")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.error.hide()
        layout.addWidget(self.error)
        self.cancel, self.confirm = _actions(layout, self, "保存" if link else "添加网站")
        self.confirm.setDefault(True)
        (self.name if custom else self.tags).setFocus()
        room = self.screen().availableGeometry()
        self.resize(min(514, room.width() - 24), min(470 if custom else 338, room.height() - 60))

    def accept(self) -> None:
        site = self._draft.resource
        if self._draft.custom:
            site = Resource(
                self.name.text(), self.url.text(), self.category.currentText(), self.purpose.text(),
                self.language.text(), self.cost.text(),
            )
        tags = self._draft.tags
        if self.tags.text() != "，".join(tags):
            tags = tuple(t.strip() for t in re.split("[,，、]", self.tags.text()) if t.strip())
        try:
            link = validate_link(replace(self._draft, resource=site, tags=tags, note=self.note.toPlainText()))
            address = QUrl(link.resource.url, QUrl.ParsingMode.StrictMode)
            if not address.isValid() or not address.host():
                self.url.setFocus()
                self.url.selectAll()
                raise LibraryError("网址格式无效，请检查域名和路径。")
            key = url_key(link.resource.url)
            if any(item.resource.url != self._draft.resource.url and url_key(item.resource.url) == key
                   for item in self._directory.links):
                self.url.setFocus()
                self.url.selectAll()
                raise LibraryError("此网址已在资源导航中。请编辑已有条目，或改用其他页面的网址。")
        except LibraryError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.value = link
        if self._submit is None:
            super().accept()
        else:
            self.setEnabled(False)
            self._submit(link)

    def saved(self, error: str) -> None:
        if not error:
            super().accept()
            return
        self.setEnabled(True)
        self.error.setText(error)
        self.error.show()

    def reject(self) -> None:
        if self.isEnabled():
            super().reject()


class ImportDialog(QDialog):
    def __init__(self, parent: QWidget, preview: ImportPreview) -> None:
        super().__init__(parent)
        count = len(preview.additions)
        layout = _body(
            self, "导入网站预览",
            f"新增 {count} 个，跳过重复 {len(preview.duplicates)} 个。已有网站的标签与备注会保留。",
        )
        self.items = QTreeWidget()
        self.items.setAccessibleName("网站导入清单")
        self.items.setRootIsDecorated(False)
        self.items.setUniformRowHeights(True)
        self.items.setHeaderLabels(["处理", "网站", "网址"])
        header = self.items.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in (1, 2):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        for action, links in (("新增", preview.additions), ("跳过重复", preview.duplicates)):
            for item in links:
                site = item.resource
                self.items.addTopLevelItem(QTreeWidgetItem([action, site.name, site.url]))
        layout.addWidget(self.items, 1)
        self.address = QLineEdit()
        self.address.setReadOnly(True)
        self.address.setAccessibleName("选中网站的完整网址")
        layout.addWidget(self.address)
        self.items.currentItemChanged.connect(self._show_address)
        self.items.setCurrentItem(self.items.topLevelItem(0))
        self.cancel, self.confirm = _actions(layout, self, f"导入 {count} 个网站")
        if not count:
            self.confirm.setEnabled(False)
            self.confirm.hide()
            self.cancel.setText("关闭")
        room = self.screen().availableGeometry()
        self.resize(min(612, room.width() - 24), min(410, room.height() - 60))

    def _show_address(self, current: QTreeWidgetItem | None) -> None:
        self.address.setText(current.text(2) if current else "")
        self.address.setCursorPosition(0)
