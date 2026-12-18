"""Full-resolution, read-only image viewer."""

from functools import partial

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor, QKeySequence, QPainter, QResizeEvent, QShortcut, QWheelEvent
from PySide6.QtWidgets import (
    QDialog, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QPushButton, QStackedWidget,
    QVBoxLayout, QWidget,
)

from iris.domain.assets import Asset
from iris.services import ImageService, Raster
from iris.ui.asset_model import AssetModel
from iris.ui.style import icon
from iris.ui.tasks import Tasks, pixmap


class Canvas(QGraphicsView):
    scaled = Signal(float)

    def __init__(self) -> None:
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#101115"))
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.fitting = True

    def fit(self) -> None:
        self.fitting = True
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        self.scaled.emit(self.pixel_scale())

    def pixel_scale(self) -> float:
        return self.transform().m11() * self.devicePixelRatioF()

    def zoom(self, factor: float) -> None:
        self.fitting = False
        self.resetTransform()
        factor = max(0.005, min(factor, 16)) / self.devicePixelRatioF()
        self.scale(factor, factor)
        self.scaled.emit(self.pixel_scale())

    def wheelEvent(self, event: QWheelEvent) -> None:
        self.zoom(self.pixel_scale() * 1.2 ** (event.angleDelta().y() / 120))
        event.accept()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self.fitting and not self.sceneRect().isEmpty():
            self.fit()


class Preview(QDialog):
    def __init__(self, parent: QWidget, model: AssetModel) -> None:
        super().__init__(parent)
        self.setWindowTitle("原图预览")
        self.resize(980, 700)
        self.setMinimumSize(620, 350)
        self.model = model
        self._review: tuple[Asset, ...] = ()
        self.row = -1
        self._request = 0
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._loaded, Qt.ConnectionType.QueuedConnection)
        self.canvas = Canvas()
        self.message = QLabel()
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.canvas)
        self.stack.addWidget(self.message)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setMinimumWidth(0)
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.previous = QPushButton(icon("prev"), "")
        self.next = QPushButton(icon("next"), "")
        self.previous.setToolTip("上一张 (←)")
        self.next.setToolTip("下一张 (→)")
        self.previous.clicked.connect(lambda: self.show_row(self.row - 1))
        self.next.clicked.connect(lambda: self.show_row(self.row + 1))
        self.actual = QPushButton("100%")
        self.actual.clicked.connect(lambda: self.canvas.zoom(1))
        self.fit = QPushButton("适应窗口")
        self.fit.clicked.connect(self.canvas.fit)
        self.scale_label = QLabel()
        self.scale_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scale_label.setFixedWidth(60)
        self.canvas.scaled.connect(lambda scale: self.scale_label.setText(f"{scale:.0%}"))
        close = QPushButton("关闭  Esc")
        close.clicked.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 12)
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.info)
        layout.addLayout(top)
        layout.addWidget(self.stack, 1)
        controls = QHBoxLayout()
        for control in (self.previous, self.next, self.scale_label, self.actual, self.fit, close):
            if isinstance(control, QPushButton):
                control.setAutoDefault(False)
            if control is self.scale_label or control is close:
                controls.addStretch()
            controls.addWidget(control)
        layout.addLayout(controls)
        QShortcut(QKeySequence("Left"), self, activated=self.previous.click)
        QShortcut(QKeySequence("Right"), self, activated=self.next.click)
        self.finished.connect(self._end_review)
        self.model.page_loaded.connect(self._navigation)

    def _end_review(self) -> None:
        self._review = ()
        self._clear()

    def show_assets(self, assets: tuple[Asset, ...]) -> None:
        """Review unassigned imports independently of the grid's filters and paging."""
        if assets:
            self._review = assets
            self.show_row(0)

    def _clear(self) -> None:
        self._request += 1
        self.tasks.pool.clear()
        self.canvas.scene().clear()
        self.row = -1

    def _navigation(self) -> None:
        self.previous.setEnabled(self.row > 0)
        count = len(self._review) or self.model.rowCount()
        self.next.setEnabled(0 <= self.row < count - 1)

    def show_row(self, row: int) -> None:
        if not self.model.library or not 0 <= row < (len(self._review) or self.model.rowCount()):
            return
        self._clear()
        self.row = row
        self._navigation()
        if not self._review and row + 1 == self.model.rowCount() and self.model.canFetchMore():
            self.model.fetchMore()
        asset = self._review[row] if self._review else self.model.asset(row)
        self.setWindowTitle(f"{asset.image.name}  ·  Iris")
        self.title.setText(self.title.fontMetrics().elidedText(
            asset.image.name, Qt.TextElideMode.ElideMiddle, self.width() - 280
        ))
        self.info.setText(f"{asset.image.format}    {row + 1} / {len(self._review) or self.model.total}")
        self.message.setText("正在读取原图…")
        self.stack.setCurrentWidget(self.message)
        self.scale_label.clear()
        self.actual.setEnabled(False)
        self.fit.setEnabled(False)
        if not self.isVisible():
            self.open()
        service = ImageService(self.model.library, trashed=not self._review and self.model.trashed)
        self.tasks.start(self._request, partial(service.preview, asset.id))

    @Slot(object, object, str)
    def _loaded(self, request: int, image: Raster | None, error: str) -> None:
        if self._request != request:
            return
        if image is None:
            self.message.setText(error)
            return
        self.info.setText(f"{image.width} × {image.height}    {self.info.text()}")
        item = self.canvas.scene().addPixmap(pixmap(image))
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.canvas.setSceneRect(item.boundingRect())
        self.stack.setCurrentWidget(self.canvas)
        self.canvas.fit()
        self.actual.setEnabled(True)
        self.fit.setEnabled(True)
