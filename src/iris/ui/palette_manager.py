"""Manage personal palettes in a single window. All library operations run on the browser queue."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from html import escape
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction, QColor, QCloseEvent, QKeySequence, QPainter, QPainterPath, QPaintEvent, QResizeEvent, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget,
)

from iris.domain.assets import Asset
from iris.domain.colors import ColorRange
from iris.domain.library import Library, LibraryError
from iris.domain.saved_palettes import (
    NewPalette, PaletteCatalog, PaletteTarget, SavedSwatch, UNGROUPED, palette_name,
)
from iris.services import AcoExportService, AssetService, SavedPaletteService
from iris.services.aco import AcoExistsError, aco_filename
from iris.ui.asset_model import AssetModel
from iris.ui.color_ranges import ColorRangesDialog
from iris.ui.controls import SingleClickButton, button
from iris.ui.desktop_session import DesktopSession
from iris.ui.palette_controls import PaletteEditor, PaletteOverview, PaletteTree, label
from iris.ui.palette_grid import SwatchGrid
from iris.ui.palette_popups import PaletteMenu
from iris.ui.preview import Preview
from iris.ui.style import icon
from iris.ui.theme import themed_style


_STYLE = """
QWidget#palettePage, QListWidget#swatchGrid { background: #17181d; }
QListWidget#paletteOverview { background: transparent; border: none; outline: none; }
QWidget#paletteNav { background: #1e1f25; border: 1px solid #34353e; border-radius: 12px; }
QWidget#paletteHead { background: #212228; border: 1px solid #34353e; border-radius: 12px; }
QWidget#paletteForm { background: #252630; border: 1px solid #41414e; border-radius: 8px; }
QWidget#palettePage QLabel#managerTitle { font-size: 19px; font-weight: 600; }
QLabel#paletteTitle { font-size: 22px; font-weight: 600; }
QLabel#paletteCount { color: #b9bbca; font-size: 13px; }
QLabel#targetBadge { color: #d4c8ff; background: #342d4b; border-radius: 6px; padding: 5px 9px; }
QLabel#colorTitle { font-size: 16px; font-weight: 600; }
QLabel#colorValue { font-family: "Consolas"; font-size: 14px; color: #bfc0ce; }
QWidget#palettePage QLineEdit, QWidget#palettePage QComboBox {
    background: #191a20; border: 1px solid #474954; border-radius: 6px; min-height: 32px;
    selection-background-color: #544575; padding: 0 9px; placeholder-text-color: #999aad;
}
QWidget#palettePage QLineEdit:focus, QWidget#palettePage QComboBox:focus { border-color: #b9a7ff; }
QWidget#palettePage QPushButton#flat { padding: 0 7px; color: #c9c8d7; }
QWidget#palettePage QPushButton#flat:disabled { background: transparent; color: #777888; }
QWidget#palettePage QPushButton#link {
    padding: 0 4px; background: transparent; border-color: transparent; color: #c6b7ff;
    min-height: 30px; text-align: left;
}
QWidget#palettePage QPushButton#link:hover, QWidget#palettePage QPushButton#link:focus {
    background: #363047;
}
QWidget#palettePage QPushButton#link:disabled { color: #9b9cac; }
QWidget#palettePage QPushButton#smallTool { min-width: 34px; padding: 0 4px; }
QWidget#palettePage QPushButton#removeColor { color: #eab7ae; background: transparent; padding: 0 10px; }
QWidget#palettePage QPushButton#removeColor:hover { background: #492d34; }
QWidget#palettePage QPushButton#primary { padding: 0 13px; }
QWidget#palettePage QPushButton:focus { border-color: #ab95ff; }
QWidget#palettePage QTreeWidget::item { height: 39px; }
"""


def _panel(name: str) -> QWidget:
    widget = QWidget()
    widget.setObjectName(name)
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    return widget


def _rule() -> QWidget:
    rule = label("", "rule")
    rule.setFixedHeight(1)
    return rule


def _tool(symbol: str, caption: str) -> QPushButton:
    item = button("", symbol, "smallTool")
    item.setAccessibleName(caption)
    item.setToolTip(caption)
    return item


class _Ribbon(QWidget):
    """Fit the ordered palette into the export preview, including long palettes."""

    def __init__(self) -> None:
        super().__init__()
        self.colors: tuple[SavedSwatch, ...] = ()
        self.setFixedHeight(42)

    def paintEvent(self, event: QPaintEvent) -> None:
        if not self.colors:
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            count = len(self.colors)
            n = min(max(1, self.width()), count)
            outline = QPainterPath()
            outline.addRoundedRect(self.rect().toRectF(), 7, 7)
            painter.setClipPath(outline)
            for i in range(n):
                x = self.width() * i // n
                width = self.width() * (i + 1) // n - x
                painter.setBrush(QColor(self.colors[i * count // n].hex))
                if width > 12:
                    painter.drawRoundedRect(x + 1, 0, width - 2, self.height(), 5, 5)
                else:
                    painter.drawRect(x, 0, width, self.height())


@dataclass(frozen=True, slots=True)
class _TargetResult:
    catalog: PaletteCatalog
    remembered: bool


def _remember(
    library: Library, session: DesktopSession | None, work: Callable[[], PaletteCatalog],
) -> _TargetResult:
    catalog = work()
    if not catalog.current:
        raise LibraryError("目标调色盘已不存在，请刷新。")
    remembered = session is None or session.remember_palette(library.id, catalog.current.id)
    return _TargetResult(catalog, remembered)


def _export(
    library: Library, palette: PaletteTarget, path: Path, existing: AcoExistsError | None,
) -> Path | AcoExistsError:
    try:
        return AcoExportService(library).export(palette, path, overwrite=existing is not None, existing=existing)
    except AcoExistsError as error:
        return error


class PaletteManager(QDialog):
    requested = Signal(object)

    def __init__(
        self, parent: QWidget, model: AssetModel, catalog: PaletteCatalog, session: DesktopSession | None,
    ) -> None:
        super().__init__(parent)
        assert model.library is not None
        self.library = model.library
        self.service = SavedPaletteService(self.library)
        self.session = session
        self.catalog = catalog
        self.group = catalog.current.group if catalog.current else UNGROUPED
        self.target_id = catalog.current.id if catalog.current else None
        self.search_ranges: tuple[ColorRange, ...] = ()
        self.range_dialog: ColorRangesDialog | None = None
        self.modified = False
        self.pending = ""
        self._closing = False
        self._removed: SavedSwatch | None = None
        self._destination: Path | None = None
        self._existing: AcoExistsError | None = None
        self._after_browse: tuple[UUID, str, QPoint] | None = None
        self.setWindowTitle("调色盘  ·  Iris")
        self.setWindowIcon(icon("palette"))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setMinimumSize(820, 480)
        self.resize(1140, 610)
        themed_style(self, _STYLE)
        base = QVBoxLayout(self)
        base.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        base.addWidget(self.stack)
        self.page = _panel("palettePage")
        self.stack.addWidget(self.page)
        self.preview = Preview(self, model)
        self.stack.addWidget(self.preview)
        self.preview.closed.connect(lambda: self.stack.setCurrentWidget(self.page))
        layout = QVBoxLayout(self.page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        layout.addWidget(self._header())
        body = QHBoxLayout()
        body.setSpacing(0)
        layout.addLayout(body, 1)
        self.nav = self._navigation()
        body.addWidget(self.nav)
        work = QVBoxLayout()
        work.setContentsMargins(12, 5, 12, 2)
        work.setSpacing(12)
        body.addLayout(work, 1)
        self.heading = self._heading()
        work.addWidget(self.heading)
        self.editor = PaletteEditor()
        self.editor.submitted.connect(self._submit)
        self.editor.cancelled.connect(self._cancel)
        self.editor.groups.currentTextChanged.connect(self._move_destination_changed)
        work.addWidget(self.editor)
        self.overview = PaletteOverview(self.tree)
        self.overview.requested.connect(self._open_member)
        work.addWidget(self.overview, 1)
        self.grid = SwatchGrid()
        self.grid.currentRowChanged.connect(self._selection)
        self.grid.moved.connect(self._move)
        self.grid.rename.connect(lambda: self._edit("color"))
        self.grid.copy.connect(self._copy)
        self.grid.source.connect(self._source)
        self.grid.remove.connect(self._remove)
        work.addWidget(self.grid, 1)
        self.empty = self._empty()
        work.addWidget(self.empty, 1)
        self.details = self._details()
        work.addWidget(self.details)
        self.export_panel = self._export_panel()
        work.addWidget(self.export_panel)
        work.addWidget(_rule())
        work.addLayout(self._footer())
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self._restore)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        self._display(catalog)

    def _header(self) -> QWidget:
        header = _panel("paletteHead")
        row = QHBoxLayout(header)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(12)
        mark = QLabel()
        mark.setPixmap(icon("palette").pixmap(QSize(26, 26)))
        row.addWidget(mark)
        row.addWidget(label("调色盘", "managerTitle"))
        row.addSpacing(6)
        rule = label("", "rule")
        rule.setFixedSize(1, 20)
        row.addWidget(rule)
        library = label(self.library.name, "muted", elide=True)
        library.setToolTip(f"<qt>{escape(self.library.name)}</qt>")
        row.addWidget(library, 1)
        self.resources = button("配色资源", "compass")
        self.resources.setToolTip("查找配色网站，返回后继续编辑调色盘")
        row.addWidget(self.resources)
        self.add = button("手动加色", "plus")
        self.add.clicked.connect(lambda: self._edit("add"))
        row.addWidget(self.add)
        self.multi = button("多色筛选", "search")
        self.multi.setToolTip("从当前调色盘选取颜色，按容差和占比查找素材")
        self.multi.clicked.connect(self._find_colors)
        row.addWidget(self.multi)
        self.export = button("导出 .aco", "export", "primary")
        self.export.clicked.connect(self._show_export)
        row.addWidget(self.export)
        return header

    def _navigation(self) -> QWidget:
        nav = _panel("paletteNav")
        nav.setFixedWidth(234)
        col = QVBoxLayout(nav)
        col.setContentsMargins(10, 12, 10, 10)
        col.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索组名或调色盘")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search", "#aaaabb"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self._filter)
        col.addWidget(self.search)
        tools = QHBoxLayout()
        tools.setContentsMargins(5, 0, 0, 0)
        tools.addWidget(label("我的分组", "folderHeading"), 1)
        self.group_menu = PaletteMenu(self)
        self.group_menu.addAction(icon("plus"), "新建调色盘", lambda: self._edit("new"))
        self.group_menu.addAction(icon("folder"), "新建分组", lambda: self._edit("new-group"))
        self.group_menu.addSeparator()
        self.edit_group = self.group_menu.addAction(
            icon("edit"), "重命名分组\tF2", lambda: self._edit("rename-group")
        )
        self.dissolve = self.group_menu.addAction("解散分组…", lambda: self._edit("dissolve"))
        self.blank_menu = PaletteMenu(self)
        self.blank_menu.addAction(icon("folder"), "新建分组", lambda: self._edit("new-group"))
        self.blank_menu.addAction(icon("plus"), "新建调色盘", lambda: self._edit("new"))
        self.new_group = button("新建组", "plus", "link")
        self.new_group.clicked.connect(lambda: self._edit("new-group"))
        tools.addWidget(self.new_group)
        col.addLayout(tools)
        self.tree = PaletteTree()
        self.tree.selected.connect(self._browse)
        self.tree.command.connect(self._tree_command)
        self.tree.moved.connect(self._move_palette)
        self.tree.drag_status.connect(self._drag_status)
        col.addWidget(self.tree, 1)
        self.no_results = label("没有匹配的调色盘", "muted")
        self.no_results.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self.no_results, 1)
        self.new_palette = button("新建调色盘", "plus")
        self.new_palette.clicked.connect(lambda: self._edit("new"))
        col.addWidget(self.new_palette)
        return nav

    def _heading(self) -> QWidget:
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(4, 0, 0, 0)
        row.setSpacing(10)
        self.title = label("", "paletteTitle")
        self.count = label("", "paletteCount")
        self.badge = label("当前收藏目标", "targetBadge")
        self.set_target = button("设为收藏目标", "check", "link")
        self.set_target.clicked.connect(self._set_target)
        self.rename = button("重命名", "edit", "flat")
        self.rename.clicked.connect(lambda: self._edit("rename"))
        self.move = button("移到分组", "folder", "flat")
        self.move.clicked.connect(lambda: self._edit("move"))
        self.more = button("", "more", "flat")
        self.more.setAccessibleName("更多调色盘操作")
        self.more.setToolTip("更多调色盘操作")
        self.palette_menu = PaletteMenu(self)
        self.palette_menu.addAction(icon("edit"), "重命名调色盘\tF2", lambda: self._edit("rename"))
        self.move_menu = PaletteMenu(self.palette_menu)
        self.move_menu.setTitle("移到分组")
        self.move_menu.setIcon(icon("folder"))
        self.palette_menu.addMenu(self.move_menu)
        self.move_menu.triggered.connect(self._choose_destination)
        self.target_action = self.palette_menu.addAction(icon("check"), "设为收藏目标", self._set_target)
        self.palette_menu.addSeparator()
        self.delete = self.palette_menu.addAction("删除调色盘…", lambda: self._edit("delete"))
        self.more.clicked.connect(
            lambda: self.palette_menu.popup(self.more.mapToGlobal(self.more.rect().bottomLeft()))
        )
        self.manage_group = button("重命名分组", "edit", "flat")
        self.manage_group.clicked.connect(lambda: self._edit("rename-group"))
        self.dissolve_button = button("解散分组", "folder", "flat")
        self.dissolve_button.clicked.connect(lambda: self._edit("dissolve"))
        row.addWidget(self.title)
        for item in (self.count, self.badge, self.set_target):
            row.addWidget(item)
        row.addStretch(1)
        for item in (self.rename, self.move, self.more, self.manage_group, self.dissolve_button):
            row.addWidget(item)
        return widget

    def _empty(self) -> QWidget:
        widget = QWidget()
        col = QVBoxLayout(widget)
        col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark = QLabel()
        mark.setPixmap(icon("palette").pixmap(54, 54))
        self.empty_text = label("", "managerTitle")
        self.empty_hint = label("", "muted")
        for item in (mark, self.empty_text, self.empty_hint):
            item.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(item)
        col.addSpacing(12)
        self.first = button("", "plus", "primary")
        self.first.clicked.connect(lambda: self._edit("add" if self.catalog.current else "new"))
        col.addWidget(self.first, 0, Qt.AlignmentFlag.AlignHCenter)
        return widget

    def _details(self) -> QWidget:
        widget = QWidget()
        col = QVBoxLayout(widget)
        col.setContentsMargins(4, 0, 4, 2)
        col.addWidget(_rule())
        row = QHBoxLayout()
        row.setContentsMargins(0, 12, 0, 6)
        row.setSpacing(10)
        col.addLayout(row)
        self.sample = QLabel()
        self.sample.setFixedSize(68, 68)
        row.addWidget(self.sample)
        info = QVBoxLayout()
        info.setSpacing(1)
        row.addLayout(info, 1)
        title = QHBoxLayout()
        self.color_name = label("", "colorTitle")
        self.rename_color = button("", "edit", "link")
        self.rename_color.setMinimumWidth(32)
        self.rename_color.setAccessibleName("编辑色名")
        self.rename_color.setToolTip("编辑色名 (F2)")
        self.rename_color.clicked.connect(lambda: self._edit("color"))
        title.addWidget(self.color_name)
        title.addWidget(self.rename_color)
        title.addStretch()
        info.addLayout(title)
        self.values = label("", "colorValue", elide=True)
        info.addWidget(self.values)
        self.source = button("", "image", "link")
        self.source.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.source.clicked.connect(self._source)
        info.addWidget(self.source)
        self.copy = button("复制 HEX", "copy")
        self.copy.setAccessibleName("复制 HEX")
        self.copy.setToolTip("复制 HEX (Ctrl+C)")
        self.copy.clicked.connect(self._copy)
        self.left = _tool("prev", "左移一位")
        self.right = _tool("next", "右移一位")
        self.left.clicked.connect(lambda: self._step(-1))
        self.right.clicked.connect(lambda: self._step(1))
        self.remove = SingleClickButton("移除")
        self.remove.setObjectName("removeColor")
        self.remove.clicked.connect(self._remove)
        for item in (self.copy, self.left, self.right, self.remove):
            row.addWidget(item)
        return widget

    def _export_panel(self) -> QWidget:
        widget = QWidget()
        col = QVBoxLayout(widget)
        col.setContentsMargins(4, 0, 4, 0)
        col.addWidget(_rule())
        self.ribbon = _Ribbon()
        col.addWidget(self.ribbon)
        row = QHBoxLayout()
        self.export_info = label("", "muted", elide=True)
        row.addWidget(self.export_info, 1)
        self.back = QPushButton("取消")
        self.back.clicked.connect(self._cancel)
        row.addWidget(self.back)
        self.save = button("选择位置并保存", "export", "primary")
        self.save.clicked.connect(self._choose_file)
        row.addWidget(self.save)
        col.addLayout(row)
        widget.hide()
        return widget

    def _footer(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 0, 0)
        self.status = label("", "muted", elide=True)
        self.status.setMinimumHeight(30)
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        self.undo = button("撤销移除", "restore", "link")
        self.undo.setToolTip("恢复刚刚移除的颜色 (Ctrl+Z)")
        self.undo.clicked.connect(self._restore)
        row.addWidget(self.undo)
        self.reload = button("", "reload", "flat")
        self.reload.setAccessibleName("刷新调色盘")
        self.reload.setToolTip("刷新 (F5)")
        self.reload.clicked.connect(self.refresh)
        row.addWidget(self.reload)
        return row

    def _filter(self) -> None:
        query = self.search.text().strip().casefold()
        visible = False
        for name, item in self.tree.groups.items():
            match = query in name.casefold()
            child_match = False
            for i in range(item.childCount()):
                child = item.child(i)
                found = match or query in child.text(0).casefold()
                child.setHidden(not found)
                child_match |= found
            item.setHidden(not match and not child_match)
            if query and child_match:
                item.setExpanded(True)
            visible |= not item.isHidden()
        self.tree.setVisible(visible)
        self.no_results.setVisible(not visible)

    def _open_member(self, key: UUID, command: str, point: QPoint) -> None:
        if self.pending or self.editor.mode or key not in self.tree.palettes:
            return
        if self.tree.palettes[key].isHidden():
            self.search.clear()
        self.tree.setCurrentItem(self.tree.palettes[key], 0)
        if command != "open":
            self._tree_command(command, point)

    def _tree_command(self, command: str, point: QPoint) -> None:
        if self.editor.mode or not self.export_panel.isHidden() or self._closing:
            return
        # Menus and shortcuts must operate on the exact row the user chose,
        # including when an unselected palette is still loading.
        if command == "blank" and not self.pending:
            self.blank_menu.popup(point)
            return
        item = self.tree.currentItem()
        if not item:
            return
        key = item.data(0, Qt.ItemDataRole.UserRole)
        if self.pending:
            if self.pending == "browse" and key:
                self._after_browse = key, command, point
            return
        if key and (not self.catalog.current or key != self.catalog.current.id):
            return
        if command == "menu":
            (self.palette_menu if key else self.group_menu).popup(point)
        elif not key and self.group == UNGROUPED:
            self._notice("「未分组」是系统分组，可在组内新建调色盘。")
        elif command == "edit":
            self._edit("rename" if key else "rename-group")
        elif command == "delete":
            self._edit("delete" if key else "dissolve")

    def _destinations(self) -> None:
        self.move_menu.clear()
        for group in self.catalog.groups:
            shown = self.fontMetrics().elidedText(group, Qt.TextElideMode.ElideMiddle, 240)
            action = self.move_menu.addAction(shown.replace("&", "&&"))
            action.setToolTip(group)
            action.setData(group)
            action.setCheckable(True)
            action.setChecked(group == self.group)
            action.setEnabled(group != self.group)

    def _choose_destination(self, action: QAction) -> None:
        if action.isEnabled() and self.catalog.current:
            self._move_palette(self.catalog.current.id, action.data())

    def _move_palette(self, key: UUID, group: str) -> None:
        if self.pending or self.editor.mode not in ("", "move") or not self.export_panel.isHidden():
            return
        palette = next((p for p in self.catalog.targets if p.id == key), None)
        if not palette or group not in self.catalog.groups or palette.group == group:
            return
        self._start("move", partial(self.service.update_palette, palette, NewPalette(palette.name, group),
                                    expected_group_id=self.catalog.group_id(group)))

    def _drag_status(self, name: str, group: str) -> None:
        if not name:
            self._notice()
            return
        limit = max(72, (self.status.width() - 176) // 2)

        def short(text: str) -> str:
            return self.status.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, limit)

        destination = f"松开移入「{short(group)}」" if group else "请拖到其他分组"
        self.status.setText(f"正在移动「{short(name)}」    ·    {destination}    ·    Esc 取消")

    def _browse(self, group: str, key: UUID | None) -> None:
        if self.pending:
            return
        if key is None:
            self.group = group
            # A group is a selectable object, even when it contains palettes.
            self._display(replace(self.catalog, current=None, swatches=()), rebuild_tree=False)
        elif not self.catalog.current or self.catalog.current.id != key:
            self._start("browse", partial(self.service.catalog, key))

    def refresh(self) -> None:
        if (not self.pending and self.stack.currentWidget() == self.page
                and not self.editor.mode and self.export_panel.isHidden()):
            key = self.catalog.current.id if self.catalog.current else None
            self._start("refresh", partial(self.service.catalog, key))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_heading()
        if not self.export_panel.isHidden():
            self._fit_export_info()
        self._selection()

    def _fit_heading(self) -> None:
        current = self.catalog.current
        compact = self.width() < 930
        self.rename.setVisible(bool(current) and not compact)
        self.move.setVisible(bool(current) and not compact)
        self.copy.setText("" if compact else "复制 HEX")
        limit = min(300, self.width() - (570 if compact else 745))
        if not current:
            limit = min(415, self.width() - 625)
        self.title.setText(self.title.fontMetrics().elidedText(
            current.name if current else self.group, Qt.TextElideMode.ElideRight, limit,
        ))

    def _display(
        self, catalog: PaletteCatalog, selected: UUID | None = None, *, rebuild_tree: bool = True,
    ) -> None:
        self.catalog = catalog
        current = catalog.current
        if current:
            self.group = current.group
            self.title.setToolTip(f"<qt>{escape(current.label)}</qt>")
            self.count.setText(f"{current.count} 色")
            self._destinations()
        else:
            if self.group not in catalog.groups:
                self.group = UNGROUPED
            self.overview.display(catalog, self.group, self.target_id)
            self.title.setToolTip(f"<qt>{escape(self.group)}</qt>")
            self.count.setText(f"{self.overview.count()} 个调色盘")
        self._fit_heading()
        self.badge.setVisible(bool(current and current.id == self.target_id))
        self.set_target.setVisible(bool(current and current.id != self.target_id))
        self.target_action.setEnabled(bool(current and current.id != self.target_id))
        self.more.setVisible(bool(current))
        editable = self.group != UNGROUPED
        self.edit_group.setEnabled(editable)
        self.dissolve.setEnabled(editable)
        self.manage_group.setEnabled(editable)
        self.manage_group.setVisible(not current and editable)
        self.dissolve_button.setVisible(not current and editable)
        if self._removed and (not current or self._removed.palette_id != current.id
                              or self._removed.revision + 1 != current.revision):
            self._removed = None
        if rebuild_tree:
            self.tree.display(catalog, self.group, self.target_id)
            self._filter()
        self.export.setToolTip("按当前顺序导出 RGB 色板" if catalog.swatches else "请先添加颜色")
        self.grid.setVisible(bool(catalog.swatches))
        members = not current and self.overview.count() > 0
        self.overview.setVisible(members)
        self.empty.setVisible(not catalog.swatches and not members)
        self.empty_text.setText("调色盘还是空的" if current else "这个分组还没有调色盘")
        self.empty_hint.setText("手动添加颜色，或从素材详情收藏主色" if current else "在这里新建，或从左侧拖入调色盘")
        self.first.setText("手动加色" if current else "新建调色盘")
        self.grid.populate(catalog.swatches, selected)
        self._selection()
        self._lock_editor(False)
        self._notice()

    def _selected(self) -> SavedSwatch | None:
        index = self.grid.currentRow()
        return self.catalog.swatches[index] if 0 <= index < len(self.catalog.swatches) else None

    def _selection(self) -> None:
        swatch = self._selected()
        self.details.setVisible(bool(swatch) and self.export_panel.isHidden() and not self.editor.mode)
        if not swatch:
            return
        row = self.grid.currentRow()
        self.sample.setStyleSheet(f"background: {swatch.hex}; border-radius: 9px; border: 1px solid #535461;")
        name = swatch.name or swatch.hex
        self.color_name.setToolTip(f"<qt>{escape(name)}</qt>")
        self.color_name.setText(self.color_name.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 164))
        color = QColor(swatch.hex)
        rgb = f"RGB {color.red()}, {color.green()}, {color.blue()}"
        self.values.setText(f"{swatch.hex}   {rgb}" if swatch.name else rgb)
        self.values.setToolTip(self.values.text())
        self.left.setEnabled(row > 0)
        self.right.setEnabled(row < self.grid.count() - 1)
        if swatch.source_trashed:
            origin = "来源在回收站 · " + swatch.source_name
        else:
            origin = "来自  " + swatch.source_name if swatch.asset_id else "无关联原图"
        self.source.setText(self.source.fontMetrics().elidedText(origin, Qt.TextElideMode.ElideMiddle, 185)
                            .replace("&", "&&"))
        self.source.setToolTip(f"<qt>{escape(origin)}</qt>")
        self.source.setEnabled(bool(swatch.asset_id and not swatch.source_trashed))

    def _notice(self, text: str = "", *, error: bool = False) -> None:
        hint = "将调色盘拖到左侧分组即可移动    ·    右键或点 … 查看操作"
        if self.catalog.swatches:
            hint = "拖动左侧调色盘移组    ·    拖动色块排序    ·    双击修改色名"
        elif not self.catalog.current and self.group == UNGROUPED:
            hint = "「未分组」是系统分组，可以建盘或移入调色盘，不能改名或解散"
        self.status.setText(text or hint)
        self.status.setToolTip(f"<qt>{escape(text)}</qt>")
        shade = "#ffb6a8" if error else "#99ddc1" if text and not self.pending else "#a6a8b5"
        themed_style(self.status, f"color: {shade};")

    def _lock_editor(self, locked: bool) -> None:
        for widget in (self.nav, self.heading, self.grid, self.overview, self.details, self.first, self.reload):
            widget.setEnabled(not locked)
        self.add.setEnabled(not locked and self.catalog.current is not None)
        self.multi.setEnabled(not locked and bool(self.catalog.swatches))
        self.export.setEnabled(not locked and bool(self.catalog.swatches))
        self.undo.setVisible(not locked and self._removed is not None)
        self.first.setVisible(not locked)

    def _edit(self, mode: str) -> None:
        if self.pending or self.editor.mode or not self.export_panel.isHidden():
            return
        group = self.group
        if mode in ("rename-group", "dissolve") and group == UNGROUPED:
            return
        current = self.catalog.current
        form = self.editor
        form.confirm.setEnabled(True)
        if mode == "new-group":
            form.begin(mode, "新建组", accept="创建")
        elif mode == "rename-group":
            form.begin(mode, "分组名称", name=group)
        elif mode == "dissolve":
            form.begin(mode, f"解散「{group}」并将组内所有盘移到「未分组」？", accept="解散", danger=True)
        elif mode == "new":
            form.begin(mode, "新建调色盘", group=group, groups=self.catalog.groups, accept="创建")
        elif not current:
            return
        elif mode == "rename":
            form.begin(mode, "调色盘名称", name=current.name)
        elif mode == "move":
            form.begin(mode, "移动到分组", group=group, groups=self.catalog.groups, accept="移动")
            self._move_destination_changed(group)
        elif mode == "delete":
            form.begin(mode, f"删除「{current.name}」和盘中 {current.count} 个颜色？此操作无法撤销。",
                       accept="删除调色盘", danger=True)
        elif mode == "add":
            form.begin(mode, "添加颜色", accept="添加")
        elif mode == "color" and (swatch := self._selected()):
            form.begin(mode, swatch.hex, name=swatch.name)
        else:
            return
        self._lock_editor(True)
        self.details.hide()
        if mode == "add":
            self._notice("输入六位 HEX 或点击色块选色")
        elif mode == "move" and len(self.catalog.groups) == 1:
            self._notice("目前只有「未分组」，请先新建分组。")
        elif mode in ("delete", "dissolve", "move"):
            self._notice("Esc 取消")
        else:
            self._notice("回车确认    ·    Esc 取消")

    def _move_destination_changed(self, group: str) -> None:
        if self.editor.mode == "move":
            self.editor.confirm.setEnabled(group in self.catalog.groups and group != self.group)

    def _cancel(self) -> None:
        mode = self.editor.mode
        self.editor.finish()
        self.editor.confirm.setEnabled(True)
        self.export_panel.hide()
        self._destination = None
        self._existing = None
        self._selection()
        self._lock_editor(False)
        self._notice()
        if mode in ("color", "add") and self.grid.isVisible():
            self.grid.setFocus()
        else:
            self.tree.setFocus()

    def _submit(self) -> None:
        if self.pending:
            return
        form, service = self.editor, self.service
        mode = form.mode
        name = form.name.text()
        current = self.catalog.current
        key = current.id if current else None
        group = form.groups.currentText()
        if mode == "overwrite" and self._destination and self._existing:
            self._write_file(self._destination, existing=self._existing)
        elif mode == "new-group":
            self._start(mode, partial(service.create_group, name, key))
        elif mode == "rename-group":
            self._start(mode, partial(service.rename_group, self.group, name, key,
                                      expected_id=self.catalog.group_id(self.group)))
        elif mode == "dissolve":
            self._start(mode, partial(service.dissolve_group, self.group, key, confirmed=True,
                                      expected_id=self.catalog.group_id(self.group)))
        elif mode == "new":
            self._target_work(mode, partial(service.create_palette, NewPalette(name, group),
                                           expected_group_id=self.catalog.group_id(group)))
        elif current:
            if mode == "rename":
                self._start(mode, partial(service.update_palette, current, NewPalette(name, self.group)))
            elif mode == "move":
                self._move_palette(current.id, group)
            elif mode == "delete":
                self._start(mode, partial(service.delete_palette, current, confirmed=True))
            elif mode == "add":
                self._start(mode, partial(service.add_color, current, form.value.text(), name))
            elif mode == "color" and (swatch := self._selected()):
                self._start(mode, partial(service.rename_color, current, swatch.id, name))

    def _target_work(self, mode: str, work: Callable[[], PaletteCatalog]) -> None:
        self._start(mode, partial(_remember, self.library, self.session, work))

    def _set_target(self) -> None:
        if current := self.catalog.current:
            self._target_work("target", partial(self.service.catalog, current.id))

    def _copy(self) -> None:
        if swatch := self._selected():
            QApplication.clipboard().setText(swatch.hex)
            self._notice(f"已复制 {swatch.hex}")

    def _step(self, delta: int) -> None:
        if swatch := self._selected():
            self._move(swatch.id, self.grid.currentRow() + delta)

    def _move(self, key: UUID, position: int) -> None:
        if current := self.catalog.current:
            self._start("sort", partial(self.service.move_color, current, key, position))

    def _remove(self) -> None:
        swatch = self._selected()
        if swatch and self.catalog.current:
            self._start("remove", partial(self.service.remove_color, self.catalog.current, swatch.id))

    def _restore(self) -> None:
        if self._removed and self.catalog.current and self.undo.isVisible() and self.preview.isHidden():
            self._start("undo", partial(self.service.restore_color, self.catalog.current,
                                        self._removed, self._removed.position))

    def _source(self) -> None:
        swatch = self._selected()
        if swatch and swatch.asset_id and not swatch.source_trashed:
            self._start("source", partial(AssetService(self.library).get_asset, swatch.asset_id))

    def _find_colors(self) -> None:
        if self.range_dialog is not None or self.pending or not self.catalog.swatches:
            return
        dialog = self.range_dialog = ColorRangesDialog(self, swatches=self.catalog.swatches)
        dialog.finished.connect(self._end_colors)
        dialog.open()

    def _end_colors(self, result: int) -> None:
        dialog, self.range_dialog = self.range_dialog, None
        if dialog is None:
            return
        dialog.deleteLater()
        if result == QDialog.DialogCode.Accepted and not self._closing:
            self.search_ranges = dialog.ranges
            self._closing = True
            self.page.setEnabled(False)
            self._finish_close()

    def _show_export(self) -> None:
        if not self.catalog.swatches or not self.catalog.current:
            return
        self.ribbon.colors = self.catalog.swatches
        self.ribbon.update()
        self._fit_export_info()
        self.details.hide()
        self.export_panel.show()
        self._lock_editor(True)
        self._notice("在 CSP 中选择「载入色板」，在 Photoshop 中选择「导入色板」。")

    def _fit_export_info(self) -> None:
        if current := self.catalog.current:
            filename = aco_filename(current.name)
            title = f"{current.count} 色    ·    RGB    ·    按当前顺序"
            if self.width() >= 960:
                title += "    ·    " + self.export_info.fontMetrics().elidedText(
                    filename, Qt.TextElideMode.ElideMiddle, self.width() - 820,
                )
            self.export_info.setText(title)
            self.export_info.setToolTip(f"<qt>{escape(filename)}</qt>")

    def _choose_file(self) -> None:
        if self.catalog.current:
            path, _ = QFileDialog.getSaveFileName(
                self, "导出调色盘", aco_filename(self.catalog.current.name), "Adobe 色板 (*.aco)",
                options=QFileDialog.Option.DontConfirmOverwrite,
            )
            if path:
                self._write_file(Path(path))

    def _write_file(self, path: Path, *, existing: AcoExistsError | None = None) -> None:
        if self.catalog.current:
            self._destination = path
            self._start("export", partial(_export, self.library, self.catalog.current, path, existing))

    def _start(self, action: str, work: Callable[[], object]) -> None:
        if self.pending:
            return
        self.pending = action
        self.page.setEnabled(False)
        message = {"source": "正在查找来源…", "export": "正在导出…", "browse": "正在读取…",
                   "refresh": "正在刷新…"}
        self._notice(message.get(action, "正在保存…"))
        self.requested.emit(work)

    def finished_work(self, result: object, error: str) -> None:
        action, self.pending = self.pending, ""
        deferred, self._after_browse = self._after_browse, None
        self.page.setEnabled(True)
        if self._closing:
            QTimer.singleShot(0, self, self.reject)
        if error:
            if action == "browse":
                self._display(self.catalog)
            if action == "export":
                self._existing = None
                self.editor.finish()
                self._show_export()
            self._notice(error, error=True)
            return
        if action == "source":
            if isinstance(result, Asset) and not self._closing:
                self.stack.setCurrentWidget(self.preview)
                self.preview.show_assets((result,))
                self._notice()
            else:
                self._notice("原图已不可用，颜色仍保留在盘中。", error=True)
            return
        if action == "export":
            if isinstance(result, AcoExistsError) and self._destination:
                self._existing = result
                self.export_panel.hide()
                name = self._destination.name
                if not self._destination.suffix:
                    name += ".aco"
                self.editor.begin("overwrite", f"同名文件已存在，确认替换「{name}」？",
                                  accept="确认替换", danger=True)
                self._notice("替换后无法撤销。", error=True)
            elif isinstance(result, Path):
                self._cancel()
                self._notice(f"已导出 {len(self.catalog.swatches)} 色    ·    {result.name}")
                self.status.setToolTip(f"<qt>{escape(str(result))}</qt>")
            return
        warning = ""
        if isinstance(result, _TargetResult):
            if not result.remembered:
                warning = "本机未能记住目标盘"
            result = result.catalog
            self.target_id = result.current.id
        if not isinstance(result, PaletteCatalog):
            self._notice("无法读取调色盘，请刷新。", error=True)
            return
        if action not in ("browse", "refresh"):
            self.modified = True
        previous = self._selected()
        selected = previous.id if previous else None
        if action == "new-group" or (action == "rename-group" and not self.catalog.current):
            self.group = palette_name(self.editor.name.text())
            result = replace(result, current=None, swatches=())
        elif (action == "delete" or (action == "dissolve" and not self.catalog.current)
              or (action == "refresh" and not self.catalog.current and self.catalog.targets)):
            if action == "dissolve":
                self.group = UNGROUPED
            result = replace(result, current=None, swatches=())
        elif action == "remove" and previous:
            self._removed = previous
            if result.swatches:
                selected = result.swatches[min(previous.position, len(result.swatches) - 1)].id
        elif action == "undo" and self._removed:
            selected = self._removed.id
            self._removed = None
        elif action == "add":
            selected = result.swatches[-1].id
        if action not in ("browse", "refresh", "sort", "add", "color", "remove", "undo"):
            self.search.clear()
        self.editor.finish()
        self._display(result, selected)
        messages = {
            "new-group": "已建组，可以在组内新建调色盘", "rename-group": "已重命名分组",
            "dissolve": "已解散分组，调色盘已移到「未分组」", "new": "已建盘并设为收藏目标",
            "target": "已设为收藏目标", "rename": "已重命名调色盘", "move": "已移动调色盘",
            "delete": "已删除调色盘", "add": "已添加颜色", "color": "已保存色名",
            "sort": "已保存新顺序", "remove": "已移除颜色", "undo": "已恢复颜色和原来顺序",
        }
        if action in messages:
            if action == "move":
                group = self.status.fontMetrics().elidedText(self.group, Qt.TextElideMode.ElideMiddle, 270)
                messages[action] = f"已移动到「{group}」"
            self._notice(" · ".join(filter(None, (messages[action], warning))), error=bool(warning))
        if action == "browse" and not result.current:
            self._notice("调色盘已不存在，请重新选择。", error=True)
        elif deferred and result.current and deferred[0] == result.current.id:
            self._tree_command(deferred[1], deferred[2])
        if action in ("sort", "add", "color", "remove", "undo"):
            self.grid.setFocus()
        elif action != "browse" or not deferred:
            self.tree.setFocus()

    def reject(self) -> None:
        if self.range_dialog is not None:
            self.range_dialog.reject()
        if not self._closing:
            if not self.preview.isHidden():
                self.preview.reject()
                return
            if self.editor.mode or not self.export_panel.isHidden():
                if not self.pending:
                    self._cancel()
                return
        self._closing = True
        self.search_ranges = ()
        if not self.pending:
            self._finish_close()

    def _finish_close(self) -> None:
        self.preview.reject()
        if self.preview.tasks.pool.activeThreadCount():
            QTimer.singleShot(30, self, self._finish_close)
            return
        if self.search_ranges:
            self.accept()
        else:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closing = True
        self.reject()
        if self.isVisible():
            event.ignore()
        else:
            event.accept()
