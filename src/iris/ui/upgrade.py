"""Consent for one identified database upgrade, before any recovery or migration."""

from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QWidget,
)

from iris.services.backup import BackupProgress
from iris.services.library import LibraryUpgrade
from iris.ui.controls import button


class UpgradeDialog(QDialog):
    requested = Signal(object)
    progress = Signal(object)

    def __init__(self, parent: QWidget, upgrade: LibraryUpgrade) -> None:
        super().__init__(parent)
        self.upgrade = upgrade
        self.busy = False
        self.stop = Event()
        self.committed = Event()
        self.setWindowTitle("确认升级素材库")
        self.setFixedWidth(550)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        title = QLabel(f"数据库 v{upgrade.source_version}  →  v{upgrade.target_version}")
        title.setObjectName("editTitle")
        layout.addWidget(title)
        self.name = QLabel()
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setText(self.fontMetrics().elidedText(
            " ".join(upgrade.library.name.split()), Qt.TextElideMode.ElideMiddle, 485,
        ))
        layout.addWidget(self.name)
        location = QLineEdit(str(upgrade.library.root))
        location.setReadOnly(True)
        location.setAccessibleName("素材库位置")
        layout.addWidget(location)
        warning = QLabel(
            "升级后，旧版 Iris 将无法打开此库。升级时自动保存的数据库副本不含原图。"
            "如需继续用旧版，请取消并先复制整个素材库。"
        )
        warning.setWordWrap(True)
        layout.addWidget(warning)
        self.backup = QCheckBox("升级前创建并校验整库备份（推荐）")
        self.backup.setChecked(upgrade.can_backup)
        self.backup.setVisible(upgrade.can_backup)
        layout.addWidget(self.backup)
        self.destination = QLineEdit()
        self.destination.setAccessibleName("升级前备份到")
        self.destination.setPlaceholderText("请选择库外空目录，或输入新目录的完整路径")
        self.choose = button("选择", "folder")
        self.choose.clicked.connect(self._choose)
        paths = QHBoxLayout()
        paths.addWidget(self.destination, 1)
        paths.addWidget(self.choose)
        layout.addLayout(paths)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        self.cancel = QPushButton("取消")
        self.cancel.setDefault(True)
        self.cancel.clicked.connect(self.reject)
        self.start = button("备份并升级", "check", "primary")
        self.start.clicked.connect(self._submit)
        for item in (self.cancel, self.start):
            item.setAutoDefault(False)
            actions.addWidget(item)
        self.choose.setAutoDefault(False)
        layout.addLayout(actions)
        self.backup.toggled.connect(self._controls)
        self.destination.textChanged.connect(self._controls)
        self.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)
        self._controls()

    def _choose(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "选择独立的空目录",
            options=QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontResolveSymlinks,
        )
        if folder:
            self.destination.setText(str(Path(folder)))

    @Slot()
    def _controls(self) -> None:
        enabled = self.backup.isChecked()
        self.destination.setVisible(enabled)
        self.choose.setVisible(enabled)
        self.start.setText("备份并升级" if enabled else "直接升级")
        self.start.setEnabled(not self.busy and (not enabled or bool(self.destination.text().strip())))
        if enabled:
            hint = "备份或校验失败时，升级不会开始。"
        elif self.upgrade.can_backup:
            hint = "已跳过整库备份，请确认你有可用的完整副本。"
        else:
            hint = "库内有待恢复的文件操作。建议取消，先用原版完成恢复并备份整库。"
        self.status.setText(hint)

    def _submit(self) -> None:
        if self.busy:
            return
        path = Path(self.destination.text()) if self.backup.isChecked() else None
        if path is not None and not path.is_absolute():
            self.status.setText("请输入完整的备份路径。")
            return
        self.busy = True
        self.stop.clear()
        for control in (self.destination, self.choose, self.backup, self.start):
            control.setEnabled(False)
        self.cancel.setEnabled(path is not None)
        self.status.setText("正在准备备份…" if path else "正在升级素材库，请稍候…")
        self.requested.emit(path)

    @Slot(object)
    def _progress(self, value: BackupProgress) -> None:
        if self.busy and not self.stop.is_set():
            if value.stage == "正在升级素材库":
                self.cancel.setEnabled(False)
            count = f"    {value.completed:,} / {value.total:,}" if value.total else ""
            self.status.setText(value.stage + count)

    def failed(self, error: str) -> None:
        self.busy = False
        for control in (self.destination, self.choose, self.backup, self.cancel):
            control.setEnabled(True)
        self._controls()
        self.status.setText(error)

    def reject(self) -> None:
        if self.busy:
            self.stop.set()
            self.cancel.setEnabled(False)
            self.status.setText("正在等待任务结束。已开始的数据库升级会安全完成。")
            return
        super().reject()
