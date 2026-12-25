"""Inspect a selected illustration and filter by one color or a set of visible shares."""

from decimal import Decimal
from functools import partial
from uuid import UUID

from PySide6.QtCore import QLibraryInfo, QSignalBlocker, QSize, Qt, QTimer, QTranslator, Signal, Slot
from PySide6.QtGui import QColor, QResizeEvent
from PySide6.QtWidgets import (
    QApplication, QColorDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QWidget,
)

from iris.domain.colors import MAX_COLORS
from iris.domain.library import Library, LibraryError
from iris.services import ColorFilter, ColorRange, ColorSwatch, PaletteService
from iris.ui.controls import button
from iris.ui.style import icon
from iris.ui.tasks import Tasks


def _inspect(
    service: PaletteService, selected: UUID | None,
) -> tuple[tuple[int, int], tuple[ColorSwatch, ...] | None, str]:
    palette = None
    error = ""
    if selected is not None:
        try:
            palette = service.ensure(selected)
        except LibraryError as exc:
            error = str(exc)
    return service.counts(), palette, error


def choose_color(parent: QWidget, initial: QColor, title: str) -> QColor:
    """Use the same localized RGB picker in the search bar and palette manager."""
    translations = QTranslator()
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    localized = translations.load("qtbase_zh_CN", path)
    if localized:
        QApplication.installTranslator(translations)
    try:
        return QColorDialog.getColor(initial, parent, title, QColorDialog.ColorDialogOption.DontUseNativeDialog)
    finally:
        if localized:
            QApplication.removeTranslator(translations)


def color_number(value: float, *, percent: bool = False) -> str:
    """Preserve inclusive boundaries when a filter is edited and reapplied."""
    number = Decimal(str(value))
    return format((number * 100 if percent else number).normalize(), "f")


