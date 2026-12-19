"""Full-resolution, read-only image viewer."""

from functools import partial
from html import escape
from math import log2

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal, Slot
from PySide6.QtGui import QColor, QKeyEvent, QKeySequence, QPainter, QResizeEvent, QShortcut, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from iris.domain.assets import Asset
from iris.services import ImageService, Raster
from iris.ui.asset_model import AssetModel
from iris.ui.preview_map import PreviewMap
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

    def zoom(self, factor: float, *, at_pointer: bool = False) -> None:
        self.fitting = False
        anchor = self.transformationAnchor()
        if not at_pointer:
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        ratio = max(0.005, min(factor, 16)) / self.pixel_scale()
        self.scale(ratio, ratio)
        self.setTransformationAnchor(anchor)
        self.scaled.emit(self.pixel_scale())

    def wheelEvent(self, event: QWheelEvent) -> None:
        self.zoom(self.pixel_scale() * 1.2 ** (event.angleDelta().y() / 120), at_pointer=True)
        event.accept()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self.fitting and not self.sceneRect().isEmpty():
            self.fit()


def _tool(symbol: str, label: str, text: str = "") -> QPushButton:
    control = QPushButton(text)
    if symbol:
        control.setIcon(icon(symbol))
        control.setIconSize(QSize(18, 18))
    control.setFixedSize(36 if text else 30, 30)
    control.setToolTip(label)
    control.setAccessibleName(label)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return control


