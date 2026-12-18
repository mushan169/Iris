"""Explicit editing and saving of independent reference board layouts."""

from collections.abc import Callable
from dataclasses import replace
from functools import partial
from html import escape
from uuid import UUID, uuid4

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from iris.domain.library import Library
from iris.services.boards import MAX_BOARD_ITEMS, Board, BoardService, BoardSummary
from iris.ui.board_canvas import BoardCanvas
from iris.ui.controls import button, restore_text
from iris.ui.tasks import Tasks

_STYLE = """
QListWidget#boards { background: transparent; outline: none; border: none; }
QListWidget#boards::item { padding: 9px 7px; border-radius: 6px; color: #d1d2dc; }
QListWidget#boards::item:hover { background: #303139; }
QListWidget#boards::item:selected { background: #413959; color: #ebe6ff; }
QWidget#boardTools { background: #1e1f25; border-top: 1px solid #303138; }
QWidget#boardTools QPushButton { padding: 0 9px; min-height: 29px; }
QWidget#boardTools QLabel { font-size: 12px; color: #babcc9; }
QWidget#header QPushButton { padding: 0 12px; }
QLabel#boardState { font-size: 12px; color: #c9baff; }
"""


def _panel(name: str) -> QWidget:
    widget = QWidget()
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    widget.setObjectName(name)
    return widget


