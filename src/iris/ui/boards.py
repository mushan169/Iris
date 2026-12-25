"""Explicit editing and saving of independent reference board layouts."""

from collections.abc import Callable
from dataclasses import replace
from functools import partial
from html import escape
from uuid import UUID, uuid4

from PySide6.QtCore import QPoint, QPointF, QSignalBlocker, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from iris.domain.library import Library
from iris.services import ImageRegion, ImportReport
from iris.services.boards import MAX_BOARD_ITEMS, Board, BoardService, BoardSummary
from iris.services.resource_links import ResourceTopic
from iris.ui.board_canvas import BoardCanvas, Piece
from iris.ui.board_chrome import BoardBar, EmptyGuide
from iris.ui.controls import button, restore_text
from iris.ui.lightness import LightnessPanel
from iris.ui.style import STYLE, icon
from iris.ui.tasks import Tasks
from iris.ui.theme import themed_style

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
    browse_requested = Signal()
    region_requested = Signal(object)
    resources_requested = Signal(object)

    def __init__(
        self, library: Library, selected: tuple[UUID, ...], *,
        initial_region: tuple[UUID, ImageRegion] | None = None,
    ) -> None:
        # Windows hides owned windows when their owner is minimized. MainWindow
        # holds the board and coordinates closing it without a native owner.
        flags = Qt.WindowType
        super().__init__(None, flags.Window | flags.FramelessWindowHint
                         | flags.WindowMaximizeButtonHint | flags.WindowMinimizeButtonHint)
        self.setWindowTitle("绘画参考板")
        self.setWindowIcon(icon("iris"))
        themed_style(self, STYLE + _STYLE)
        self.setMinimumSize(320, 220)
        self.resize(1080, 710)
        self.service = BoardService(library)
        self.selected = selected
        self._initial_region = initial_region
        self.board: Board | None = None
        self._summaries: tuple[BoardSummary, ...] = ()
        self.busy = False
        self._browser_busy = False
        self._drop_center: QPointF | None = None
        self._dirty = False
        self._closing = False
        self._maximized = False
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.canvas = BoardCanvas(library)
        self._analysis_id: UUID | None = None
        # A viewport child would scroll with the board when panning or fitting.
        self.analysis = LightnessPanel(self.canvas)
        self.analysis.changed.connect(self._analysis_changed)
        self.canvas.region_requested.connect(self.region_requested)
        self.canvas.edited.connect(self._edited)
        self.canvas.updated.connect(self._counts)
        self.canvas.scene().selectionChanged.connect(self._selection)

        layout = QHBoxLayout(self)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)
        self.sidebar = self._sidebar()
        layout.addWidget(self.sidebar)
        main = QVBoxLayout()
        main.setSpacing(0)
        self.header = self._header()
        main.addWidget(self.header)
        self.error = QLabel()
        self.error.setStyleSheet("background: #39272d; color: #ffc5b9; padding: 8px 14px;")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        main.addWidget(self.error)
        main.addWidget(self.canvas, 1)
        self.cancel_import = QPushButton()
        self.cancel_import.hide()
        main.addWidget(self.cancel_import)
        self.tools = self._tools()
        main.addWidget(self.tools)
        layout.addLayout(main, 1)

        self.empty_guide = EmptyGuide(self.canvas)
        self.browse = self.empty_guide.browse
        self.browse.clicked.connect(self.browse_requested)
        self.bar = BoardBar(self)
        self.menu_button = self.bar.menu
        self.menu = QMenu(self)
        self.menu_button.clicked.connect(lambda: self._menu(
            self.menu_button.mapToGlobal(QPoint(0, self.menu_button.height() + 4)),
        ))
        self.canvas.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.canvas.customContextMenuRequested.connect(self._canvas_menu)
        self._set_panels(False)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save.click)
        shortcut = QShortcut(QKeySequence("Delete"), self.canvas, activated=self.remove.click)
        shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence("Tab"), self, activated=self._toggle_panels)
        QShortcut(QKeySequence("F11"), self, activated=self._fullscreen)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=self._pin)
        fit = QShortcut(QKeySequence("F"), self.canvas, activated=self.fit.click)
        fit.setContext(Qt.ShortcutContext.WidgetShortcut)
        analyze = QShortcut(QKeySequence("L"), self.canvas, activated=self._toggle_analysis)
        analyze.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._start("list", self.service.list_boards)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and not self.analysis.isHidden():
            self.analysis.stop()
        else:
            super().keyPressEvent(event)

    def _toggle_analysis(self, key: UUID | None = None) -> None:
        if not self.canvas.isEnabled() or self._closing:
            return
        selection = self.canvas.scene().selectedItems()
        if len(selection) != 1:
            return
        piece: Piece = selection[0]
        # A menu may have stayed open across a change of selection or source status.
        if not piece.has_image() or (key is not None and key != piece.item.id):
            return
        self.canvas.setFocus()
        if self.analysis.isHidden() and piece.item.asset_id is not None:
            self._analysis_id = piece.item.id
            self.analysis.start(self.canvas.images, piece.item.asset_id, region=piece.item.region)
        else:
            self.analysis.stop()

    def _analysis_changed(self) -> None:
        if self._analysis_id is None:
            return
        if piece := self.canvas.pieces.get(self._analysis_id):
            piece.lightness = self.analysis.image
            piece.grid = self.analysis.grid
            piece.update()
        if self.analysis.isHidden():
            self._analysis_id = None

    def _set_panels(self, show: bool) -> None:
        self.bar.hide()
        for panel in (self.sidebar, self.header, self.tools):
            panel.setVisible(show)
        self.setMinimumSize(820 if show else 320, 460 if show else 220)
        self.canvas.setFocus()

    def _toggle_panels(self) -> None:
        self._set_panels(self.header.isHidden())

    def _fullscreen(self) -> None:
        if self.isFullScreen():
            if self._maximized:
                self.showMaximized()
            else:
                self.showNormal()
        else:
            self._maximized = self.isMaximized()
            self._set_panels(False)
            self.showFullScreen()

    def _pin(self) -> None:
        flag = Qt.WindowType.WindowStaysOnTopHint
        geometry = self.saveGeometry()
        self.setWindowFlag(flag, not bool(self.windowFlags() & flag))
        self.restoreGeometry(geometry)
        self.show()
        self.bar.pin.setChecked(bool(self.windowFlags() & flag))
        self.canvas.setFocus()

    def _canvas_menu(self, point: QPoint) -> None:
        piece = self.canvas.itemAt(point)
        if piece and not piece.isSelected():
            self.canvas.scene().clearSelection()
            piece.setSelected(True)
        self._menu(self.canvas.viewport().mapToGlobal(point))

    def _menu(self, position: QPoint) -> None:
        menu = self.menu
        menu.clear()
        menu.addAction(icon("board"), ("显示工具栏" if self.header.isHidden() else "隐藏工具栏")
                       + "\tTab", self._toggle_panels)
        menu.addAction(icon("image"), "适应画布\tF", self.fit.click)
        menu.addAction("退出全屏\tF11" if self.isFullScreen() else "全屏\tF11", self._fullscreen)
        pin = menu.addAction("窗口置顶\tCtrl+T", self._pin)
        pin.setCheckable(True)
        pin.setChecked(bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
        menu.addSeparator()
        for topic in (ResourceTopic.POSES, ResourceTopic.LIGHT):
            entry = menu.addAction(icon("compass"), topic.value, partial(self.resources_requested.emit, topic))
            entry.setEnabled(not self.busy and not self._browser_busy)
        menu.addSeparator()
        selection = self.canvas.scene().selectedItems()
        target = selection[0] if len(selection) == 1 else None
        analyze = menu.addAction("明度分析\tL", partial(self._toggle_analysis, target.item.id if target else None))
        analyze.setEnabled(bool(target and target.has_image()) and not self.busy)
        analyze.setCheckable(True)
        analyze.setChecked(not self.analysis.isHidden())
        if target and target.item.region:
            review = menu.addAction(
                icon("image"), "回看原图选区", partial(self.canvas.request_region, target.item.id),
            )
            review.setEnabled(target.can_review())
        menu.addSeparator()
        if selection:
            for name, action in (
                ("放大图片", self.larger.click), ("缩小图片", self.smaller.click),
                ("左转 15°", self.left.click), ("右转 15°", self.right.click),
                ("水平翻转", partial(self.canvas.flip_selected, True)),
                ("垂直翻转", partial(self.canvas.flip_selected, False)),
                ("重置变形与旋转", self.canvas.reset_selected),
                ("移到最上层", self.front.click), ("移到最下层", self.back.click),
                ("移出参考板\tDelete", self.remove.click),
            ):
                menu.addAction(name, action)
            menu.addSeparator()
        browse = menu.addAction(icon("folder"), "浏览并添加图片…", self.browse.click)
        browse.setEnabled(self.browse.isEnabled())
        if self.selected:
            menu.addAction(icon("plus"), self.add.text(), self.add.click).setEnabled(self.add.isEnabled())
        switch = menu.addMenu(icon("folder"), "切换参考板")
        switch.setEnabled(bool(self._summaries))
        for i, board in enumerate(self._summaries):
            label = self.fontMetrics().elidedText(board.name, Qt.TextElideMode.ElideMiddle, 280)
            action = switch.addAction(label.replace("&", "&&"), partial(self.boards.setCurrentRow, i))
            action.setCheckable(True)
            action.setChecked(bool(self.board and board.id == self.board.id))
        menu.addAction(icon("plus"), "新建参考板", self.new.click)
        menu.addAction(icon("edit"), "修改名称…", self._edit_name)
        menu.addAction(icon("check"), "保存布局\tCtrl+S", self.save.click).setEnabled(self.save.isEnabled())
        menu.popup(position)

    def _edit_name(self) -> None:
        self._set_panels(True)
        self.name.selectAll()
        self.name.setFocus()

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
        self.guide = QLabel()
        status.addWidget(self.guide)
        layout.addLayout(status)
        return panel

    def _selection(self) -> None:
        selection = self.canvas.scene().selectedItems()
        if self._analysis_id and (len(selection) != 1 or selection[0].item.id != self._analysis_id):
            self.analysis.stop()
        for control in (self.smaller, self.larger, self.left, self.right, self.front, self.back, self.remove):
            control.setEnabled(bool(selection) and not self.busy)
        self.scale.setText(f"{selection[0].scale():.0%}" if len(selection) == 1 else "图片")
        self.guide.setText(
            "拖角等比缩放 · 拖边拉伸 · 拖圆柄旋转 · Shift 吸附 15° · L 明度分析" if len(selection) == 1
            else "滚轮缩放画布    ·    拖动空白平移    ·    Ctrl + 滚轮缩放所选"
        )

    def _counts(self) -> None:
        if self._analysis_id:
            current = self.canvas.pieces.get(self._analysis_id)
            if not current or not current.has_image():
                self.analysis.stop()
        pieces = self.canvas.pieces.values()
        loading = sum(piece.loading for piece in pieces)
        missing = sum(not piece.loading and piece.image.isNull() for piece in pieces)
        text = f"共 {len(pieces)} 张"
        if loading:
            text += f"    载入中 {loading}"
        if missing:
            text += f"    占位 {missing}"
        self.count.setText(text)
        self.empty_guide.setVisible(not self.busy and self.board is not None and not self.canvas.pieces)

    def _controls(self) -> None:
        active = self.board is not None and not self.busy
        saved = bool(self.board and self.board.revision)
        for control in (self.name, self.canvas, self.fit):
            control.setEnabled(active)
        self.add.setEnabled(active and not self._browser_busy)
        self.browse.setEnabled(active and not self._browser_busy)
        self.empty_guide.setVisible(active and not self.canvas.pieces)
        self.menu_button.setEnabled(not self.busy)
        for control in (self.new, self.boards, self.reload):
            control.setEnabled(not self.busy)
        self.delete.setEnabled(active and saved)
        self.save.setEnabled(active and (not saved or self._dirty) and bool(self.name.text().strip()))
        self._selection()
        title = self.name.text().strip() or "未命名参考板"
        self.setWindowTitle(f"{title}{' *' if self._dirty or not saved else ''}  ·  绘画参考板")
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
            self._edit_name()

    def _draft(self) -> None:
        names = {summary.name.casefold() for summary in self._summaries}
        name = "未命名参考板"
        index = 1
        while name in names:
            index += 1
            name = f"未命名参考板 {index}"
        self._display(Board(uuid4(), name, 0, ()))
        if self._initial_region is not None:
            request, self._initial_region = self._initial_region, None
            self.place_region(*request)
        elif self.selected:
            self._add(initial=True)

    def _switch(self, item: QListWidgetItem | None, previous: QListWidgetItem | None) -> None:
        if not item or self.busy:
            return
        if not self._discard():
            with QSignalBlocker(self.boards):
                self.boards.setCurrentItem(previous)
            return
        self._start("read", partial(self.service.get, item.data(Qt.ItemDataRole.UserRole)))

    def new_assets(self) -> set[UUID]:
        saved = {item.id for item in self.board.items} if self.board else set()
        return {
            piece.item.asset_id for piece in self.canvas.pieces.values()
            if piece.item.asset_id and piece.item.id not in saved
        }

    def set_browser_busy(self, busy: bool) -> None:
        self._browser_busy = busy
        self._controls()

    def set_selection(self, ids: tuple[UUID, ...]) -> None:
        self.selected = ids
        self.add.setText(f"添加所选 {len(ids)} 张")
        self.add.setVisible(bool(ids))

    def place(self, ids: tuple[UUID, ...], center: QPointF) -> None:
        self.error.hide()
        self.canvas.append_at(ids, center)
        self._edited()
        self.canvas.setFocus()

    def place_region(self, asset_id: UUID, region: ImageRegion) -> bool:
        if self.busy or self._browser_busy or self._closing or self.board is None or not self.isEnabled():
            self._error("参考板暂时无法添加选区，请等当前操作完成后重试。")
            return False
        if len(self.canvas.pieces) >= MAX_BOARD_ITEMS:
            self._error(f"每块参考板最多放置 {MAX_BOARD_ITEMS} 张图，请先移出部分图块。")
            return False
        if not isinstance(asset_id, UUID) or not isinstance(region, ImageRegion):
            self._error("选区已失效，请重新框选。")
            return False
        self.error.hide()
        self.canvas.append_region(asset_id, region)
        self._edited()
        self.canvas.setFocus()
        return True

    @property
    def importing(self) -> bool:
        return self._drop_center is not None

    def begin_import(self, center: QPointF, total: int) -> None:
        self._drop_center = center
        self.busy = True
        self.error.hide()
        self._controls()
        self.state.setText("正在导入…")
        self.cancel_import.setText(f"正在导入  0 / {total}    ·    取消导入")
        self.cancel_import.setEnabled(True)
        self.cancel_import.show()

    def finish_import(self, report: ImportReport | None, error: str) -> None:
        center, self._drop_center = self._drop_center, None
        self.cancel_import.hide()
        self.layout().activate()
        self.busy = False
        self._controls()
        if error:
            self._error(error)
        elif report and center is not None:
            ids = tuple(
                item.operation.asset.id for item in report.results
                if item.operation and item.status in ("imported", "duplicate", "restored")
            )
            if ids:
                self.place(ids, center)
            failed = sum(item.status in ("failed", "in_progress") for item in report.results)
            if failed:
                self._error(f"{failed} 张未能放入参考板，请在素材库底部查看导入结果。")

    def _add(self, *, initial: bool = False) -> None:
        if not self.selected or self.busy or self._browser_busy:
            return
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
        if action != "save":
            self.analysis.stop()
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
        self.canvas.setFocus()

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
            if not self._summaries or (action == "list" and (self.selected or self._initial_region)):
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
        if self.importing:
            self.cancel_import.click()
            return
        if self._closing or (not self.busy and not self._discard()):
            return
        self._closing = True
        self.analysis.stop()
        if not self.busy:
            self._wait_to_close()

    def _wait_to_close(self) -> None:
        self.setEnabled(False)
        self.canvas.stop()
        if any(queue.pool.activeThreadCount() for queue in (self.canvas.tasks, self.tasks, self.analysis.tasks)):
            QTimer.singleShot(20, self._wait_to_close)
        else:
            super().reject()
