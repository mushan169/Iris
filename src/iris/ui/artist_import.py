"""Offline folder preview with explicit, filterable profile selection."""

from collections import Counter
from functools import partial
from html import escape
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import (
    QAbstractTableModel, QModelIndex, QSignalBlocker, QSize, Qt, Signal, Slot,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLineEdit, QPushButton, QStackedWidget, QTableView, QVBoxLayout, QWidget,
)

from iris.domain.library import Library
from iris.services.artist_import import ImportPreview, ImportRow, apply_import, preview_import
from iris.services.artists import ArtistService
from iris.ui.palette_controls import label
from iris.ui.tasks import Tasks, pixmap
from iris.ui.theme import themed_style

_STYLE = """
QDialog#artistImport QPushButton { padding: 0 11px; }
QDialog#artistImport QComboBox { min-height: 30px; background: #24252d; padding: 0 8px;
    border-radius: 6px; border: 1px solid #40424c; }
QTableView#profilePreview { background: #1d1e24; border: 1px solid #32333d; border-radius: 8px;
    selection-background-color: #383349; selection-color: #eeeaff; outline: none; }
QTableView#profilePreview::item { border-bottom: 1px solid #2b2c34; padding: 0 5px; }
QTableView#profilePreview QHeaderView::section { color: #a8a9bb; background: #24252d;
    border: none; padding: 7px 6px; font-size: 12px; }
QTableView#profilePreview::indicator { width: 16px; height: 16px; }
QTableView#profilePreview::indicator:unchecked { border: 1px solid #87839c; border-radius: 4px; }
QLabel#folderHint { color: #bbb5ce; line-height: 1.5; padding: 18px; background: #202128;
    border: 1px dashed #474450; border-radius: 10px; }
"""

_ROLE = Qt.ItemDataRole
_HEADERS = ("画师", "X 账号", "分类", "处理方式", "主页与作品原帖")


def _icon(row: ImportRow) -> QIcon:
    canvas = QPixmap(64, 64)
    canvas.fill(Qt.GlobalColor.transparent)
    with QPainter(canvas) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        circle = QPainterPath()
        circle.addEllipse(0, 0, 64, 64)
        painter.setClipPath(circle)
        if row.preview:
            image = pixmap(row.preview).scaled(
                64, 64, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation,
            )
            painter.drawPixmap((64 - image.width()) // 2, (64 - image.height()) // 2, image)
        else:
            painter.fillRect(canvas.rect(), QColor("#3e3b51"))
            font = painter.font()
            font.setPixelSize(27)
            painter.setFont(font)
            painter.setPen(QColor("#ddd4fc"))
            painter.drawText(canvas.rect(), Qt.AlignmentFlag.AlignCenter, row.name[:1].upper())
    return QIcon(canvas)


class _Rows(QAbstractTableModel):
    changed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.rows: tuple[ImportRow, ...] = ()
        self.visible: list[int] = []
        self.checked: set[int] = set()
        self.icons: dict[int, QIcon] = {}

    def update_filter(self, word: str, category: str, action: str, with_avatar: bool) -> None:
        self.beginResetModel()
        self.visible = [
            i for i, row in enumerate(self.rows)
            if (not category or row.category == category) and (not action or row.action == action)
            and (not with_avatar or row.preview is not None)
            and (not word or any(word in s.casefold() for s in (
                row.name, row.handle, *(row.artist.urls if row.artist else ()),
            )))
        ]
        self.endResetModel()
        self.changed.emit()

    def check_visible(self, *, clear: bool = False) -> None:
        if clear:
            self.checked.clear()
        else:
            self.checked.update(i for i in self.visible if self.rows[i].selectable)
        if self.visible:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.visible) - 1, 0), [_ROLE.CheckStateRole])
        self.changed.emit()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.visible)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(_HEADERS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = _ROLE.DisplayRole):
        if role == _ROLE.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return _HEADERS[section]
        return None

    def flags(self, index: QModelIndex):
        flags = super().flags(index)
        if index.isValid() and not index.column() and self.rows[self.visible[index.row()]].selectable:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def setData(self, index: QModelIndex, value, role: int = _ROLE.EditRole) -> bool:
        if role != _ROLE.CheckStateRole or not index.isValid() or index.column():
            return False
        key = self.visible[index.row()]
        if not self.rows[key].selectable:
            return False
        if value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value):
            self.checked.add(key)
        else:
            self.checked.discard(key)
        self.dataChanged.emit(index, index, [role])
        self.changed.emit()
        return True

    def data(self, index: QModelIndex, role: int = _ROLE.DisplayRole):
        if not index.isValid():
            return None
        key = self.visible[index.row()]
        row = self.rows[key]
        artist = row.artist
        col = index.column()
        if role == _ROLE.CheckStateRole and not col and row.selectable:
            return Qt.CheckState.Checked if key in self.checked else Qt.CheckState.Unchecked
        if role == _ROLE.DecorationRole and not col:
            if key not in self.icons:
                self.icons[key] = _icon(row)
            return self.icons[key]
        if role == _ROLE.ForegroundRole and col == 3:
            colors = {"新增": "#99d7c1", "补全": "#cbb7fe", "已存在": "#9695a3"}
            return QColor(colors.get(row.action, "#f1c18e"))
        if role == _ROLE.ToolTipRole:
            fields = [row.name, row.reason, *(artist.urls + artist.work_urls if artist else ())]
            return escape("\n".join(filter(None, fields)))
        if role == _ROLE.DisplayRole:
            summary = f"{len(artist.urls)} 个主页  ·  {len(artist.work_urls)} 条原帖" if artist else "—"
            return (row.name, f"@{row.handle}" if row.handle else "—", row.category, row.action, summary)[col]
        return None