class BoardDialog(QDialog):
    def __init__(self, parent: QWidget, library: Library, selected: tuple[UUID, ...]) -> None:
        super().__init__(parent)
        self.setWindowTitle("绘画参考板")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.setStyleSheet(_STYLE)
        self.setMinimumSize(820, 460)
        self.resize(1080, 710)
        self.service = BoardService(library)
        self.selected = selected
        self.board: Board | None = None
        self._summaries: tuple[BoardSummary, ...] = ()
        self.busy = False
        self._dirty = False
        self._closing = False
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.canvas = BoardCanvas(library)
        self.canvas.edited.connect(self._edited)
        self.canvas.updated.connect(self._counts)
        self.canvas.scene().selectionChanged.connect(self._selection)

        layout = QHBoxLayout(self)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._sidebar())
        main = QVBoxLayout()
        main.setSpacing(0)
        main.addWidget(self._header())
        self.error = QLabel()
        self.error.setStyleSheet("background: #39272d; color: #ffc5b9; padding: 8px 14px;")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        main.addWidget(self.error)
        main.addWidget(self.canvas, 1)
        main.addWidget(self._tools())
        layout.addLayout(main, 1)

        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save.click)
        shortcut = QShortcut(QKeySequence("Delete"), self.canvas, activated=self.remove.click)
        shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._start("list", self.service.list_boards)

    def _sidebar(self) -> QWidget:
        panel = _panel("sidebar")
        panel.setFixedWidth(176)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 18, 12, 12)
        layout.setSpacing(10)
        row = QHBoxLayout()
        title = QLabel("绘画参考板")
        title.setObjectName("editTitle")
        row.addWidget(title)
        row.addStretch()
        self.reload = button("", "reload", "flat")
        self.reload.setToolTip("重新读取参考板和图片")
        self.reload.setAccessibleName("刷新参考板")
        self.reload.clicked.connect(self._reload)
        row.addWidget(self.reload)
        layout.addLayout(row)
        self.new = button("新建参考板", "plus")
        self.new.setToolTip("新建一块画布，带入素材库中选中的图片")
        self.new.clicked.connect(self._new)
        layout.addWidget(self.new)
        self.boards = QListWidget()
        self.boards.setObjectName("boards")
        self.boards.setAccessibleName("参考板列表")
        self.boards.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.boards.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.boards.setUniformItemSizes(True)
        self.boards.currentItemChanged.connect(self._switch)
        layout.addWidget(self.boards, 1)
        self.delete = button("删除参考板…", "trash", "flat")
        self.delete.clicked.connect(self._delete)
        layout.addWidget(self.delete)
        return panel

    def _header(self) -> QWidget:
        panel = _panel("header")
        row = QHBoxLayout(panel)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(10)
        self.name = QLineEdit()
        self.name.setObjectName("keywords")
        self.name.setPlaceholderText("参考板名称")
        self.name.setAccessibleName("参考板名称")
        self.name.textChanged.connect(self._edited)
        self.state = QLabel()
        self.state.setObjectName("boardState")
        self.add = button(f"添加所选 {len(self.selected)} 张", "image")
        self.add.setVisible(bool(self.selected))
        self.add.setToolTip("在画布下方追加素材库选中的图片，可重复摆放")
        self.add.clicked.connect(self._add)
        self.save = button("保存布局", "check", "primary")
        self.save.setToolTip("保存参考板名称与布局  Ctrl+S")
        self.save.clicked.connect(self._save)
        row.addWidget(self.name, 1)
        for control in (self.state, self.add, self.save):
            row.addWidget(control)
        return panel

    def _tools(self) -> QWidget:
        panel = _panel("boardTools")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)
        edit = QHBoxLayout()
        edit.setSpacing(6)
        self.smaller = button("", "minus")
        self.smaller.setToolTip("缩小所选图片")
        self.smaller.setAccessibleName("缩小所选图片")
        self.smaller.clicked.connect(lambda: self.canvas.resize_pieces(1 / 1.15))
        self.scale = QLabel("图片")
        self.scale.setFixedWidth(48)
        self.scale.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.larger = button("", "plus")
        self.larger.setToolTip("放大所选图片")
        self.larger.setAccessibleName("放大所选图片")
        self.larger.clicked.connect(lambda: self.canvas.resize_pieces(1.15))
        self.left = QPushButton("左转 15°")
        self.left.clicked.connect(lambda: self.canvas.rotate_pieces(-15))
        self.right = QPushButton("右转 15°")
        self.right.clicked.connect(lambda: self.canvas.rotate_pieces(15))
        self.front = QPushButton("置顶")
        self.front.clicked.connect(lambda: self.canvas.reorder(True))
        self.back = QPushButton("置底")
        self.back.clicked.connect(lambda: self.canvas.reorder(False))
        self.remove = QPushButton("移出")
        self.remove.setToolTip("仅从参考板移出  Delete")
        self.remove.clicked.connect(self.canvas.remove_selected)
        for widget in (self.smaller, self.scale, self.larger, self.left, self.right,
                       self.front, self.back, self.remove):
            edit.addWidget(widget)
        edit.addStretch()
        self.zoom = QLabel()
        self.canvas.scaled.connect(lambda zoom: self.zoom.setText(f"画布 {zoom:.0%}"))
        self.fit = QPushButton("适应")
        self.fit.setToolTip("显示整块参考板")
        self.fit.clicked.connect(self.canvas.fit)
        edit.addWidget(self.zoom)
        edit.addWidget(self.fit)
        layout.addLayout(edit)
        status = QHBoxLayout()
        self.count = QLabel()
        status.addWidget(self.count)
        status.addStretch()
        status.addWidget(QLabel("滚轮缩放画布    ·    拖动空白平移    ·    Ctrl + 滚轮缩放所选"))
        layout.addLayout(status)
        return panel

    def _selection(self) -> None:
        selection = self.canvas.scene().selectedItems()
        for control in (self.smaller, self.larger, self.left, self.right, self.front, self.back, self.remove):
            control.setEnabled(bool(selection) and not self.busy)
        self.scale.setText(f"{selection[0].scale():.0%}" if len(selection) == 1 else "图片")

    def _counts(self) -> None:
        pieces = self.canvas.pieces.values()
        loading = sum(piece.loading for piece in pieces)
        missing = sum(not piece.loading and piece.image.isNull() for piece in pieces)
        text = f"共 {len(pieces)} 张"
        if loading:
            text += f"    载入中 {loading}"
        if missing:
            text += f"    占位 {missing}"
        self.count.setText(text)

    def _controls(self) -> None:
        active = self.board is not None and not self.busy
        saved = bool(self.board and self.board.revision)
        for control in (self.name, self.canvas, self.add, self.fit):
            control.setEnabled(active)
        for control in (self.new, self.boards, self.reload):
            control.setEnabled(not self.busy)
        self.delete.setEnabled(active and saved)
        self.save.setEnabled(active and (not saved or self._dirty) and bool(self.name.text().strip()))
        self._selection()
        if not self.busy:
            self.state.setText(("未保存" if self._dirty or not saved else "已保存") if active else "")

    def _edited(self) -> None:
        self._dirty = True
        self._controls()

    def _set_list(self) -> None:
        with QSignalBlocker(self.boards):
            self.boards.clear()
            for summary in self._summaries:
                item = QListWidgetItem(summary.name, self.boards)
                item.setData(Qt.ItemDataRole.UserRole, summary.id)
                label = self.fontMetrics().elidedText(summary.name, Qt.TextElideMode.ElideMiddle, 380)
                item.setToolTip(f"<qt>{escape(label)} · {summary.count} 张</qt>")
                if self.board and self.board.id == summary.id:
                    self.boards.setCurrentItem(item)

    def _discard(self) -> bool:
        if not self._dirty:
            return True
        return self._confirm("放弃未保存的更改？", "上次保存后的布局和名称修改将丢失。", "放弃更改")

    def _confirm(self, title: str, text: str, action: str) -> bool:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("绘画参考板")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(title)
        dialog.setInformativeText(text)
        accept = dialog.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        confirmed = dialog.clickedButton() == accept
        dialog.deleteLater()
        return confirmed

    def _reload(self) -> None:
        if not self.busy and self._discard():
            self._start("reload", self.service.list_boards)

    def _new(self) -> None:
        if not self.busy and self._discard():
            self._draft()
            self.name.selectAll()
            self.name.setFocus()

    def _draft(self) -> None:
        names = {summary.name.casefold() for summary in self._summaries}
        name = "未命名参考板"
        index = 1
        while name in names:
            index += 1
            name = f"未命名参考板 {index}"
        self._display(Board(uuid4(), name, 0, ()))
        if self.selected:
            self._add(initial=True)

    def _switch(self, item: QListWidgetItem | None, previous: QListWidgetItem | None) -> None:
        if not item or self.busy:
            return
        if not self._discard():
            with QSignalBlocker(self.boards):
                self.boards.setCurrentItem(previous)
            return
        self._start("read", partial(self.service.get, item.data(Qt.ItemDataRole.UserRole)))

    def _add(self, *, initial: bool = False) -> None:
        if len(self.canvas.pieces) + len(self.selected) > MAX_BOARD_ITEMS:
            self._error(f"每块参考板最多放置 {MAX_BOARD_ITEMS} 张图，请减少所选数量。")
            return
        self.canvas.append(self.selected)
        if not initial:
            self._edited()

    def _save(self) -> None:
        if self.board and not self.busy:
            snapshot = replace(
                self.board, name=self.name.text(),
                items=tuple(piece.snapshot() for piece in self.canvas.ordered()),
            )
            self._start("save", partial(self.service.save, snapshot))

    def _delete(self) -> None:
        if self.board and not self.busy and self.board.revision and self._confirm(
            "删除参考板「" + self.fontMetrics().elidedText(
                self.board.name, Qt.TextElideMode.ElideMiddle, 330,
            ) + "」？",
            "这块参考板的布局和未保存修改将全部丢失。素材库中的图片会保留。", "删除参考板",
        ):
            self._start("delete", partial(
                self.service.delete, self.board.id, revision=self.board.revision, confirmed=True,
            ))

    def _start(self, action: str, work: Callable[[], object]) -> None:
        self.error.hide()
        self.busy = True
        self._controls()
        self.state.setText({"save": "正在保存…", "delete": "正在删除…"}.get(action, "正在读取…"))
        self.tasks.start(action, work)

    def _error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    def _display(self, board: Board) -> None:
        self.board = board
        self._dirty = False
        self.error.hide()
        self._set_list()
        with QSignalBlocker(self.name):
            restore_text(self.name, board.name)
        self.canvas.load(board.items)
        self._controls()

    @Slot(object, object, str)
    def _finished(self, action: str, result: object, error: str) -> None:
        self.busy = False
        if error:
            self._closing = False
            self._set_list()
            self._error(error)
            self._controls()
        elif self._closing:
            self._wait_to_close()
        elif action in ("list", "reload"):
            self._summaries = result
            if not self._summaries or (action == "list" and self.selected):
                self._draft()
            else:
                ids = [entry.id for entry in self._summaries]
                current = self.board.id if self.board and self.board.id in ids else ids[0]
                self._start("read", partial(self.service.get, current))
        elif action == "delete":
            self._summaries = tuple(s for s in self._summaries if s.id != self.board.id)
            self._draft()
        elif action == "save" and isinstance(result, Board):
            self._summaries = (BoardSummary(result.id, result.name, result.revision, len(result.items)),
                               *(s for s in self._summaries if s.id != result.id))
            self.board = result
            self._dirty = False
            with QSignalBlocker(self.name):
                restore_text(self.name, result.name)
            self._set_list()
            self._controls()
        elif isinstance(result, Board):
            self._display(result)

    def reject(self) -> None:
        if self._closing or (not self.busy and not self._discard()):
            return
        self._closing = True
        if not self.busy:
            self._wait_to_close()

    def _wait_to_close(self) -> None:
        self.setEnabled(False)
        self.canvas.stop()
        if self.canvas.tasks.pool.activeThreadCount() or self.tasks.pool.activeThreadCount():
            QTimer.singleShot(20, self._wait_to_close)
        else:
            super().reject()
