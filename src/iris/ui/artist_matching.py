"""Review local attribution evidence before adding any artist links."""

from collections import Counter
from functools import partial
from html import escape
from uuid import UUID

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSignalBlocker, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLineEdit,
    QPushButton, QTableView, QVBoxLayout, QWidget,
)

from iris.domain.library import Library
from iris.services.artist_matching import ArtistMatch, MatchReview, link_matches, review_matches
from iris.services.artists import Artist, ArtistService
from iris.services.images import ImageService
from iris.ui.palette_controls import label
from iris.ui.tasks import Tasks, pixmap
from iris.ui.theme import themed_style

_LABELS = {
    "suggested": "可关联", "conflict": "有冲突", "linked": "已关联", "unmatched": "未匹配",
}
_STYLE = """
QTableView { background: #1e1f25; border: 1px solid #34353e; border-radius: 7px;
             selection-background-color: #38334c; selection-color: #f2ecff; }
QTableView::item { padding: 0 6px; border-bottom: 1px solid #2c2d35; }
QTableView::item:hover { background: #2c2d36; }
QTableView::indicator { width: 16px; height: 16px; }
QTableView::indicator:unchecked { border: 1px solid #928aa8; border-radius: 4px; }
QHeaderView::section { background: #282930; border: none; color: #babac7; padding: 9px; }
QComboBox { background: #24252c; padding: 7px 10px; border: 1px solid #42434f; border-radius: 6px; }
"""


class _ReviewModel(QAbstractTableModel):
    changed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.rows: tuple[ArtistMatch, ...] = ()
        self.available: set[UUID] = set()
        self.checked: set[UUID] = set()

    def show_rows(self, rows: tuple[ArtistMatch, ...]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.available = {r.work.id for r in rows if r.status == "suggested"}
        # Never submit a hidden row when a user narrows the review.
        self.checked.intersection_update(self.available)
        self.endResetModel()
        self.changed.emit()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else 4

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = 0) -> object:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return ("作品", "画师", "状态", "匹配依据")[section]
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        flags = super().flags(index)
        if index.isValid() and index.column() == 0 and self.rows[index.row()].status == "suggested":
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def data(self, index: QModelIndex, role: int = 0) -> object:
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return (row.work.name, row.name or "—", _LABELS[row.status], row.reason)[column]
        if role == Qt.ItemDataRole.CheckStateRole and column == 0 and row.status == "suggested":
            return Qt.CheckState.Checked if row.work.id in self.checked else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ForegroundRole and column == 2:
            return QColor({"suggested": "#94d9bb", "conflict": "#ffc49f"}.get(row.status, "#a6a8b5"))
        if role == Qt.ItemDataRole.ToolTipRole:
            details = (row.work.name, row.name, row.reason, row.work.source_url)
            return "<qt>" + "<br>".join(escape(t) for t in details if t) + "</qt>"
        return None

    def setData(self, index: QModelIndex, value: object, role: int = 0) -> bool:
        if role != Qt.ItemDataRole.CheckStateRole or not self.flags(index) & Qt.ItemFlag.ItemIsUserCheckable:
            return False
        uid = self.rows[index.row()].work.id
        if value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value):
            self.checked.add(uid)
        else:
            self.checked.discard(uid)
        self.dataChanged.emit(index, index, [role])
        self.changed.emit()
        return True

    def toggle_all(self) -> None:
        self.checked = set() if self.checked == self.available else self.available.copy()
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0))
        self.changed.emit()


