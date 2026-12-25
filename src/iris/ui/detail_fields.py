"""Compact inspector values and the editor shared by the six mutable fields."""

from html import escape
from pathlib import PurePath
from unicodedata import normalize

from PySide6.QtCore import QEvent, QObject, Qt, Signal, Slot
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from iris.domain.library import LibraryError
from iris.domain.metadata import MetadataPatch
from iris.services.details import AssetDetails
from iris.ui.metadata import Rating
from iris.ui.style import icon
from iris.ui.theme import ui_color


def editable_name(name: str) -> str:
    """Only hide an image extension, never the last part of a user-entered title."""
    suffix = PurePath(name).suffix
    return name.removesuffix(suffix) if suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp", ".webp"} else name


def note_preview(note: str) -> str:
    """Keep human text ahead of the extension's links without modifying the stored note."""
    links = []
    for line in note.splitlines():
        line = line.strip()
        if line.startswith(("画师主页  ", "图片地址  ")):
            links.append(line.split("  ", 1)[0])
        elif line:
            return line.removeprefix("图注  ") + ("…" if line != note else "")
    return " · ".join(links)


class DetailField(QLabel):
    edit_requested = Signal()

    def __init__(self, title: str, placeholder: str = "") -> None:
        super().__init__()
        self.title = title
        self.placeholder = placeholder
        self._preview = ""
        self._pencil = icon("edit", "#c9baff")
        self.setObjectName("detailName" if title == "名称" else "detailValue")
        self.setAccessibleName(title)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(36 if title == "名称" else 34)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def display(self, value: str, preview: str | None = None) -> None:
        self.setText(value)
        self._preview = value if preview is None else preview
        sample = value if len(value) <= 180 else value[:179] + "…"
        tip = "<br>" + escape(sample).replace("\n", "<br>") if sample else ""
        self.setToolTip(f"<qt>双击编辑{self.title}{tip}</qt>")
        self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.edit_requested.emit()
            event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_F2):
            self.edit_requested.emit()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            active = self.hasFocus() or self.underMouse()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(ui_color("#191a20"))
            painter.setPen(ui_color("#a793f5" if self.hasFocus() else "#565261" if active else "#34353e"))
            painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 7, 7)
            box = self.rect().adjusted(10, 0, -10, 0)
            if self.title != "名称":
                painter.setPen(ui_color("#a6a8b5"))
                painter.drawText(box, Qt.AlignmentFlag.AlignVCenter, self.title)
                box.setLeft(box.left() + self.fontMetrics().horizontalAdvance(self.title) + 12)
            if active:
                self._pencil.paint(painter, box.right() - 14, (self.height() - 14) // 2, 14, 14)
                box.adjust(0, 0, -20, 0)
            value = self._preview if self.text() else ""
            painter.setPen(ui_color("#ececf2" if value else "#999ba9"))
            text = self.fontMetrics().elidedText(value or self.placeholder, Qt.TextElideMode.ElideRight, box.width())
            painter.drawText(box, Qt.AlignmentFlag.AlignVCenter, text)


class DetailEditor(QWidget):
    """Only the field being edited is submitted. Unrelated metadata stays untouched."""

    requested = Signal()
    cancelled = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.hide()
        self.setObjectName("detailEditor")
        self.field = ""
        self.saving = False
        self._initial = ""
        self._suffix = ""
        self._tags: tuple[str, ...] = ()
        self._split_tags = False
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        bar = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("detailAccent")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.title, 1)
        self.cancel = QPushButton("取消")
        self.save = QPushButton("保存")
        for action in (self.cancel, self.save):
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            bar.addWidget(action)
        self.cancel.setObjectName("detailAction")
        self.save.setObjectName("inlineSave")
        self.cancel.clicked.connect(self.cancelled)
        self.save.clicked.connect(self.requested)
        column.addLayout(bar)
        self.line = QLineEdit()
        self.line.setMaxLength(2**31 - 1)
        self.multi = QPlainTextEdit()
        self.multi.setFixedHeight(104)
        self.multi.setTabChangesFocus(True)
        self.rating = Rating()
        self.rating.label.hide()
        for star in self.rating.stars:
            star.setFixedSize(30, 30)
        for item in (self.line, self.multi, self.rating):
            column.addWidget(item)
        for item in (*self.rating.stars, self.rating.clear):
            item.clicked.connect(self.requested)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setObjectName("editError")
        self.error.setWordWrap(True)
        column.addWidget(self.error)
        for widget in self.findChildren(QWidget):
            widget.installEventFilter(self)
        QApplication.instance().focusChanged.connect(self._focus_changed)

    def begin(self, field: str, details: AssetDetails, source: str) -> None:
        data = details.metadata
        self._tags = data.tags
        self._split_tags = not any("," in tag or "，" in tag for tag in data.tags)
        name = details.asset.image.name
        stem = editable_name(name)
        self._suffix = name[len(stem):]
        values = {
            "名称": stem, "作者": data.author or "", "来源": source,
            "备注": data.note or "", "评分": str(data.rating or 0),
            "标签": ("，" if self._split_tags else "\n").join(data.tags),
        }
        self.error.hide()
        self._initial = values[field]
        multiline = field == "备注" or (field == "标签" and not self._split_tags)
        self.multi.setVisible(multiline)
        self.line.setVisible(not multiline and field != "评分")
        self.rating.setVisible(field == "评分")
        self.title.setText(field + ("  ·  Ctrl+Enter" if multiline else ""))
        if field == "评分":
            self.rating.set_value(data.rating)
            focus = self.rating.stars[max(0, (data.rating or 1) - 1)]
        elif multiline:
            self.multi.setPlainText(self._initial)
            # Qt normalizes line endings. Merely visiting a note must never rewrite it.
            self._initial = self.multi.toPlainText()
            self.multi.setAccessibleName(field)
            self.multi.setPlaceholderText("每行一个标签" if field == "标签" else "添加备注")
            focus = self.multi
        else:
            self.line.setText(self._initial)
            self.line.setAccessibleName(field)
            self.line.setPlaceholderText("用逗号分隔标签" if field == "标签" else "输入" + field)
            self.line.selectAll()
            focus = self.line
        self.field = field
        self.show()
        focus.setFocus()

    def change(self) -> str | MetadataPatch | None:
        if self.field == "评分":
            return None if str(self.rating.value) == self._initial else MetadataPatch(rating=self.rating.value)
        value = self.line.text() if self.multi.isHidden() else self.multi.toPlainText()
        if value == self._initial:
            return None
        if self.field == "名称":
            base = value.strip()
            if self._suffix and base.lower().endswith(self._suffix.lower()) and base != self._initial:
                base = base[:-len(self._suffix)].strip()
            if not base or base in {".", ".."}:
                raise LibraryError("请输入图片名称。")
            name = base + self._suffix
            return None if name == self._initial + self._suffix else name
        if self.field == "标签":
            parts = value.replace("，", ",").split(",") if self._split_tags else value.splitlines()
            names = (normalize("NFC", part.strip()) for part in parts if part.strip())
            new = {}
            for name in names:
                new.setdefault(name.casefold(), name)
            old = {name.casefold(): name for name in self._tags}
            return MetadataPatch(
                add_tags=tuple(new[k] for k in new if k not in old),
                remove_tags=tuple(old[k] for k in old if k not in new),
            )
        if self.field == "作者":
            return MetadataPatch(author=value)
        if self.field == "来源":
            return MetadataPatch(source_url=value)
        return MetadataPatch(note=value)

    def fail(self, message: str) -> None:
        self.saving = False
        self.error.setText(message)
        self.error.show()
        if not self.line.isHidden():
            self.line.setFocus()

    @Slot(QWidget, QWidget)
    def _focus_changed(self, old: QWidget | None, new: QWidget | None) -> None:
        if (self.field and not self.saving and self.isVisible() and self.isEnabled()
                and old and self.isAncestorOf(old) and new and not self.isAncestorOf(new)
                and new.window() == self.window()):
            self.requested.emit()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if not self.field or not isinstance(event, QKeyEvent):
            return False
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        cancel = event.key() == Qt.Key.Key_Escape
        enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if enter and obj == self.cancel:
            cancel = True
        submit = enter and (obj != self.multi or ctrl)
        if cancel or submit or (ctrl and event.key() == Qt.Key.Key_S):
            if event.type() == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if event.type() == QEvent.Type.KeyPress:
                if not self.saving:
                    (self.cancelled if cancel else self.requested).emit()
                return True
        return False
