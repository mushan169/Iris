"""Locate a board placement on its upright original without changing the browser."""

from functools import partial
from uuid import UUID

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from iris.domain.assets import Asset, ImageRegion
from iris.services import AssetService
from iris.ui.asset_model import AssetModel
from iris.ui.controls import button
from iris.ui.preview import Preview
from iris.ui.tasks import Tasks


class BoardSourceDialog(QDialog):
    def __init__(self, parent: QWidget, model: AssetModel, asset_id: UUID, region: ImageRegion) -> None:
        super().__init__(parent)
        self.setWindowTitle("回看原图选区")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setModal(True)
        self.setMinimumSize(520, 320)
        screen = parent.screen().availableGeometry()
        self.resize(min(1080, screen.width() - 60), min(720, screen.height() - 80))
        self.region = region
        self._closing = False
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._found, Qt.ConnectionType.QueuedConnection)
        self.preview = Preview(self, model)
        self.preview.previous.hide()
        self.preview.next.hide()
        self.preview.back.setToolTip("返回参考板 (Esc)")
        self.preview.back.setAccessibleName("返回参考板")
        self.preview.closed.connect(self.reject)
        self.preview.image_ready.connect(self._highlight)
        self.preview.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.message = QLabel("正在查找来源素材…")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.message, 1)
        layout.addWidget(self.preview, 1)
        actions = QHBoxLayout()
        actions.setContentsMargins(16, 8, 12, 8)
        actions.addWidget(QLabel(
            f"原图选区    {region.right - region.left} × {region.bottom - region.top} 像素"
            f"    ·    左上角 ({region.left}, {region.top})"
        ))
        actions.addStretch()
        self.focus_region = button("聚焦选区", "fit")
        self.focus_region.setEnabled(False)
        self.focus_region.setAutoDefault(False)
        self.focus_region.clicked.connect(self.preview.canvas.focus_region)
        actions.addWidget(self.focus_region)
        layout.addLayout(actions)
        # The source may be outside the current folder, filter, AI results or loaded pages.
        self.tasks.start("source", partial(AssetService(model.library).get_asset, asset_id))

    @Slot(object, object, str)
    def _found(self, key: object, result: object, error: str) -> None:
        if self._closing:
            return
        if not isinstance(result, Asset):
            self.message.setText(error or "来源素材已不可用，请刷新参考板。")
            return
        self.message.hide()
        self.preview.show()
        self.preview.show_assets((result,))

    def _highlight(self) -> None:
        canvas = self.preview.canvas
        try:
            self.region.box_for((int(canvas.sceneRect().width()), int(canvas.sceneRect().height())))
        except ValueError:
            self.preview.message.setText("保存的选区超出原图范围，请检查参考板。")
            self.preview.stack.setCurrentWidget(self.preview.message)
            return
        canvas.highlight(self.region)
        self.focus_region.setEnabled(True)

    def reject(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.preview.reject()
        self.hide()
        self._finish_close()

    def _finish_close(self) -> None:
        if self.tasks.pool.activeThreadCount() or self.preview.tasks.pool.activeThreadCount():
            QTimer.singleShot(20, self, self._finish_close)
        else:
            super().reject()