class ArtistMatchingDialog(QDialog):
    def __init__(
        self, library: Library, service: ArtistService, selection: tuple[UUID, ...],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.library, self.service = library, service
        self.artists: tuple[Artist, ...] = ()
        self.linked_count = 0
        self.review = MatchReview(library.id, ())
        self.tasks, self.thumbs = Tasks(self), Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.thumbs.finished.connect(self._thumbnail, Qt.ConnectionType.QueuedConnection)
        self._current: UUID | None = None
        self.busy = False
        self._closing = False
        self.setWindowTitle("按来源关联作品")
        themed_style(self, _STYLE)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        screen = self.screen().availableGeometry()
        self.resize(min(930, screen.width() - 36), min(630, screen.height() - 72))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(label("按来源关联作品", "editTitle"))
        help_text = label("按已保存的 X 账号、Pixiv 用户编号或收录的原帖核对。只添加勾选的关联，保留原署名和来源。", "muted")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        tools = QHBoxLayout()
        self.scope = QComboBox()
        self.scope.setAccessibleName("作品范围")
        if selection:
            self.scope.addItem(f"主窗口所选 · {len(selection)}", selection)
        self.scope.addItem("当前素材库", None)
        self.scope.currentIndexChanged.connect(self._scan)
        tools.addWidget(self.scope)
        self.state = QComboBox()
        self.state.setAccessibleName("匹配状态")
        self.state.currentIndexChanged.connect(self._filter)
        tools.addWidget(self.state)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("搜索文件名、画师或网址")
        self.search.textChanged.connect(self._filter)
        tools.addWidget(self.search, 1)
        self.rescan = QPushButton("重新扫描")
        self.rescan.clicked.connect(self._scan)
        tools.addWidget(self.rescan)
        layout.addLayout(tools)

        self.model = _ReviewModel(self)
        self.table = QTableView()
        self.table.setAccessibleName("待核对作品")
        self.table.setModel(self.model)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(2, 84)
        self.table.selectionModel().currentChanged.connect(self._inspect)
        layout.addWidget(self.table, 1)

        preview = QHBoxLayout()
        self.image = label("", "suggestImage")
        self.image.setFixedSize(88, 76)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview.addWidget(self.image)
        details = QVBoxLayout()
        self.caption = label("", "detailTitle", elide=True)
        self.reason = label("", "detailAccent", elide=True)
        self.source = label("", "muted", elide=True)
        self.source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        for widget in (self.caption, self.reason, self.source):
            details.addWidget(widget)
        preview.addLayout(details, 1)
        layout.addLayout(preview)
        footer = QHBoxLayout()
        self.toggle = QPushButton()
        self.toggle.clicked.connect(self.model.toggle_all)
        footer.addWidget(self.toggle)
        self.status = label("", "muted", elide=True)
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.apply = QPushButton()
        self.apply.setObjectName("primary")
        self.apply.clicked.connect(self._commit)
        footer.addWidget(self.apply)
        layout.addLayout(footer)
        self.model.changed.connect(self._buttons)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        self._scan()

    def _buttons(self) -> None:
        for w in (self.table, self.search, self.state, self.scope, self.rescan):
            w.setEnabled(not self.busy)
        self.apply.setText(f"确认关联 · {len(self.model.checked)}")
        self.apply.setEnabled(not self.busy and bool(self.model.checked))
        self.toggle.setEnabled(not self.busy and bool(self.model.available))
        self.toggle.setText("取消全选" if self.model.checked and self.model.checked == self.model.available
                            else "全选可关联项")

    def _scan(self) -> None:
        self.busy = True
        self.status.setText("正在核对本库作品…")
        self.review = MatchReview(self.library.id, ())
        self.model.show_rows(())
        self._inspect(QModelIndex())
        self.tasks.start("scan", partial(review_matches, self.library, self.service, self.scope.currentData()))

    def _commit(self) -> None:
        if self.busy or not self.model.checked:
            return
        self.busy = True
        self._buttons()
        self.status.setText("正在复核并保存…")
        self.tasks.start("commit", partial(
            link_matches, self.library, self.service, self.review, frozenset(self.model.checked),
        ))

    @Slot(object, object, str)
    def _finished(self, key: str, result: object, error: str) -> None:
        self.busy = False
        self._buttons()
        if error:
            self.status.setText(error)
            return
        if key == "commit":
            self.artists = result
            self.linked_count = len(self.model.checked)
            self._finish(True)
            return
        self.review = result
        counts = Counter(row.status for row in self.review.rows)
        with QSignalBlocker(self.state):
            self.state.clear()
            self.state.addItem(f"全部 · {len(self.review.rows)}", "")
            for key, title in _LABELS.items():
                self.state.addItem(f"{title} · {counts[key]}", key)
            self.state.setCurrentIndex(1 if counts["suggested"] else 0)
        self._filter()

    def _filter(self) -> None:
        state, text = self.state.currentData(), self.search.text().strip().casefold()
        rows = tuple(
            row for row in self.review.rows
            if (not state or state == row.status) and (
                not text or any(text in value.casefold() for value in (
                    row.work.name, row.work.source_url, row.name, row.reason,
                ))
            )
        )
        self.model.show_rows(rows)
        self.status.setText(f"显示 {len(rows)} 项 · 仅关联当前可见的勾选项" if rows else "没有符合条件的作品")
        if rows:
            self.table.setCurrentIndex(self.model.index(0, 0))
        else:
            self._inspect(QModelIndex())

    def _inspect(self, index: QModelIndex) -> None:
        self.thumbs.pool.clear()
        self.image.clear()
        self._current = None
        for item in (self.caption, self.reason, self.source):
            item.clear()
            item.setToolTip("")
        if not index.isValid():
            return
        row = self.model.rows[index.row()]
        self._current = row.work.id
        self.caption.setText(row.work.name)
        self.reason.setText("  ·  ".join(t for t in (row.name, row.reason) if t))
        self.source.setText(row.work.source_url or "未填写来源，可在素材详情中补充")
        for item in (self.caption, self.reason, self.source):
            item.setToolTip(escape(item.text()))
        self.thumbs.start(self._current, partial(ImageService(self.library).thumbnail, self._current))

    @Slot(object, object, str)
    def _thumbnail(self, uid: UUID, result: object, error: str) -> None:
        if uid == self._current:
            if error:
                self.image.setText("暂无预览")
            else:
                self.image.setPixmap(pixmap(result).scaled(
                    self.image.size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ))

    def reject(self) -> None:
        if not self.busy and not self._closing:
            self._finish(False)

    def _finish(self, saved: bool) -> None:
        # Keep the worker signal targets alive until all active reads have finished.
        self._closing = True
        self.setEnabled(False)
        self.thumbs.pool.clear()
        if self.thumbs.pool.activeThreadCount() or self.tasks.pool.activeThreadCount():
            QTimer.singleShot(20, self, partial(self._finish, saved))
        elif saved:
            super().accept()
        else:
            super().reject()
