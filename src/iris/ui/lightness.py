"""Transient lightness controls shared by the original viewer and board canvas."""

from functools import partial
from threading import Event
from typing import Literal
from uuid import UUID

from PySide6.QtCore import QEvent, QLineF, QObject, QRectF, QSignalBlocker, Qt, Signal, Slot
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget,
)

from iris.services import ImageRegion, ImageService, LightnessMode, LightnessResult, LightnessStats
from iris.ui.style import icon
from iris.ui.tasks import Tasks, pixmap
from iris.ui.theme import themed_style

_MODES = {"original": "原图", "gray": "灰度", "three": "三阶", "five": "五阶"}

_STYLE = """
QWidget#lightness { background: #24252e; border: 1px solid #50515f; border-radius: 10px; }
QWidget#lightness QPushButton { padding: 0; min-height: 26px; font-size: 12px; border-radius: 5px;
    background: transparent; border: 1px solid transparent; color: #dedee9; }
QWidget#lightness QPushButton:hover { background: #40414d; }
QWidget#lightness QPushButton:checked { background: #b9a7ff; color: #211c31; font-weight: 600; }
QWidget#lightness QPushButton#grid { border-color: #53535f; }
QWidget#lightness QPushButton#grid:checked { border-color: #9582d8; background: #453b64; color: #eee9ff; }
QWidget#lightness QLabel { font-size: 12px; color: #dedee9; }
"""


def draw_grid(painter: QPainter, rect: QRectF) -> None:
    """Draw in image coordinates, retaining the painter's zoom, rotation and flips."""
    lines = []
    for part in (1, 2):
        x = rect.left() + part * rect.width() / 3
        y = rect.top() + part * rect.height() / 3
        lines.extend((QLineF(x, rect.top(), x, rect.bottom()), QLineF(rect.left(), y, rect.right(), y)))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for color, width in ((QColor(0, 0, 0, 110), 3), (QColor(255, 255, 255, 214), 1)):
        pen = QPen(color, width)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.drawLines(lines)
    painter.restore()


