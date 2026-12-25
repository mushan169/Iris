"""Collect the inspector's ranked colors without leaving the current image."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from html import escape
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QEvent, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from iris.domain.colors import MAX_COLORS, ColorSwatch
from iris.domain.library import Library
from iris.domain.saved_palettes import (
    UNGROUPED, CollectionResult, NewPalette, PaletteCatalog, PaletteChanged, UndoBatch,
)
from iris.services import SavedPaletteService
from iris.ui.controls import MenuButton, SingleClickButton, restore_text
from iris.ui.desktop_session import DesktopSession
from iris.ui.palette_popups import PaletteGroupBox
from iris.ui.style import icon
from iris.ui.theme import themed_style, ui_color


@dataclass(frozen=True, slots=True)
class _Reply:
    catalog: PaletteCatalog
    collection: CollectionResult | None = None
    warning: str = ""


def _load(library: Library, session: DesktopSession | None) -> _Reply:
    preferred = session.last_palette(library.id) if session else None
    return _Reply(SavedPaletteService(library).catalog(preferred))


def _refresh(library: Library, target: UUID | None) -> _Reply:
    catalog = SavedPaletteService(library).catalog(target)
    if target is None:
        # A deleted target must stay unassigned, even after editing a different palette.
        catalog = replace(catalog, current=None, swatches=())
    return _Reply(catalog)


def _apply(
    library: Library, session: DesktopSession | None, target: UUID | None,
    work: Callable[[], PaletteCatalog | CollectionResult],
) -> _Reply:
    try:
        result = work()
    except PaletteChanged as error:
        return _Reply(SavedPaletteService(library).catalog(target), warning=str(error))
    collection = result if isinstance(result, CollectionResult) else None
    catalog = result.catalog if isinstance(result, CollectionResult) else result
    warning = ""
    if session and catalog.current and not session.remember_palette(library.id, catalog.current.id):
        warning = "本机未能记住目标盘"
    return _Reply(catalog, collection, warning)


def _button(text: str, kind: str = "detailAction") -> QPushButton:
    button = QPushButton(text)
    button.setObjectName(kind)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


class _Pick(QAbstractButton):
    """One generous pen target containing both the checkbox and the color sample."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(76, 34)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.color = QColor()
        self._tick = icon("check", "#201b33")

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            checked = self.isChecked()
            focus = self.hasFocus() or self.underMouse() or checked
            painter.setPen(QPen(ui_color("#c8b8ff" if focus else "#858797"), 1.3))
            painter.setBrush(ui_color("#b9a7ff" if checked else "#17181d"))
            painter.drawRoundedRect(6, 9, 16, 16, 4, 4)
            if checked:
                self._tick.paint(painter, 6, 9, 16, 16)
            painter.setBrush(self.color)
            painter.setPen(QColor(255, 255, 255, 40))
            painter.drawRoundedRect(32, 6, 39, 22, 4, 4)


class _ColorRow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(5)
        self.pick = _Pick()
        self.copy = _button("", "detailHex")
        self.copy.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.copy.setFixedHeight(34)
        self.saved = QLabel()
        self.saved.setObjectName("savedColor")
        self.saved.setFixedWidth(30)
        layout.addWidget(self.pick)
        layout.addWidget(self.copy, 3)
        layout.addWidget(self.saved)
        self.pick.toggled.connect(self._highlight)

    def _highlight(self, selected: bool) -> None:
        name = "chosenColor" if selected else ""
        if self.objectName() == name:
            return
        self.setObjectName(name)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def display(self, color: ColorSwatch) -> None:
        self.pick.color = QColor(color.hex)
        self.pick.setAccessibleName(f"选择 {color.hex}")
        self.pick.setToolTip(f"选择或取消 {color.hex}")
        self.pick.update()
        percent = f"{color.weight:.0%}" if color.weight >= .01 else "<1%"
        self.copy.setText(f"{color.hex}   {percent:>4}")
        self.copy.setAccessibleName(f"复制 {color.hex}")
        self.copy.setToolTip(f"复制 {color.hex}    ·    占比 {color.weight:.2%}")