class Preview(QWidget):
    """The browser owns page changes and the single selection shown in its inspector."""

    opened = Signal(int)
    closed = Signal()

    def __init__(self, parent: QWidget, model: AssetModel) -> None:
        super().__init__(parent)
        self.setAccessibleName("原图预览")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.model = model
        self._review: tuple[Asset, ...] = ()
        self.row = -1
        self._request = 0
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._loaded, Qt.ConnectionType.QueuedConnection)
        self.canvas = Canvas()
        self.map_view = PreviewMap(self.canvas)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.message.setStyleSheet("background: #101115; color: #b9bac8; padding: 20px;")
        self.stack = QStackedWidget()
        self.stack.addWidget(self.canvas)
        self.stack.addWidget(self.message)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._toolbar())
        layout.addWidget(self.stack, 1)
        self.canvas.scaled.connect(self._scaled)
        self.model.page_loaded.connect(self._navigation)
        QShortcut(QKeySequence("Esc"), self, activated=self.reject)
        for key, action in (("Left", self.previous.click), ("Right", self.next.click),
                            ("Space", self.reject)):
            shortcut = QShortcut(QKeySequence(key), self, activated=action)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)

    def _toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar.setObjectName("previewTools")
        bar.setStyleSheet("""
            QWidget#previewTools { background: #1e1f25; border-bottom: 1px solid #303138; }
            QWidget#previewTools QPushButton { background: transparent; border: 0; padding: 0;
                min-height: 30px; border-radius: 5px; font-size: 12px; }
            QWidget#previewTools QPushButton:checked { background: #38334d; }
            QWidget#previewTools QPushButton:hover { background: #41424d; }
            QWidget#previewTools QLabel { font-size: 12px; }
        """)
        row = QHBoxLayout(bar)
        row.setContentsMargins(9, 8, 9, 8)
        row.setSpacing(4)
        self.back = _tool("back", "返回素材网格 (Esc)")
        self.back.clicked.connect(self.reject)
        self.info = QLabel()
        self.info.setTextFormat(Qt.TextFormat.PlainText)
        self.title = QLabel()
        self.title.setObjectName("muted")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        left = QHBoxLayout()
        left.addWidget(self.back)
        left.addWidget(self.info)
        left.addSpacing(6)
        left.addWidget(self.title, 1)
        row.addLayout(left, 1)

        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setAccessibleName("原图缩放")
        self.zoom.setRange(round(100 * log2(0.005)), 400)
        self.zoom.setFixedWidth(126)
        self.zoom.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.zoom.valueChanged.connect(lambda value: self.canvas.zoom(2 ** (value / 100)))
        self.scale_label = QLabel()
        self.scale_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scale_label.setFixedWidth(52)
        row.addWidget(self.zoom)
        row.addWidget(self.scale_label)
        right = QHBoxLayout()
        right.addStretch()
        row.addLayout(right, 1)
        self.actual = _tool("", "实际像素 (100%)", "1:1")
        self.actual.clicked.connect(lambda: self.canvas.zoom(1))
        self.fit = _tool("fit", "适应窗口")
        self.fit.clicked.connect(self.canvas.fit)
        self.previous = _tool("prev", "上一张 (←)")
        self.next = _tool("next", "下一张 (→)")
        self.previous.clicked.connect(lambda: self.show_row(self.row - 1))
        self.next.clicked.connect(lambda: self.show_row(self.row + 1))
        self.inspector = _tool("inspector", "展开或收起素材详情")
        self.inspector.setCheckable(True)
        self.inspector.setChecked(True)
        for control in (self.actual, self.fit, self.previous, self.next, self.inspector):
            right.addWidget(control)
        return bar

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.zoom.setVisible(self.width() >= 520)
        self.title.setVisible(self.width() >= 645 or (self.inspector.isHidden() and self.width() > 540))
        self.info.setVisible(self.width() >= 390)

    def _scaled(self, scale: float) -> None:
        self.scale_label.setText(f"{scale:.0%}" if scale >= 0.01 else f"{scale:.1%}")
        with QSignalBlocker(self.zoom):
            self.zoom.setValue(round(100 * log2(scale)))
        self.map_view.refresh()

    @property
    def reviewing(self) -> bool:
        return bool(self._review)

    def reject(self) -> None:
        if self.row < 0:
            return
        self._review = ()
        self._clear()
        self.closed.emit()

    def show_assets(self, assets: tuple[Asset, ...]) -> None:
        """Review unassigned imports independently of the grid's filters and paging."""
        if assets:
            self._review = assets
            self.show_row(0)

    def _clear(self) -> None:
        self._request += 1
        self.tasks.pool.clear()
        self.canvas.scene().clear()
        self.map_view.refresh()
        self.row = -1
        self.stack.setCurrentWidget(self.message)
        self.scale_label.clear()
        self.title.clear()
        self.info.clear()
        for control in (self.actual, self.fit, self.zoom):
            control.setEnabled(False)

    def _navigation(self) -> None:
        self.previous.setEnabled(self.row > 0)
        count = len(self._review) or self.model.rowCount()
        self.next.setEnabled(0 <= self.row < count - 1)
        if self.row >= 0:
            self.info.setText(f"{self.row + 1} / {len(self._review) or self.model.total}")

    def show_row(self, row: int) -> None:
        if not self.model.library or not 0 <= row < (len(self._review) or self.model.rowCount()):
            return
        self._clear()
        self.row = row
        self._navigation()
        if not self._review and row + 1 == self.model.rowCount() and self.model.canFetchMore():
            self.model.fetchMore()
        asset = self._review[row] if self._review else self.model.asset(row)
        image = asset.image
        self.title.setText(image.name)
        tooltip = f"<qt>{escape(image.name)}<br>{image.format} · {image.width} × {image.height}</qt>"
        self.title.setToolTip(tooltip)
        self.info.setToolTip(tooltip)
        self.message.setText("正在读取原图…")
        self.inspector.setVisible(not self.reviewing and not self.model.trashed)
        self.opened.emit(row)
        self.setFocus()
        service = ImageService(self.model.library, trashed=not self._review and self.model.trashed)
        self.tasks.start(self._request, partial(service.preview, asset.id))

    @Slot(object, object, str)
    def _loaded(self, request: int, image: Raster | None, error: str) -> None:
        if self._request != request:
            return
        if image is None:
            self.message.setText(error)
            return
        item = self.canvas.scene().addPixmap(pixmap(image))
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.canvas.setSceneRect(item.boundingRect())
        self.stack.setCurrentWidget(self.canvas)
        self.canvas.fit()
        for control in (self.actual, self.fit, self.zoom):
            control.setEnabled(True)
