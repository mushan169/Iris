"""A batch waits for decisions on the worker, never in the GUI event loop."""

from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from threading import Event
from uuid import UUID

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QRadioButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from iris.domain.assets import Asset, ImageInfo
from iris.domain.library import Library
from iris.services import FolderService, ImageService, Raster
from iris.services.imports import DuplicateChoice, DuplicateMatch
from iris.ui.tasks import pixmap
from iris.ui.theme import themed_style


@dataclass(slots=True)
class Conflict:
    existing: Asset
    incoming: str
    preview: Raster
    location: str
    target: str
    can_move: bool
    ready: Event = field(default_factory=Event)
    choice: DuplicateChoice = "cancel"
    repeat: bool = False


class ImportDecisions:
    """One worker batch. Never reuse a normal decision for a trashed entry."""

    def __init__(self, library: Library, stop: Event, notify: Callable[[Conflict], None]) -> None:
        self.library = library
        self.stop = stop
        self.notify = notify
        self.repeated: dict[tuple[bool, bool], DuplicateChoice] = {}

    def __call__(self, match: DuplicateMatch) -> DuplicateChoice:
        asset, target, links = match.asset, match.target, match.memberships
        trashed = asset.deleted_at is not None
        folders = FolderService(self.library)
        can_move = match.origin is not None
        scope = (trashed, can_move)
        if scope in self.repeated:
            return self.repeated[scope]
        paths: dict[UUID, str] = {}
        for folder in folders.list_folders():
            parent = paths.get(folder.parent_id, "")
            paths[folder.id] = f"{parent} / {folder.name}" if parent else folder.name
        location = "、".join(sorted(paths.get(key, "原文件夹已失效") for key in links))
        request = Conflict(
            asset, match.incoming, ImageService(self.library, trashed=trashed).comparison(asset.id, edge=640),
            location or "未归类", paths.get(target, "目标已失效") if target else "全部素材", can_move,
        )
        self.notify(request)
        while not request.ready.wait(0.1):
            if self.stop.is_set():
                return "cancel"
        if request.repeat:
            self.repeated[scope] = request.choice
        return request.choice


class _Photo(QLabel):
    def __init__(self, image: QPixmap) -> None:
        super().__init__()
        self.original = image
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumHeight(98)
        self.setStyleSheet("background: #101115; border-radius: 8px;")

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        scaled = self.original.scaled(
            event.size() * self.devicePixelRatioF(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(self.devicePixelRatioF())
        self.setPixmap(scaled)


def _card(photo: QPixmap, image: ImageInfo, title: str, name: str, folder: str) -> QWidget:
    panel = QWidget()
    column = QVBoxLayout(panel)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(6)
    badge = QLabel(title)
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    themed_style(badge, "color: #cfbfff; font-weight: 600;")
    column.addWidget(badge)
    column.addWidget(_Photo(photo), 1)
    size = image.byte_size / 1024
    weight = f"{size:.1f} KB" if size < 1024 else f"{size / 1024:.2f} MB"
    for i, text in enumerate((name, f"{image.width} × {image.height}    /    {weight}", folder)):
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 280))
        label.setToolTip(f"<qt>{escape(text)}</qt>")
        if i:
            label.setObjectName("muted")
        column.addWidget(label)
    return panel


class ImportConflictDialog(QDialog):
    def __init__(self, parent: QWidget, conflict: Conflict) -> None:
        super().__init__(parent)
        self.conflict = conflict
        self.setWindowTitle("重复添加提示")
        self.resize(min(820, parent.width() - 32), min(588, parent.height() - 36))
        themed_style(self, """
            QRadioButton, QCheckBox { spacing: 7px; }
            QRadioButton::indicator, QCheckBox::indicator {
                width: 14px; height: 14px; border: 1px solid #828392; border-radius: 8px;
            }
            QCheckBox::indicator { border-radius: 4px; }
            QRadioButton::indicator:checked, QCheckBox::indicator:checked {
                background: #c1acff; border: 2px solid #7561ad; width: 12px; height: 12px;
            }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        title = QLabel("发现内容相同的图片")
        title.setObjectName("editTitle")
        layout.addWidget(title)
        cards = QHBoxLayout()
        cards.setSpacing(18)
        # SHA-256 and the original have both been verified. Identical bytes
        # need only one preview decode, even when the filenames differ.
        picture = pixmap(conflict.preview)
        trashed = bool(conflict.existing.deleted_at)
        image = conflict.existing.image
        cards.addWidget(_card(picture, image, "在回收站中" if trashed else "已存在",
                              image.name, conflict.location), 1)
        cards.addWidget(_card(picture, image, "新的文件", conflict.incoming, conflict.target), 1)
        layout.addLayout(cards, 1)
        rule = QLabel()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        options = QHBoxLayout()
        self.reuse = QRadioButton("从回收站恢复并导入" if trashed else "使用已存在文件导入")
        self.reuse.setChecked(True)
        self.both = QRadioButton("保留两者")
        self.keep_links = QCheckBox("保留原文件夹归类")
        self.keep_links.setVisible(conflict.can_move)
        self.reuse.toggled.connect(self.keep_links.setEnabled)
        options.addWidget(self.reuse)
        options.addSpacing(12)
        options.addWidget(self.both)
        options.addStretch()
        options.addWidget(self.keep_links)
        layout.addLayout(options)
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        self.summary.setWordWrap(True)
        self.both.toggled.connect(self._summary)
        self.keep_links.toggled.connect(self._summary)
        self._summary()
        layout.addWidget(self.summary)
        footer = QHBoxLayout()
        self.repeat = QCheckBox("本批次同类重复项都这样处理")
        footer.addWidget(self.repeat)
        footer.addStretch()
        cancel = QPushButton("取消导入")
        cancel.clicked.connect(self.reject)
        self.skip = QPushButton("跳过")
        self.skip.clicked.connect(lambda: self._choose("skip"))
        self.confirm = QPushButton("导入文件")
        self.confirm.setObjectName("primary")
        self.confirm.setDefault(True)
        self.confirm.clicked.connect(lambda: self._choose(self._choice()))
        for action in (cancel, self.skip, self.confirm):
            footer.addWidget(action)
        layout.addLayout(footer)

    def _choice(self) -> DuplicateChoice:
        if self.both.isChecked():
            return "copy"
        if self.conflict.can_move and not self.keep_links.isChecked():
            return "move"
        return "reuse"

    def _summary(self) -> None:
        if self._choice() == "copy":
            text = "新建独立副本，分别编辑和删除。原有素材及其归类保持不变。"
        elif self._choice() == "move":
            action = "恢复素材并移到" if self.conflict.existing.deleted_at else "将已有素材移到"
            text = action + "目标文件夹，保留原有标签、评分和备注。"
        elif self.conflict.existing.deleted_at:
            text = "恢复原有素材、信息和归类。指定了新文件夹时会追加归类。"
        else:
            text = "沿用已有素材和全部归类，不复制原图。指定了新文件夹时会追加归类。"
        self.summary.setText(text)

    def _choose(self, choice: DuplicateChoice) -> None:
        self.conflict.choice = choice
        self.conflict.repeat = self.repeat.isChecked()
        self.accept()
