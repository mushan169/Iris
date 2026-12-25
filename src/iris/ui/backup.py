"""Create, verify or restore a portable library without blocking the GUI."""

from collections.abc import Callable
from functools import partial
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
    QPushButton, QVBoxLayout, QWidget,
)

from iris.domain.library import Library
from iris.services.backup import BackupCancelled, BackupProgress, BackupReport, BackupService
from iris.ui.controls import button
from iris.ui.tasks import Tasks
from iris.ui.theme import themed_style


def _run(work: Callable[[], BackupReport]) -> BackupReport | None:
    try:
        return work()
    except BackupCancelled:
        return None


def _size(value: int) -> str:
    for unit, scale in (("GiB", 2**30), ("MiB", 2**20), ("KiB", 2**10)):
        if value >= scale:
            return f"{value / scale:,.1f} {unit}"
    return f"{value:,} B"


class BackupDialog(QDialog):
    progress = Signal(object)

    def __init__(self, parent: QWidget, library: Library | None, *, restore: bool = False) -> None:
        super().__init__(parent)
        self.library = library
        self.restore = restore
        self.open_root: Path | None = None
        self.report: BackupReport | None = None
        self._created: Path | None = None
        self._restored = False
        self.busy = False
        self._closing = False
        self._stop = Event()
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)

        self.setWindowTitle("校验或恢复备份" if restore else "备份当前素材库")
        self.setMinimumWidth(540)
        self.resize(600, 328)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(10)
        title = QLabel("从备份恢复素材库" if restore else "创建素材库备份")
        title.setObjectName("editTitle")
        layout.addWidget(title)
        description = QLabel(
            "可先单独校验备份。恢复会在新位置创建一份素材库，不会覆盖现有库。"
            if restore else "保留原图、回收站、标签、归类和参考板。建议将备份保存到另一块磁盘。"
        )
        description.setObjectName("muted")
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addSpacing(6)
        paths = QGridLayout()
        self.source = QLineEdit()
        self.destination = QLineEdit()
        self.source.setPlaceholderText("请选择要校验或恢复的备份目录")
        self.destination.setPlaceholderText("请选择独立的空目录，或输入新目录的完整路径")
        self.choose_source = button("选择", "folder")
        self.choose_destination = button("选择", "folder")
        for row, (label, field, choose) in enumerate((
            ("备份目录" if restore else "当前库", self.source, self.choose_source),
            ("恢复到" if restore else "备份到", self.destination, self.choose_destination),
        )):
            paths.addWidget(QLabel(label), row, 0)
            field.setAccessibleName(label)
            field.setObjectName("keywords")
            choose.setAccessibleName("选择目标目录" if row else "选择备份目录")
            choose.clicked.connect(partial(self._browse, field))
            paths.addWidget(field, row, 1, 1, 1 if restore or row else 2)
            paths.addWidget(choose, row, 2)
        if not restore:
            self.source.setReadOnly(True)
            self.source.setPlaceholderText("请先打开素材库")
            if library:
                self.source.setText(str(library.root))
            self.choose_source.hide()
        paths.setColumnStretch(1, 1)
        layout.addLayout(paths)
        layout.addStretch()

        panel = QWidget()
        panel.setObjectName("compareCard")
        card = QVBoxLayout(panel)
        card.setContentsMargins(14, 12, 14, 12)
        self.status = QLabel()
        self.detail = QLabel()
        self.detail.setObjectName("muted")
        for label in (self.status, self.detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            card.addWidget(label)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        card.addWidget(self.bar)
        layout.addWidget(panel)
        layout.addSpacing(6)

        actions = QHBoxLayout()
        self.verify = button("校验备份", "check")
        self.start = (
            button("恢复到新位置", "restore", "primary") if restore else button("开始备份", "plus", "primary")
        )
        self.open_button = button("打开恢复的素材库", "folder", "primary")
        self.cancel = QPushButton("取消任务")
        self.dismiss = QPushButton("关闭")
        self.verify.clicked.connect(partial(self._start, "verify"))
        self.start.clicked.connect(partial(self._start, "restore" if restore else "create"))
        self.open_button.clicked.connect(self._open)
        self.cancel.clicked.connect(self._cancel)
        self.dismiss.clicked.connect(self.reject)
        actions.addWidget(self.verify)
        actions.addStretch()
        for control in (self.dismiss, self.cancel, self.start, self.open_button):
            actions.addWidget(control)
        layout.addLayout(actions)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        self.source.textChanged.connect(self._reset)
        self.destination.textChanged.connect(self._reset)
        self._reset()
        (self.source if restore else self.destination).setFocus()

    def _browse(self, field: QLineEdit) -> None:
        title = "选择备份目录" if field is self.source else "选择独立的空目录"
        directory = QFileDialog.getExistingDirectory(
            self, title, options=QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontResolveSymlinks
        )
        if directory:
            field.setText(str(Path(directory)))

    def _reset(self) -> None:
        self._created = self.report = None
        self._restored = False
        self._message(
            "校验与恢复" if self.restore else "备份范围",
            "仅校验时无需填写恢复位置。恢复完成后可选择是否打开新库。"
            if self.restore else "保留素材库标识和用户数据。缩略图与检索向量可重新生成。",
        )
        self._controls()

    def _message(self, status: str, detail: str, color: str = "#d7cbff") -> None:
        themed_style(self.status, f"font-weight: 600; color: {color};")
        self.status.setText(status)
        self.detail.setText(detail)

    def _controls(self) -> None:
        for control in (self.source, self.destination, self.choose_source, self.choose_destination):
            control.setEnabled(not self.busy)
        ready = bool(self.source.text().strip()) and not self.busy
        self.start.setEnabled(ready and bool(self.destination.text().strip()))
        self.start.setVisible(not self.busy and not self._created and not self._restored)
        can_verify = self.restore or self._created is not None
        self.verify.setVisible(not self.busy and not self._restored and can_verify)
        self.verify.setEnabled(ready)
        self.open_button.setVisible(self._restored)
        self.dismiss.setVisible(not self.busy)
        self.cancel.setVisible(self.busy)
        self.cancel.setEnabled(not self._stop.is_set())
        self.bar.setVisible(self.busy)

    def _start(self, action: str) -> None:
        if self.busy or self._closing:
            return
        source = self._created or Path(self.source.text())
        destination = Path(self.destination.text())
        if not source.is_absolute() or (action != "verify" and not destination.is_absolute()):
            self._message("请检查目录", "请输入完整的绝对路径，或使用选择按钮。", "#ffb6a8")
            return
        self._stop = Event()
        service = BackupService()
        if action == "verify":
            work = partial(service.verify, source)
        elif action == "restore":
            work = partial(service.restore, source, destination)
        elif self.library is not None:
            work = partial(service.create, self.library, destination)
        else:
            return
        self.report = None
        self.busy = True
        self.bar.setRange(0, 0)
        self._message("正在准备", "正在检查目录和素材库…")
        self._controls()
        operation = partial(work, cancel=self._stop, on_progress=self.progress.emit)
        self.tasks.start(action, partial(_run, operation))

    @Slot(object)
    def _progress(self, value: BackupProgress) -> None:
        if not self.busy or self._stop.is_set():
            return
        self.status.setText(value.stage)
        if value.total > 0:
            self.bar.setRange(0, 1000)
            self.bar.setValue(value.completed * 1000 // value.total)
            self.detail.setText(f"{value.completed:,} / {value.total:,}")
        else:
            self.bar.setRange(0, 0)
            self.detail.setText("正在处理，请稍候…")

    @Slot(object, object, str)
    def _finished(self, action: str, result: BackupReport | None, error: str) -> None:
        self.busy = False
        if self._closing:
            self._wait_to_close()
            return
        self.report = result
        if error:
            self._message("操作失败", error, "#ffb6a8")
        elif result is None:
            self._message("已取消", "可检查目录后重新开始。")
        else:
            if action == "create":
                self._created = result.root
            self._restored = action == "restore"
            titles = {"create": "备份已创建", "verify": "备份校验通过", "restore": "素材库已恢复"}
            name = self.fontMetrics().elidedText(" ".join(result.name.split()), Qt.TextElideMode.ElideRight, 180)
            self._message(
                titles[action],
                f"{name}    ·    {result.count:,} 张原图    ·    {_size(result.total_bytes)}"
                f"    ·    数据库 v{result.schema_version}",
                "#99dfc0",
            )
        self._controls()

    def _open(self) -> None:
        if self._restored and self.report:
            self.open_root = self.report.root
            self.accept()

    def _cancel(self) -> None:
        self._stop.set()
        self.cancel.setEnabled(False)
        self._message("正在取消", "等待后台任务安全结束…")

    def reject(self) -> None:
        if self._closing:
            return
        self._closing = True
        if self.busy:
            self._cancel()
        else:
            self._wait_to_close()

    def _wait_to_close(self) -> None:
        if self.tasks.pool.activeThreadCount():
            QTimer.singleShot(20, self._wait_to_close)
        else:
            super().reject()