def _button(text: str, tip: str, width: int) -> QPushButton:
    button = QPushButton(text)
    button.setAccessibleName(tip)
    button.setToolTip(tip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setAutoDefault(False)
    button.setFixedSize(width, 28)
    return button


class LightnessPanel(QWidget):
    """One serial queue and one reusable analysis image per open view."""

    changed = Signal()

    def __init__(self, canvas: QWidget) -> None:
        # The viewport's children scroll with the scene. Anchor to the view itself.
        super().__init__(canvas)
        self.hide()
        self.setObjectName("lightness")
        self.setAccessibleName("明度分析")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        themed_style(self, _STYLE)
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self._request: Event | None = None
        self._source: tuple[ImageService, UUID, ImageRegion | None] | None = None
        self._mode: LightnessMode | None = None
        self._image = QPixmap()
        self.stats: LightnessStats | None = None
        self._narrow: bool | None = None

        self._layout = QGridLayout(self)
        self._layout.setContentsMargins(9, 8, 9, 8)
        self._layout.setSpacing(8)
        self.controls = self._controls()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.distribution = QWidget()
        self._areas = QHBoxLayout(self.distribution)
        self._areas.setContentsMargins(0, 0, 0, 0)
        self._areas.setSpacing(0)
        self.shares = [QLabel() for _ in range(3)]
        for label in self.shares:
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._areas.addWidget(label, 1)
        self.matrix = QWidget()
        cells = QGridLayout(self.matrix)
        cells.setContentsMargins(0, 0, 0, 0)
        cells.setSpacing(2)
        self.cells = [QLabel() for _ in range(9)]
        for i, cell in enumerate(self.cells):
            cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cell.setFixedSize(34, 20)
            cells.addWidget(cell, *divmod(i, 3))
        self._layout.addWidget(self.distribution, 1, 0)
        self._layout.addWidget(self.status, 1, 0)
        canvas.installEventFilter(self)

    def _controls(self) -> QWidget:
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        group = QButtonGroup(bar)
        self.modes: dict[str, QPushButton] = {}
        for mode, title in _MODES.items():
            button = _button(title, title, 40)
            button.setCheckable(True)
            button.clicked.connect(partial(self._select, mode))
            self.modes[mode] = button
            group.addButton(button)
            row.addWidget(button)
        row.addSpacing(4)
        self.grid_button = _button("构图线", "显示或隐藏九宫格构图线", 52)
        self.grid_button.setObjectName("grid")
        self.grid_button.setCheckable(True)
        self.grid_button.toggled.connect(self.changed)
        self.fold = _button("", "收起明度统计", 26)
        self.fold.setCheckable(True)
        self.fold.setIcon(icon("down"))
        self.fold.toggled.connect(self._fold)
        self.close_button = _button("", "退出明度分析 (Esc)", 26)
        self.close_button.setIcon(icon("close"))
        self.close_button.clicked.connect(self.stop)
        for button in (self.grid_button, self.fold, self.close_button):
            row.addWidget(button)
        return bar

    @property
    def image(self) -> QPixmap:
        return QPixmap() if self.modes["original"].isChecked() else self._image

    @property
    def grid(self) -> bool:
        return self.grid_button.isChecked()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not self.isHidden() and event.type() == QEvent.Type.Resize:
            self._position()
        return False

    def _fold(self, folded: bool) -> None:
        self.fold.setIcon(icon("up", "#211c31") if folded else icon("down"))
        tip = "展开明度统计" if folded else "收起明度统计"
        self.fold.setToolTip(tip)
        self.fold.setAccessibleName(tip)
        self._position()

    def _position(self) -> None:
        canvas = self.parentWidget()
        narrow = canvas.width() < 438
        folded = self.fold.isChecked()
        if self._narrow != narrow:
            self._narrow = narrow
            direction = QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
            self._areas.setDirection(direction)
            self.distribution.updateGeometry()
            # At the board's minimum width of 320, put the matrix below the controls.
            self._layout.addWidget(self.controls, 0, 0, 1, 2 if narrow else 1)
            self._layout.addWidget(self.matrix, int(narrow), 1, 1 if narrow else 2, 1)
        self.matrix.setVisible(not folded)
        self.status.setVisible(not folded and bool(self.status.text()))
        self.distribution.setVisible(not folded and not self.status.text())
        self.adjustSize()
        self.move((canvas.width() - self.width()) // 2, canvas.height() - self.height() - 10)

    def start(self, service: ImageService, asset_id: UUID, *, region: ImageRegion | None = None) -> None:
        self.stop()
        self._source = service, asset_id, region
        self.fold.setChecked(False)
        self.show()
        self.raise_()
        self.modes["gray"].setChecked(True)
        self._select("gray")

    def _cancel(self) -> None:
        if self._request is not None:
            self._request.set()
            self._request = None
            self.tasks.pool.clear()

    def stop(self) -> None:
        if self.isHidden():
            return
        self._cancel()
        self.hide()
        self._source = None
        self._mode = None
        self.stats = None
        self._image = QPixmap()
        with QSignalBlocker(self.grid_button):
            self.grid_button.setChecked(False)
        self.changed.emit()

    def _select(self, mode: Literal["original"] | LightnessMode) -> None:
        if self._source is None:
            return
        if mode == "original":
            # The first scan can still populate statistics while the original is visible.
            if self.stats is not None:
                self._cancel()
                self._display()
            self.changed.emit()
            return
        if mode == self._mode and (self._request or not self._image.isNull()):
            self.changed.emit()
            return
        self._cancel()
        self._image = QPixmap()
        self._mode = mode
        self._request = Event()
        self._display("正在分析，暂时显示原图…")
        service, asset_id, region = self._source
        self.tasks.start(self._request, partial(service.lightness, asset_id, mode, region=region, cancel=self._request))
        self.changed.emit()

    @Slot(object, object, str)
    def _finished(self, request: object, result: object, error: str) -> None:
        if request is not self._request:
            return
        self._request = None
        if isinstance(result, LightnessResult):
            self._image = pixmap(result.image)
            self.stats = result.stats
            self._display()
        else:
            self.modes["original"].setChecked(True)
            self.fold.setChecked(False)
            self.stats = None
            self._display(error or "分析失败，请重新选择明度模式。")
        self.changed.emit()

    def _display(self, message: str = "") -> None:
        stats = self.stats
        if stats is not None:
            if stats.areas is None or stats.mean is None:
                message = "全透明，无可见像素"
            else:
                for label, name, share in zip(self.shares, ("暗", "中", "亮"), stats.areas):
                    label.setText(f"{name}  {share:.1%}")
                    label.setToolTip(f"可见面积占比 {share:.2%}  ·  平均明度 {stats.mean:.2f}")
        # Keep the pending mode identifiable even with the statistics folded away.
        for key, button in self.modes.items():
            pending = self._request is not None and key == self._mode
            button.setText(_MODES[key] + ("…" if pending else ""))
        self.status.setText(message)
        self.status.setToolTip(message)
        for i, cell in enumerate(self.cells):
            value = stats.grid[i] if stats else None
            shade = round(255 * value / 100) if value is not None else 56
            ink = "#121318" if shade >= 140 else "#f6f6fc"
            cell.setStyleSheet(f"background: rgb({shade},{shade},{shade}); color: {ink}; border-radius: 2px;")
            cell.setText(f"{value:.0f}" if value is not None else "—")
            detail = f"平均明度 {value:.2f} / 100" if value is not None else "无数据"
            tip = f"原图方向 · 第 {i // 3 + 1} 行第 {i % 3 + 1} 列 · {detail}"
            cell.setToolTip(tip)
            cell.setAccessibleName(tip)
        self._position()