class ColorBar(QWidget):
    changed = Signal(bool)
    inspected = Signal(str, object, bool)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("colorBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self._revision = 0
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self._start)
        self._library: Library | None = None
        self.palette: tuple[ColorSwatch, ...] = ()
        self.failed = False
        self._service: PaletteService | None = None
        self._selected: UUID | None = None
        self._inspection_in_flight = False
        self._hex: str | None = None
        self._saved_tolerance: float | None = None
        self.ranges: tuple[ColorRange, ...] = ()
        self._recheck: ColorFilter | tuple[ColorRange, ...] | None = None
        self._pending: int | None = None
        self._global_pending: int | None = None
        self._coverage = ""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(22, 8, 22, 8)
        layout.setSpacing(8)
        self.multi = QPushButton("多色筛选")
        self.multi.setObjectName("multiColor")
        self.multi.setCursor(Qt.CursorShape.PointingHandCursor)
        self.multi.setToolTip("按 2–5 种颜色、容差和占比查找素材")
        layout.addWidget(self.multi)
        self.conditions: list[QPushButton] = []
        for _ in range(MAX_COLORS):
            chip = button("", "palette", "swatch")
            chip.clicked.connect(self.multi.click)
            self.conditions.append(chip)
            layout.addWidget(chip)
        self.pick = button("RGB 取色", "palette")
        self.pick.setAccessibleName("打开 RGB 取色器")
        self.pick.setToolTip("用 RGB、HSV 或十六进制色值精确选色")
        self.pick.setFixedWidth(108)
        self.pick.clicked.connect(lambda: self.choose(QColor(self._hex or "#B9A7FF")))
        self.clear = button("", "close", "flat")
        self.clear.setFixedWidth(28)
        self.clear.setToolTip("仅清除颜色条件")
        self.clear.setAccessibleName("清除颜色")
        self.clear.clicked.connect(lambda: self.apply_color(None))
        self.threshold = QLabel()
        self.threshold.setFixedWidth(58)
        self.tolerance = QSlider(Qt.Orientation.Horizontal)
        self.tolerance.setRange(0, 100)
        self.tolerance.valueChanged.connect(self._adjust)
        for control in (self.pick, self.clear, self.threshold):
            layout.addWidget(control)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.index = QPushButton("提取色板")
        self.index.setToolTip("补齐全库尚未提取的色板，包括上次失败或未处理的图片")
        self.index.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.index)
        layout.addWidget(self.status)
        divider = QLabel()
        divider.setObjectName("rule")
        divider.setFixedSize(1, 22)
        layout.addWidget(divider)
        self.hint = QLabel()
        self.hint.setObjectName("muted")
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.hint, 1)
        self.note = QLabel("小面积颜色可能未进入前五个主色")
        self.note.setObjectName("muted")
        layout.addWidget(self.note)
        self.swatches: list[QPushButton] = []
        for _ in range(MAX_COLORS):
            swatch = QPushButton()
            swatch.setObjectName("swatch")
            swatch.setFixedWidth(60)
            swatch.setIconSize(QSize(19, 19))
            swatch.setCursor(Qt.CursorShape.PointingHandCursor)
            swatch.clicked.connect(lambda checked=False, item=swatch: self.apply_color(item.property("hex")))
            self.swatches.append(swatch)
            layout.addWidget(swatch)
        layout.addStretch()
        self.dismiss()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        compact = event.size().width() < 1000
        self.layout().setSpacing(5 if compact else 8)
        for swatch in self.swatches:
            swatch.setFixedWidth(50 if compact else 60)
            swatch.setIconSize(QSize(14, 14) if compact else QSize(19, 19))
        self._fit_conditions()
        self._show_coverage()

    def _fit_conditions(self) -> None:
        if not self.ranges:
            return
        # Leave room for extraction controls and the scope count. Show the
        # condition number rather than cutting off a precise decimal bound.
        reserved = 450 + (self.note.sizeHint().width() if self.width() >= 1080 else 0)
        available = (self.width() - reserved) // len(self.ranges)
        for i, (chip, rule) in enumerate(zip(self.conditions, self.ranges), 1):
            low = color_number(rule.min_weight, percent=True)
            high = color_number(rule.max_weight, percent=True)
            limits = f"{low}–{high}%"
            fits = chip.fontMetrics().horizontalAdvance(limits) + 32 <= available
            chip.setText(limits if fits else f"第{i}色")
            color = rule.color
            tip = f"条件 {i}    {color.hex}    容差 {color_number(color.tolerance)}    占比 {limits}"
            chip.setToolTip(tip)
            chip.setAccessibleName(tip)

    def set_pending(self, count: int | None) -> None:
        """Publish the current filtered count only after that page has arrived."""
        self._pending = count
        self._show_coverage()

    def _show_coverage(self) -> None:
        self.note.setVisible(bool(self.ranges) and self.width() >= 1080)
        if self.ranges:
            if self._pending is not None:
                self.status.setText(f"当前范围 {self._pending:,} 张待提色")
            elif self._global_pending is not None:
                self.status.setText(f"全库 {self._global_pending:,} 张待提色")
            else:
                self.status.setText("")
            self.status.setToolTip("仅检索已提取的色板。小面积颜色可能未进入前五个主色。")
            return
        prefix = "已提取 " if self._coverage and self.width() >= 960 else ""
        self.status.setText(prefix + self._coverage)
        self.status.setToolTip(f"已提取色板 / 全库可见素材（含全透明图）   {self._coverage}")

    def query(self) -> ColorFilter | None:
        tolerance = self._saved_tolerance
        if tolerance is None:
            tolerance = self.tolerance.value()
        return ColorFilter(self._hex, tolerance) if self._hex else None

    def restore_filter(self, color: ColorFilter | None) -> None:
        with QSignalBlocker(self):
            self.apply_color(color.hex if color else None)
            value = color.tolerance if color else 15
            self.tolerance.setValue(round(value))
            # A saved query can have finer precision than the integer slider.
            self._saved_tolerance = value if value != round(value) else None
            self.threshold.setText(f"容差 {value:g}")
            self.threshold.setToolTip(f"容差 {value}")
            self._recheck = color if self._inspection_in_flight else None

    def choose(self, initial: QColor) -> None:
        color = choose_color(self, initial, "选择主色")
        if color.isValid():
            self.apply_color(color.name().upper())

    def apply_color(self, value: str | None) -> None:
        self._apply(value, ())

    def apply_ranges(self, ranges: tuple[ColorRange, ...]) -> None:
        self._apply(None, ranges)

    def _apply(self, value: str | None, ranges: tuple[ColorRange, ...]) -> None:
        changed = (self._hex, self.ranges) != (value, ranges)
        self._hex = value
        self.ranges = ranges
        self.multi.setText(f"编辑 {len(ranges)} 色" if ranges else "多色筛选")
        for index, chip in enumerate(self.conditions):
            chip.setVisible(index < len(ranges))
            if index < len(ranges):
                chip.setIcon(icon("swatch", ranges[index].color.hex))
        self._fit_conditions()
        for control in (self.pick, self.threshold):
            control.setVisible(not ranges)
        self.hint.setVisible(not ranges and bool(self.hint.text()))
        for index, swatch in enumerate(self.swatches):
            swatch.setVisible(not ranges and index < len(self.palette))
        self.pick.setText(value or "RGB 取色")
        self.pick.setIcon(icon("swatch", value) if value else icon("palette"))
        self.clear.setEnabled(value is not None or bool(ranges))
        if changed:
            self._pending = None
            # An in-flight inspection may publish a palette after the page query.
            self._recheck = (ranges or self.query()) if self._inspection_in_flight else None
        self._show_coverage()
        if changed:
            self.changed.emit(False)

    def _adjust(self, value: int) -> None:
        self._saved_tolerance = None
        self.threshold.setText(f"容差 {value}")
        self.threshold.setToolTip("")
        if self._hex:
            self.changed.emit(True)

    def reset(self) -> None:
        self.restore_filter(None)

    def dismiss(self) -> None:
        self.hide()
        self.reset()
        self.selection(None, None)

    def selection(self, library: Library | None, selected: UUID | None) -> None:
        """Both the inspector and the toolbar subscribe to one serialized inspection."""
        if self._library == library and self._selected == selected:
            return
        if library != self._library:
            self._inspection_in_flight = False
            self._global_pending = None
            self._coverage = ""
            self._show_coverage()
        self._library, self._selected = library, selected
        self._service = PaletteService(library) if library else None
        self.refresh()

    def refresh(self) -> None:
        self._revision += 1
        self._delay.stop()
        self.tasks.pool.clear()
        if self._service is None:
            self._coverage = ""
            self._show_coverage()
            self._display("")
            return
        self.index.setEnabled(False)
        # Wait for any queued writes before starting a new color query.
        self.pick.setEnabled(False)
        self._display("正在读取色板…" if self._selected else "选择一张素材查看主色与占比")
        if self._selected:
            self._delay.start(90)
        else:
            self._start()

    def _start(self) -> None:
        if self._service:
            # A coverage-only read cannot publish swatches. Repeating the query
            # after it finishes would clear a newly selected result.
            if self._selected is not None:
                self._inspection_in_flight = True
            self.tasks.start(self._revision, partial(_inspect, self._service, self._selected))

    def _display(self, message: str, palette: tuple[ColorSwatch, ...] = (), *, failed: bool = False) -> None:
        self.palette = palette
        self.failed = failed
        self.inspected.emit(message, palette, failed)
        self.hint.setText(message)
        self.hint.setToolTip(message)
        self.hint.setVisible(bool(message) and not self.ranges)
        for i, item in enumerate(self.swatches):
            item.setVisible(i < len(palette) and not self.ranges)
            if i < len(palette):
                swatch = palette[i]
                item.setProperty("hex", swatch.hex)
                item.setIcon(icon("swatch", swatch.hex))
                item.setText(f"{swatch.weight:.0%}" if swatch.weight >= .01 else "<1%")
                item.setToolTip(f"{swatch.hex}   {swatch.weight:.2%}   ·   点击按此颜色筛选")
                item.setAccessibleName(f"按主色 {swatch.hex} 筛选，占比 {swatch.weight:.2%}")

    @Slot(object, object, str)
    def _finished(self, revision: int, result: object, error: str) -> None:
        if revision != self._revision:
            return
        self._inspection_in_flight = False
        recheck, self._recheck = self._recheck, None
        if recheck and recheck == (self.ranges or self.query()):
            self.changed.emit(False)
            if revision != self._revision:
                return
        self.pick.setEnabled(True)
        if not isinstance(result, tuple):
            self._coverage = ""
            self._global_pending = None
            self._show_coverage()
            self._display(error, failed=True)
            return
        (ready, total), palette, message = result
        self._coverage = f"{ready} / {total}"
        self._global_pending = total - ready
        self._show_coverage()
        self.index.setEnabled(ready < total)
        if message:
            self._display(message, failed=True)
        elif palette is not None:
            self._display("" if palette else "图片完全透明，没有可见主色", palette)
        elif not total:
            self._display("请先导入图片")
        elif not ready:
            self._display("选图查看主色，或提取全库色板后筛选")
