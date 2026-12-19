"""Selection-bound metadata editor. Widgets live on the GUI thread only."""

from functools import partial

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from iris.domain.metadata import MetadataPatch, MetadataSelection
from iris.ui.controls import button
from iris.ui.style import icon
from iris.ui.tag_choices import TagChoices


def _clear_button(title: str) -> QPushButton:
    clear = QPushButton("清空")
    clear.setObjectName("clearField")
    clear.setAccessibleName(f"清空{title}")
    clear.setCursor(Qt.CursorShape.PointingHandCursor)
    return clear


class TextField(QWidget):
    def __init__(self, title: str, placeholder: str, *, multiline: bool = False) -> None:
        super().__init__()
        self._placeholder = placeholder
        self._mixed = False
        self._cleared = False
        self._initial = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(QLabel(title))
        header.addStretch()
        self.clear = _clear_button(title)
        header.addWidget(self.clear)
        layout.addLayout(header)
        if multiline:
            self.input = QPlainTextEdit()
            self.input.setFixedHeight(86)
            self.input.setTabChangesFocus(True)
        else:
            self.input = QLineEdit()
            self.input.setMaxLength(2**31 - 1)
        self.input.setAccessibleName(title)
        layout.addWidget(self.input)
        self.clear.clicked.connect(self._clear)
        self.input.textChanged.connect(self._typing)

    def _value(self) -> str:
        if isinstance(self.input, QLineEdit):
            return self.input.text()
        return self.input.toPlainText()

    def populate(self, value: str | None) -> None:
        self._mixed = value is None
        self._cleared = False
        if isinstance(self.input, QLineEdit):
            self.input.setText(value or "")
            self.input.setCursorPosition(0)
        else:
            self.input.setPlainText(value or "")
        self._initial = self._value()
        self._hint()

    def _hint(self) -> None:
        if self._cleared:
            hint = "保存后将清空此项"
        elif self._mixed:
            hint = "内容不同，留空保留各自原值"
        else:
            hint = self._placeholder
        self.input.setPlaceholderText(hint)
        self.clear.setText("保留原值" if self._cleared else "清空")

    def _typing(self) -> None:
        if self._cleared:
            self._cleared = False
            self._hint()

    def _clear(self) -> None:
        self.input.clear()
        if self._mixed:
            self._cleared = not self._cleared
            self._hint()

    def change(self) -> str | None:
        if self._cleared:
            return ""
        value = self._value()
        return value if value != self._initial else None


class Rating(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.value: int | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.stars = []
        self.filled = icon("star", "#ffcc78")
        self.empty = icon("starOutline", "#858697")
        for i in range(1, 6):
            star = QPushButton()
            star.setObjectName("star")
            star.setToolTip(f"{i} 星")
            star.setAccessibleName(f"{i} 星")
            star.setCursor(Qt.CursorShape.PointingHandCursor)
            star.setIconSize(QSize(21, 21))
            star.clicked.connect(partial(self.set_value, i))
            self.stars.append(star)
            row.addWidget(star)
        self.label = QLabel()
        self.label.setObjectName("muted")
        row.addSpacing(6)
        row.addWidget(self.label)
        row.addStretch()
        self.clear = _clear_button("评分")
        self.clear.clicked.connect(lambda: self.set_value(0))
        row.addWidget(self.clear)

    def set_value(self, value: int | None) -> None:
        self.value = value
        for i, star in enumerate(self.stars):
            star.setIcon(self.filled if i < (value or 0) else self.empty)
        self.label.setText("不同" if value is None else (f"{value} 星" if value else "未评分"))


class MetadataPanel(QWidget):
    save_requested = Signal(object)
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("metadata")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(302)
        self.data: MetadataSelection | None = None
        self.adopting_source = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 16, 0, 14)
        layout.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("editTitle")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("muted")
        self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
        for label in (self.title, self.subtitle):
            label.setContentsMargins(18, 0, 18, 0)
            layout.addWidget(label)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("fields")
        form = QVBoxLayout(body)
        form.setContentsMargins(18, 10, 18, 6)
        form.setSpacing(6)
        form.addWidget(QLabel("评分"))
        self.rating = Rating()
        form.addWidget(self.rating)
        form.addSpacing(6)
        form.addWidget(QLabel("标签"))
        self.tags = TagChoices()
        form.addWidget(self.tags)
        self.author = TextField("作者", "作者或创作者")
        self.source = TextField("来源", "网址或出处")
        self.note = TextField("备注", "记录画面特点或练习思路", multiline=True)
        for field in (self.author, self.source, self.note):
            form.addSpacing(5)
            form.addWidget(field)
        form.addStretch()
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.setContentsMargins(18, 0, 18, 0)
        self.error.setObjectName("editError")
        layout.addWidget(self.error)
        row = QHBoxLayout()
        row.setContentsMargins(18, 0, 18, 0)
        self.cancel = QPushButton("取消")
        self.cancel.clicked.connect(self.cancelled)
        row.addWidget(self.cancel)
        self.save = button("保存修改", "check", "primary")
        self.save.setToolTip("保存修改 (Ctrl+S)")
        self.save.clicked.connect(self._submit)
        row.addWidget(self.save, 1)
        layout.addLayout(row)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._submit)
        QShortcut(QKeySequence("Esc"), self, activated=self.cancelled.emit)
        self.hide()

    def populate(self, data: MetadataSelection, name: str, source_draft: str | None = None) -> None:
        self.data = data
        count = len(data.asset_ids)
        self.title.setText("素材信息" if count == 1 else f"批量编辑  ·  {count} 张")
        self.subtitle.setText(
            self.subtitle.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, 254)
            if count == 1 else "仅修改编辑过的字段，其他信息保留"
        )
        self.rating.set_value(data.rating)
        self.tags.populate(data)
        self.author.populate(data.author)
        self.source.populate(data.source_url)
        self.adopting_source = bool(source_draft and not data.source_url and count == 1)
        if self.adopting_source:
            self.source.input.setText(source_draft)
        self.note.populate(data.note)
        self.error.hide()
        self.setEnabled(True)
        self.show()
        self.scroll.verticalScrollBar().setValue(0)
        if source_draft is not None:
            self.source.input.setFocus()
            self.source.input.setCursorPosition(0)
            self.scroll.ensureWidgetVisible(self.source)
        else:
            self.tags.entry.setFocus()

    def changes(self) -> MetadataPatch:
        assert self.data is not None
        add, remove = self.tags.changes()
        return MetadataPatch(
            rating=self.rating.value if self.rating.value != self.data.rating else None,
            author=self.author.change(), source_url=self.source.change(), note=self.note.change(),
            add_tags=add, remove_tags=remove,
        )

    def _submit(self) -> None:
        if self.data is not None and self.isEnabled():
            self.save_requested.emit(self.changes())

    def can_discard(self) -> bool:
        if self.data is None or self.changes() == MetadataPatch():
            return True
        dialog = QMessageBox(self)
        dialog.setWindowTitle("尚未保存")
        dialog.setText("放弃本次素材信息修改？")
        discard = dialog.addButton("放弃修改", QMessageBox.ButtonRole.DestructiveRole)
        dialog.setDefaultButton(dialog.addButton("继续编辑", QMessageBox.ButtonRole.RejectRole))
        dialog.exec()
        confirmed = dialog.clickedButton() == discard
        dialog.deleteLater()
        return confirmed