class _DestinationList(QWidget):
    chosen = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索组名或调色盘")
        self.search.setClearButtonEnabled(True)
        self.items = QListWidget()
        self.items.setObjectName("paletteList")
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items.setWordWrap(True)
        self.items.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        layout.addWidget(self.search)
        layout.addWidget(self.items)
        self.empty = QLabel("没有匹配的调色盘")
        self.empty.setObjectName("detailLabel")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(34)
        layout.addWidget(self.empty)
        self.search.textChanged.connect(self._filter)
        self.items.itemClicked.connect(self._choose)
        self.items.itemActivated.connect(self._choose)
        self.search.returnPressed.connect(lambda: self._choose(self.items.currentItem()))
        self.hide()

    def _choose(self, item: QListWidgetItem | None) -> None:
        if self.isVisible() and item and not item.isHidden():
            self.chosen.emit(item.data(Qt.ItemDataRole.UserRole))

    def populate(self, catalog: PaletteCatalog) -> None:
        self.items.clear()
        for target in catalog.targets:
            item = QListWidgetItem(target.label, self.items)
            item.setData(Qt.ItemDataRole.UserRole, target.id)
            item.setToolTip(f"<qt>{escape(target.label)}</qt>")
            if target == catalog.current:
                item.setIcon(icon("check", "#b9a7ff"))
        with QSignalBlocker(self.search):
            self.search.clear()
        self._filter("")
        if catalog.current:
            self.items.setCurrentRow(catalog.targets.index(catalog.current))
        self.show()
        self.search.setFocus()

    def _filter(self, text: str) -> None:
        first = None
        count = 0
        query = text.strip().casefold()
        for i in range(self.items.count()):
            item = self.items.item(i)
            item.setHidden(query not in item.text().casefold())
            if not item.isHidden():
                count += 1
                if first is None:
                    first = item
        self.items.setCurrentItem(first)
        self.items.setVisible(count > 0)
        self.items.setFixedHeight(min(3, count) * 48)
        self.empty.setVisible(count == 0)