class ArtistImportDialog(QDialog):
    def __init__(self, library: Library, service: ArtistService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("artistImport")
        themed_style(self, _STYLE)
        self.setWindowTitle("导入画师资料")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        screen = self.screen().availableGeometry()
        self.resize(min(940, screen.width() - 40), min(640, screen.height() - 72))
        self.library = library
        self.service = service
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.busy = False
        self.plan: ImportPreview | None = None
        self.imported_ids: tuple[UUID, ...] = ()
        self.total = 0
        self.model = _Rows(self)
        self.model.changed.connect(self._summary)
        body = QVBoxLayout(self)
        body.setContentsMargins(20, 18, 20, 16)
        body.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label("导入画师资料", "detailTitle"))
        self.path = label("从本机选择资料夹", "muted", elide=True)
        top.addWidget(self.path, 1)
        self.choose = QPushButton("选择资料夹…")
        self.choose.clicked.connect(self._choose)
        top.addWidget(self.choose)
        body.addLayout(top)
        self.stack = QStackedWidget()
        hint = label("选择整理好的画师资料夹，先预览，再勾选导入。\n\n"
                     "可读取画师资料_含头像.json、画师资料.json 或 index.json。\n"
                     "只复制本地头像，不下载图片。已有署名、头像和作品关联会保留。", "folderHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        self.stack.addWidget(hint)
        review = QWidget()
        layout = QVBoxLayout(review)
        layout.setContentsMargins(0, 0, 0, 0)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setObjectName("keywords")
        self.search.setPlaceholderText("搜索署名、账号或主页")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        filters.addWidget(self.search, 1)
        self.category = QComboBox()
        self.action = QComboBox()
        for combo, name in ((self.category, "画师分类"), (self.action, "处理方式")):
            combo.setAccessibleName(name)
            combo.setMaximumWidth(180)
            combo.currentIndexChanged.connect(self._filter)
            filters.addWidget(combo)
        self.with_avatar = QCheckBox("仅看有新头像")
        self.with_avatar.toggled.connect(self._filter)
        filters.addWidget(self.with_avatar)
        layout.addLayout(filters)
        self.table = QTableView()
        self.table.setObjectName("profilePreview")
        self.table.setAccessibleName("导入画师预览")
        self.table.setModel(self.model)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setIconSize(QSize(32, 32))
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(48)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setMinimumSectionSize(90)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in enumerate((156, 114, 94, 158), start=1):
            self.table.setColumnWidth(col, width)
        self.table.selectionModel().currentRowChanged.connect(self._detail)
        layout.addWidget(self.table, 1)
        self.detail = label("", "muted", elide=True)
        layout.addWidget(self.detail)
        tools = QHBoxLayout()
        self.select_visible = QPushButton("勾选筛选结果")
        self.select_visible.clicked.connect(lambda: self.model.check_visible())
        self.clear = QPushButton("清空勾选")
        self.clear.clicked.connect(lambda: self.model.check_visible(clear=True))
        tools.addWidget(self.select_visible)
        tools.addWidget(self.clear)
        self.summary = label("", "muted", elide=True)
        tools.addWidget(self.summary, 1)
        layout.addLayout(tools)
        self.stack.addWidget(review)
        body.addWidget(self.stack, 1)
        actions = QHBoxLayout()
        self.status = label("", "detailAccent", elide=True)
        self.status.setWordWrap(True)
        actions.addWidget(self.status, 1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.apply = QPushButton("导入所选")
        self.apply.setObjectName("primary")
        self.apply.setEnabled(False)
        self.apply.clicked.connect(self._apply)
        actions.addWidget(self.apply)
        body.addLayout(actions)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)

    def _choose(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择画师资料夹")
        if folder:
            self.open_folder(Path(folder))

    def open_folder(self, folder: Path) -> None:
        if self.busy:
            return
        # A failed replacement must never leave the previous batch actionable.
        self.plan = None
        self.stack.setCurrentIndex(0)
        self.path.setText(folder.name)
        self.path.setToolTip(escape(str(folder)))
        self.model.rows = ()
        self.model.checked.clear()
        self.model.icons.clear()
        self.model.update_filter("", "", "", False)
        self._set_busy("正在核对账号、主页和本地头像…")
        service, library = self.service, self.library
        self.tasks.start("preview", lambda: preview_import(folder, service.snapshot(library)))

    def _set_busy(self, message: str) -> None:
        self.busy = bool(message)
        self.status.setText(message)
        self.setEnabled(not self.busy)

    @Slot(object, object, str)
    def _finished(self, key: str, result: object, error: str) -> None:
        self._set_busy("")
        if error:
            self.status.setText(error)
            return
        if key == "apply":
            self.imported_ids = result
            self.total = len(self.imported_ids)
            self.accept()
            return
        self.plan = result
        self.path.setText(self.plan.manifest.name)
        self.path.setToolTip(escape(str(self.plan.manifest)))
        self.model.rows = self.plan.rows
        for combo, choices, title in (
            (self.category, Counter(row.category for row in self.plan.rows), "全部分类"),
            (self.action, Counter(row.action for row in self.plan.rows), "全部操作"),
        ):
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem(title, "")
                for name, count in choices.items():
                    combo.addItem(f"{name}  {count}", name)
        self.search.clear()
        self.with_avatar.setChecked(False)
        self.stack.setCurrentIndex(1)
        self._filter()
        self.status.setText("仅导入资料和本地头像，作品需另行核对关联。")

    def _filter(self) -> None:
        word = self.search.text().strip().casefold().removeprefix("@")
        self.model.update_filter(word, self.category.currentData(), self.action.currentData(),
                                 self.with_avatar.isChecked())
        if self.model.visible:
            self.table.setCurrentIndex(self.model.index(0, 0))
        else:
            self.detail.setText("没有匹配的画师。")

    def _detail(self, current: QModelIndex) -> None:
        if current.isValid():
            row = self.model.rows[self.model.visible[current.row()]]
            urls = "  ·  ".join(row.artist.urls) if row.artist else ""
            avatar = "有本地头像" if row.preview else "保留原头像" if row.artist and row.artist.avatar else "默认头像"
            message = "    ".join(filter(None, (row.reason, avatar, urls)))
            self.detail.setText(message)
            self.detail.setToolTip(escape(message))

    def _summary(self) -> None:
        selected = len(self.model.checked)
        hidden = len(self.model.checked.difference(self.model.visible))
        shown = len(self.model.visible)
        note = f"（含筛选外 {hidden} 位）" if hidden else ""
        self.summary.setText(f"显示 {shown} / {len(self.model.rows)}    已勾选 {selected} 位{note}")
        self.apply.setText(f"导入所选  {selected}" if selected else "导入所选")
        self.apply.setEnabled(bool(selected))
        self.clear.setEnabled(bool(selected))
        self.select_visible.setEnabled(any(self.model.rows[i].selectable for i in self.model.visible))

    def _apply(self) -> None:
        if self.busy or not self.plan or not self.model.checked:
            return
        self._set_busy("正在保存勾选的画师资料和头像…")
        self.tasks.start("apply", partial(apply_import, self.library, self.service, self.plan,
                                          tuple(sorted(self.model.checked))))

    def reject(self) -> None:
        if not self.busy:
            super().reject()