class PaletteCollector(QWidget):
    requested = Signal(object)
    copy_hex = Signal(str)

    def __init__(self, session: DesktopSession | None) -> None:
        super().__init__()
        self.setObjectName("collector")
        self._session = session
        self._library: Library | None = None
        self._asset: UUID | None = None
        self._stem = ""
        self._values: tuple[str, ...] = ()
        self._undo: UndoBatch | None = None
        self._submission: UUID | None = None
        self._message = ""
        self._error = ""
        self.catalog = PaletteCatalog()
        self.pending = ""
        self._loaded = False
        self._saved: set[str] = set()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        bar = QWidget()
        bar.setObjectName("colorDots")
        header = QHBoxLayout(bar)
        header.setContentsMargins(5, 3, 4, 3)
        header.setSpacing(3)
        self.strip = QHBoxLayout()
        self.strip.setSpacing(0)
        header.addLayout(self.strip)
        divider = QLabel()
        divider.setObjectName("rule")
        divider.setFixedSize(1, 16)
        header.addWidget(divider)
        self.toggle = _button("", "dotAction")
        self.toggle.setFixedSize(32, 32)
        self.toggle.setCheckable(True)
        self.toggle.setIconSize(QSize(20, 20))
        self.toggle.toggled.connect(self._expand)
        header.addWidget(self.toggle)
        layout.addWidget(bar, 0, Qt.AlignmentFlag.AlignHCenter)
        self.options = QWidget()
        layout.addWidget(self.options)
        options = QVBoxLayout(self.options)
        options.setContentsMargins(0, 0, 0, 0)
        options.setSpacing(3)
        self.rows = [_ColorRow() for _ in range(MAX_COLORS)]
        samples = QVBoxLayout()
        samples.setSpacing(1)
        options.addLayout(samples)
        for row in self.rows:
            row.pick.clicked.connect(self._changed)
            row.copy.clicked.connect(lambda checked=False, r=row: self.copy_hex.emit(r.pick.color.name().upper()))
            samples.addWidget(row)
        self._build_destination(options)
        self._build_editor(options)
        self._build_actions(options)
        self._expand(False)
        self.hide()

    def _expand(self, expanded: bool) -> None:
        self.toggle.setAccessibleName("收起调色盘选项" if expanded else "加入调色盘")
        self.toggle.setIcon(icon("up" if expanded else "palette-add", "#c9baff"))
        self.toggle.setToolTip("收起调色盘选项 (Esc)" if expanded else "加入调色盘 · 可多选主色")
        self.options.setVisible(expanded)
        self.options.setEnabled(expanded)
        self._render()

    def _build_destination(self, layout: QVBoxLayout) -> None:
        self.destination = QWidget()
        dest = QHBoxLayout(self.destination)
        dest.setContentsMargins(0, 0, 0, 0)
        label = QLabel("存入")
        label.setObjectName("detailLabel")
        dest.addWidget(label)
        self.target = MenuButton("palette")
        self.target.setObjectName("paletteTarget")
        self.target.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.target.clicked.connect(self._toggle_list)
        dest.addWidget(self.target, 1)
        layout.addWidget(self.destination)
        self.destinations = _DestinationList()
        self.destinations.chosen.connect(self._choose)
        layout.addWidget(self.destinations)

    def _build_editor(self, layout: QVBoxLayout) -> None:
        self.editor = QWidget()
        fields = QVBoxLayout(self.editor)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(6)
        self.name = QLineEdit()
        self.name.setPlaceholderText("调色盘名称")
        self.name.returnPressed.connect(self._save)
        self.group = PaletteGroupBox()
        self.group.setEditable(True)
        self.group.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.group.lineEdit().setPlaceholderText("选择或输入新组名")
        self.group.setCompleter(None)
        self.group.editTextChanged.connect(self._suggest)
        self.group.lineEdit().returnPressed.connect(self._save)
        for title, field in (("名称", self.name), ("分组", self.group)):
            field.setAccessibleName(title)
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            field.setMinimumWidth(0)
            field_row = QHBoxLayout()
            caption = QLabel(title)
            caption.setObjectName("detailLabel")
            field_row.addWidget(caption)
            field_row.addWidget(field, 1)
            fields.addLayout(field_row)
        layout.addWidget(self.editor)
        self.editor.hide()

    def _build_actions(self, layout: QVBoxLayout) -> None:
        self.create = _button("另存新盘", "paletteNew")
        self.create.clicked.connect(self._edit)
        self.save = SingleClickButton()
        self.save.setObjectName("primary")
        self.save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save.clicked.connect(self._save)
        actions = QHBoxLayout()
        actions.addWidget(self.save, 1)
        actions.addWidget(self.create)
        layout.addLayout(actions)
        footer = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("detailLabel")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        self.clear = _button("清空选择")
        self.clear.clicked.connect(self._clear)
        footer.addWidget(self.clear)
        self.undo = _button("撤销上次")
        self.undo.clicked.connect(self._undo_last)
        footer.addWidget(self.undo)
        layout.addLayout(footer)

    def open_library(self, library: Library) -> None:
        self._library = library
        self._saved.clear()
        self._undo = None
        self._loaded = False
        self.catalog = PaletteCatalog()
        self.display(None, "", ())
        self._start("load", partial(_load, library, self._session))

    def display(self, asset: UUID | None, filename: str, colors: tuple[ColorSwatch, ...]) -> None:
        values = tuple(color.hex for color in colors)
        if asset != self._asset or values != self._values:
            self._asset, self._values = asset, values
            self._message = ""
            if self._loaded:
                self._error = ""
            self.editor.hide()
            self.destinations.hide()
            for row in self.rows:
                row.pick.setChecked(False)
            self.toggle.setChecked(False)
        self._stem = Path(filename).stem
        for i, row in enumerate(self.rows):
            row.setVisible(i < len(colors))
            if i < len(colors):
                row.display(colors[i])
        self.setVisible(bool(values))
        self._render()

    def _toggle_list(self) -> None:
        if not self.catalog.targets:
            self._edit()
            return
        if self.destinations.isHidden():
            self.destinations.populate(self.catalog)
        else:
            self.destinations.hide()
        self._render()

    def _choose(self, palette_id: UUID) -> None:
        if self._library and not self.pending:
            self.destinations.hide()
            service = SavedPaletteService(self._library)
            self._start("choose", partial(
                _apply, self._library, self._session, palette_id, partial(service.catalog, palette_id),
            ))

    def refresh_target(self, target: UUID | None) -> None:
        """Refresh after management, retaining this image's unsubmitted picks."""
        if self._library and not self.pending:
            self.destinations.hide()
            self._start("refresh", partial(_refresh, self._library, target))

    def _fill_groups(self, group: str) -> None:
        with QSignalBlocker(self.group):
            self.group.clear()
            self.group.addItems(self.catalog.groups)
            self.group.setCurrentText(group)

    def _edit(self) -> None:
        if self.editor.isHidden():
            current = self.catalog.current
            self._fill_groups(current.group if current else UNGROUPED)
            self._suggest(force=True)
            self.editor.show()
            self.name.selectAll()
            self.name.setFocus()
        else:
            self.editor.hide()
        self._changed()

    def _suggest(self, text: str = "", *, force: bool = False) -> None:
        if force or not self.name.isModified():
            restore_text(self.name, self.catalog.suggest(self._stem, self.group.currentText()))

    def event(self, event: QEvent) -> bool:
        # Close the innermost palette control before leaving the image preview.
        if (event.type() == QEvent.Type.ShortcutOverride and isinstance(event, QKeyEvent)
                and event.key() == Qt.Key.Key_Escape and self.toggle.isChecked()):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self.toggle.isChecked():
            if not self.pending and not self.editor.isHidden():
                self._edit()
            elif not self.pending and not self.destinations.isHidden():
                self._toggle_list()
            else:
                self.toggle.setChecked(False)
                self.toggle.setFocus()
            return
        super().keyPressEvent(event)

    def _selected(self) -> tuple[str, ...]:
        return tuple(value for value, row in zip(self._values, self.rows) if row.pick.isChecked())

    def _clear(self) -> None:
        for row in self.rows:
            row.pick.setChecked(False)
        self._changed()

    def _changed(self) -> None:
        self._message = ""
        if self._loaded:
            self._error = ""
        self._render()

    def _save(self) -> None:
        if not self.toggle.isChecked() or self.pending or not self._library or not self._asset or not self._values:
            return
        if not self._loaded:
            self._start("load", partial(_load, self._library, self._session))
            return
        current = self.catalog.current
        if not self.editor.isHidden():
            target = NewPalette(self.name.text(), self.group.currentText())
        elif current:
            target = current.id
        elif not self.catalog.targets:
            target = NewPalette(self.catalog.suggest(self._stem, UNGROUPED))
        else:
            return
        colors = self._selected() or self._values
        work = partial(SavedPaletteService(self._library).collect, self._asset, colors, target)
        self._start("save", partial(
            _apply, self._library, self._session, current.id if current else None, work,
        ))

    def _undo_last(self) -> None:
        if self._library and self._undo and not self.pending:
            work = partial(SavedPaletteService(self._library).undo, self._undo)
            self._start("undo", partial(_apply, self._library, None, self._undo.palette_id, work))

    def _start(self, action: str, work: Callable[[], _Reply]) -> None:
        self.pending = action
        self._submission = self._asset
        self._message = self._error = ""
        self._render()
        self.requested.emit(work)

    def finished(self, reply: object, error: str) -> None:
        action, self.pending = self.pending, ""
        if not isinstance(reply, _Reply):
            if action == "refresh":
                self._loaded = False
            self._error = error or "操作失败，请重试。"
            self._render()
            return
        self._loaded = True
        self.catalog = reply.catalog
        if action == "refresh" and not self.editor.isHidden():
            self._fill_groups(self.group.currentText())
        self._saved = {s.hex for s in self.catalog.swatches}
        current = self.catalog.current
        if self._undo and (not current or self._undo.palette_id != current.id
                           or self._undo.revision != current.revision):
            self._undo = None
        if result := reply.collection:
            if result.undo:
                self._undo = result.undo
            if self._submission == self._asset:
                self.editor.hide()
                self._clear()
                self._message = f"已加 {result.added} 色" if result.added else "已全部收藏"
                if result.added and result.skipped:
                    self._message += f"，跳过 {result.skipped} 个重复色"
        elif action == "undo" and not reply.warning:
            self._message = "已撤销上次收藏"
        if reply.warning:
            self._error = " · ".join(filter(None, (self._message, reply.warning)))
        self._render()

    def _render(self) -> None:
        chosen = self._selected()
        expanded = self.toggle.isChecked()
        busy = bool(self.pending)
        editing = not self.editor.isHidden()
        searching = not self.destinations.isHidden()
        current = self.catalog.current
        missing = bool(self.catalog.targets) and not current
        existing = self._saved if not editing else set()
        for value, row in zip(self._values, self.rows):
            row.saved.setText("已存" if value in existing else "")
            row.pick.setEnabled(not busy or self._asset != self._submission)
        self.clear.setVisible(expanded and bool(chosen))
        self.clear.setEnabled(not busy)
        self.destination.setVisible(not editing)
        self.editor.setEnabled(not busy)
        self.target.setEnabled(not busy and self._loaded)
        if current:
            label = current.label
        elif missing:
            label = "请重新选择调色盘"
        else:
            label = f"{UNGROUPED} / {self._stem}（新盘）" if self._loaded else "调色盘"
        display = self.target.fontMetrics().elidedText(label, Qt.TextElideMode.ElideMiddle, 156)
        self.target.setText(display.replace("&", "&&"))
        self.target.setAccessibleName(f"存入 {label}")
        self.target.setToolTip(f"<qt>{escape(label)}</qt>")
        self.create.setText("取消" if editing else "另存新盘" if current or missing else "修改名称")
        self.create.setEnabled(not busy and self._loaded)
        self.create.setVisible(not searching)
        count = len(chosen or self._values)
        if not self._loaded:
            title = "读取中…" if busy else "重新读取调色盘"
        elif editing or (not current and not missing):
            title = f"新建并收藏 {count} 色"
        else:
            title = f"收藏{'已选' if chosen else '全部'} {count} 色"
        self.save.setText(title)
        self.save.setVisible(not searching)
        self.save.setEnabled(not busy and bool(count) and (editing or not missing))
        self.undo.setVisible(bool(self._undo) and not editing and not searching)
        self.undo.setEnabled(not busy)
        if self._undo:
            self.undo.setToolTip(f"仅撤销上次新增的 {len(self._undo.swatch_ids)} 色")
        if self.pending:
            hint = "正在保存…" if self.pending in ("save", "undo") else "正在读取调色盘…"
        elif missing and not editing:
            hint = "原目标已失效，请重选或另存新盘"
        elif editing:
            hint = "输入新组名可同时建组"
        elif chosen:
            duplicates = len(existing.intersection(chosen))
            hint = f"已选 {count} 色" + (f"，其中 {duplicates} 色已存" if duplicates else "")
        elif current:
            hint = f"盘中已有 {len(existing)} 色，自动跳过重复色"
        else:
            hint = "按主色占比从高到低收藏"
        self.status.setVisible(not searching)
        self.status.setText(self._error or self._message or hint)
        color = "#ffb6a8" if self._error else "#99ddc1" if self._message else "#a6a8b5"
        themed_style(self.status, f"color: {color};")
