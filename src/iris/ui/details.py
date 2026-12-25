"""Selection-bound inspector. Only the GUI thread touches widgets and thumbnail pixmaps."""

from functools import partial
from html import escape
from uuid import UUID

from PySide6.QtCore import (
    QEvent, QLocale, QModelIndex, QObject, QPointF, QRect, QSize, Qt, QTimer, QUrl, Signal, Slot,
)
from PySide6.QtGui import QColor, QDesktopServices, QMouseEvent, QPainter, QPaintEvent, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from iris.domain.colors import MAX_COLORS, ColorSwatch
from iris.domain.library import Library, LibraryError
from iris.domain.metadata import MetadataPatch
from iris.services.details import AssetDetails, read_details
from iris.services.provenance import embedded_source, source_web_url
from iris.ui.asset_model import AssetModel
from iris.ui.controls import button
from iris.ui.desktop_session import DesktopSession
from iris.ui.detail_fields import DetailEditor, DetailField, editable_name, note_preview
from iris.ui.saved_palettes import PaletteCollector
from iris.ui.style import icon
from iris.ui.tasks import Tasks
from iris.ui.theme import ui_color


class _ColorDot(QAbstractButton):
    """The small disc has the same pen target for every color, regardless of weight."""

    copy_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(32, 32)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def display(self, color: ColorSwatch) -> None:
        self.setProperty("hex", color.hex)
        label = f"{color.hex} ({color.weight:.1%})"
        self.setAccessibleName(f"按主色 {label} 筛选")
        self.setToolTip(f"{label}\n点击筛选 · 右键复制 HEX")
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton and self.rect().contains(event.position().toPoint()):
            self.copy_requested.emit(self.property("hex"))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            center = QPointF(self.width() / 2, self.height() / 2)
            if self.hasFocus() or self.underMouse():
                painter.setPen(QPen(ui_color("#e4dfff"), 1.3))
                painter.drawEllipse(center, 13.5, 13.5)
            painter.setPen(QColor(255, 255, 255, 54))
            painter.setBrush(QColor(self.property("hex")))
            painter.drawEllipse(center, 11, 11)


class _SourceButton(QPushButton):
    """A double-click must leave the clipboard intact for pasting a replacement URL."""

    edit_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("sourceCopy")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pending = QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.timeout.connect(self.click)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (self.isDown() and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.setDown(False)
            self.pending.start(QApplication.doubleClickInterval())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.pending.stop()
            self.edit_requested.emit()
            event.accept()


class _WrappedText(QLabel):
    """Wrap even a single uninterrupted URL token without changing the text copied."""

    _flags = Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere

    def heightForWidth(self, width: int) -> int:
        rect = QRect(0, 0, max(width, 1), 0)
        return self.fontMetrics().boundingRect(rect, self._flags, self.text()).height()

    def paintEvent(self, event: QPaintEvent) -> None:
        with QPainter(self) as painter:
            painter.setPen(self.palette().windowText().color())
            painter.drawText(self.rect(), self._flags, self.text())


def _label(text: str = "", kind: str = "", *, wrap: bool = False) -> QLabel:
    label = _WrappedText(text) if wrap else QLabel(text)
    label.setObjectName(kind)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setMinimumWidth(0)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
    return label


def _action(text: str, kind: str = "detailAction") -> QPushButton:
    item = QPushButton(text)
    item.setObjectName(kind)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    return item


def _divider(layout: QVBoxLayout) -> None:
    line = QLabel()
    line.setObjectName("rule")
    line.setFixedHeight(1)
    layout.addSpacing(4)
    layout.addWidget(line)
    layout.addSpacing(4)


class DetailsPanel(QWidget):
    navigate = Signal(object)
    filter_color = Signal(str)
    edit_source = Signal(str)
    save_field = Signal(object, object, bool)

    def __init__(self, model: AssetModel, session: DesktopSession | None = None) -> None:
        super().__init__()
        self.setObjectName("inspector")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(302)
        self._model = model
        self._row: int | None = None
        self._revision = 0
        self._target: tuple[Library, UUID] | None = None
        self._data: AssetDetails | None = None
        self._source_ready = False
        self._source = ""
        self._url = QUrl()
        self.tasks = Tasks(self, 2)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self._read)
        model.dataChanged.connect(self._thumbnail_ready)
        model.repaint_needed.connect(self._thumbnail)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setContentsMargins(16, 0, 12, 0)
        self.title = _label("素材详情", "detailTitle")
        self._feedback = QTimer(self)
        self._feedback.setSingleShot(True)
        self._feedback.timeout.connect(lambda: self.title.setText("素材详情"))
        header.addWidget(self.title, 1)
        self.edit = button("编辑", "edit", "flat")
        self.edit.setToolTip("编辑素材信息 (Ctrl+E)")
        header.addWidget(self.edit)
        self.collapse = button("", "next", "flat")
        self.collapse.setAccessibleName("收起素材详情")
        self.collapse.setToolTip("收起素材详情")
        header.addWidget(self.collapse)
        layout.addLayout(header)
        self.summary = _label("", "muted")
        self.summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.summary.setContentsMargins(16, 0, 16, 0)
        layout.addWidget(self.summary, 1)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("detailFields")
        form = QVBoxLayout(body)
        form.setContentsMargins(16, 6, 14, 18)
        form.setSpacing(7)
        self.preview = QLabel()
        self.preview.setObjectName("suggestImage")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedHeight(154)
        self.preview.setMinimumWidth(0)
        self.preview.setAccessibleName("所选素材预览")
        form.addWidget(self.preview)
        self.collector = PaletteCollector(session)
        self._build_palette(form)
        self.matches = QLabel()
        self.matches.setTextFormat(Qt.TextFormat.RichText)
        self.matches.setAccessibleName("按筛选顺序命中的代表色与可见占比")
        self.matches.hide()
        form.addWidget(self.matches)
        _divider(form)
        self.inline = DetailEditor(body)
        self.inline.requested.connect(self.submit_field)
        self.inline.cancelled.connect(self.end_field)
        self.name = DetailField("名称")
        self.author = DetailField("作者", "添加作者")
        self.note = DetailField("备注", "添加备注")
        for field in (self.name, self.author, self.note):
            form.addWidget(field)
        self._build_source(form)
        _divider(form)
        self.tags = DetailField("标签", "添加标签")
        form.addWidget(self.tags)
        form.addWidget(_label("所属文件夹", "detailLabel"))
        self.unfiled = _label("未分类")
        form.addWidget(self.unfiled)
        self.folders = QVBoxLayout()
        self.folders.setSpacing(4)
        form.addLayout(self.folders)
        self.folder_buttons: list[QPushButton] = []
        _divider(form)
        form.addWidget(_label("基本信息", "detailTitle"))
        self.rating = DetailField("评分", "未评分")
        form.addWidget(self.rating)
        self._views = {"来源": self.source_box}
        for field in (self.name, self.author, self.note, self.tags, self.rating):
            self._views[field.title] = field
            field.edit_requested.connect(partial(self._begin_field, field.title))
        facts = QGridLayout()
        facts.setColumnMinimumWidth(0, 76)
        facts.setColumnStretch(1, 1)
        self.dimensions, self.size_label, self.format, self.imported = (_label() for _ in range(4))
        for i, (title, field) in enumerate((
            ("尺寸", self.dimensions), ("文件大小", self.size_label),
            ("格式", self.format), ("导入时间", self.imported),
        )):
            facts.addWidget(_label(title, "detailLabel"), i, 0)
            facts.addWidget(field, i, 1)
        form.addLayout(facts)
        form.addStretch()
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)
        self.hide()

    def _build_source(self, form: QVBoxLayout) -> None:
        self.source_box = QWidget()
        self.source_box.setObjectName("sourceBox")
        self.source_box.setMinimumHeight(34)
        line = QGridLayout(self.source_box)
        line.setContentsMargins(9, 3, 3, 3)
        line.setSpacing(1)
        line.setColumnStretch(1, 1)
        self.source_caption = QLabel("来源")
        self.source_caption.setObjectName("detailLabel")
        self.source_caption.setContentsMargins(0, 0, 10, 0)
        line.addWidget(self.source_caption, 0, 0)
        self.source = _label(wrap=True)
        self.source.setAccessibleName("来源")
        line.addWidget(self.source, 0, 1, Qt.AlignmentFlag.AlignVCenter)
        # Keep the whole text a copy target, including when the URL is wrapped.
        self.copy_source = _SourceButton()
        self.copy_source.edit_requested.connect(partial(self._begin_field, "来源"))
        self.source.installEventFilter(self)
        self.copy_source.setAccessibleName("复制来源")
        self.copy_source.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.copy_source.clicked.connect(lambda: self._copy(self._source, "来源"))
        line.addWidget(self.copy_source, 0, 1)
        self.expand_source = _action("", "sourceTool")
        self.expand_source.setCheckable(True)
        self.expand_source.toggled.connect(self._expand)
        self.open_source = _action("", "sourceTool")
        self.open_source.setIcon(icon("link"))
        self.open_source.setAccessibleName("在默认浏览器中打开来源")
        self.open_source.clicked.connect(self._open_source)
        for col, item in enumerate((self.expand_source, self.open_source), start=2):
            item.setFixedSize(32, 32)
            item.setIconSize(QSize(18, 18))
            line.addWidget(item, 0, col, Qt.AlignmentFlag.AlignTop)
        form.addWidget(self.source_box)
        self.credit = QHBoxLayout()
        self.origin = _label("", "detailAccent")
        self.credit.addWidget(self.origin, 1)
        self.source_action = _action("补充来源")
        self.credit.addWidget(self.source_action)
        self.source_action.clicked.connect(lambda: self.edit_source.emit(self._source))
        form.addLayout(self.credit)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if (isinstance(event, QMouseEvent) and event.type() == QEvent.Type.MouseButtonDblClick
                and event.button() == Qt.MouseButton.LeftButton and obj is self.source):
            self._begin_field("来源")
            return True
        return super().eventFilter(obj, event)

    def _begin_field(self, field: str) -> None:
        if (not self._data or self.inline.saving or not self.isEnabled()
                or (field == "来源" and not self._source_ready)):
            return
        if self.inline.field:
            self.submit_field()
            if self.inline.field:
                return
        view = self._views[field]
        form = self.scroll.widget().layout()
        form.insertWidget(form.indexOf(view), self.inline)
        view.hide()
        if field == "来源":
            self.copy_source.pending.stop()
            self.origin.hide()
            self.source_action.hide()
        self.inline.begin(field, self._data, self._source)
        QTimer.singleShot(0, self, lambda: self.scroll.ensureWidgetVisible(self.inline, 0, 12)
                          if self.inline.field else None)

    def submit_field(self) -> None:
        if not self.inline.field or self.inline.saving or not self._data or not self._target:
            return
        try:
            change = self.inline.change()
        except LibraryError as exc:
            self.inline.fail(str(exc))
            return
        if change is None or change == MetadataPatch():
            self.end_field()
            return
        self.inline.saving = True
        adopting = self.inline.field == "来源" and not self._data.metadata.source_url
        self.save_field.emit(self._target, change, adopting)

    def end_field(self) -> None:
        field = self.inline.field
        if not field:
            return
        self.inline.field = ""
        self.inline.saving = False
        self.inline.hide()
        self.scroll.widget().layout().removeWidget(self.inline)
        self._views[field].show()
        if field == "来源" and self._data:
            self._show_source(self._source, saved=bool(self._data.metadata.source_url))

    def _build_palette(self, form: QVBoxLayout) -> None:
        header = QHBoxLayout()
        self.hint = _label("", "detailLabel")
        self.hint.setMinimumHeight(26)
        header.addWidget(self.hint, 1)
        self.retry = _action("重新提取")
        header.addWidget(self.retry)
        form.addLayout(header)
        form.addWidget(self.collector)
        self.collector.toggle.clicked.connect(self._reveal_palette)
        self.collector.copy_hex.connect(lambda value: self._copy(value, "色值"))
        self.swatches: list[_ColorDot] = []
        for _ in range(MAX_COLORS):
            chip = _ColorDot()
            chip.clicked.connect(lambda checked=False, b=chip: self.filter_color.emit(b.property("hex")))
            chip.copy_requested.connect(lambda value: self._copy(value, "色值"))
            self.collector.strip.addWidget(chip)
            self.swatches.append(chip)

    def _reveal_palette(self, expanded: bool) -> None:
        if expanded:
            QTimer.singleShot(0, self, self._scroll_to_palette)

    def _scroll_to_palette(self) -> None:
        if not self.collector.isVisible() or not self.collector.toggle.isChecked():
            return
        # In short windows keep the disclosure button reachable above the choices.
        bounds = self.collector.geometry()
        bar = self.scroll.verticalScrollBar()
        offset = bounds.bottom() + 4 - self.scroll.viewport().height()
        bar.setValue(min(bounds.top(), max(bar.value(), offset)))

    def _copy(self, text: str, kind: str) -> None:
        if text:
            QApplication.clipboard().setText(text)
            self.title.setText(f"已复制{kind}")
            self._feedback.start(1400)

    def show_palette(self, message: str, palette: tuple[ColorSwatch, ...], failed: bool = False) -> None:
        if self._target is None:
            return
        self.hint.setText(message)
        self.hint.setVisible(not palette)
        self.retry.setVisible(failed)
        self.collector.display(self._target[1], self.name.text(), palette)
        for i, chip in enumerate(self.swatches):
            chip.setVisible(i < len(palette))
            if i < len(palette):
                chip.display(palette[i])

    def _show_matches(self, index: QModelIndex) -> None:
        hits = self._model.asset(index.row()).matched_colors if index.isValid() else ()
        self.matches.setVisible(bool(hits))
        if not hits:
            self.matches.clear()
            return
        # All colors are validated #RRGGBB values, independent of user-entered names.
        rows = []
        for condition, hit in zip(self._model.query.color_ranges, hits, strict=True):
            target = condition.color.hex
            rows.append(
                f'<tr><td bgcolor="{target}" width="12"></td><td>{target}</td>'
                f'<td bgcolor="{hit.hex}" width="12"></td><td>{hit.hex}</td>'
                f'<td align="right">{hit.weight:.2%}</td></tr>'
            )
        self.matches.setText(
            '<table width="100%" cellspacing="5" cellpadding="0">'
            '<tr><td colspan="2">目标色</td><td colspan="2">命中色</td>'
            '<td align="right">可见占比</td></tr>' + "".join(rows) + "</table>"
        )

    def select(self, index: QModelIndex, count: int, scope: str, *, refresh: bool = False) -> bool:
        """Invalidate old results synchronously, including when Qt resets the whole model."""
        library = self._model.library
        target = (library, self._model.asset(index.row()).id) if library and index.isValid() else None
        self.edit.setVisible(count > 0)
        self.edit.setText("批量编辑" if count > 1 else "编辑")
        self.summary.setVisible(target is None)
        self.scroll.setVisible(target is not None)
        if not target:
            self.summary.setText(
                f"已选 {count} 张素材\n\n单选查看主色\n可批量编辑标签、评分和出处" if count
                else f"{scope}    ·    {self._model.total} 张\n\n选择一张素材查看详情"
            )
        self._row = index.row() if target else None
        self._show_matches(index)
        if target == self._target and not (refresh and target):
            return False
        if self.inline.field and not self.inline.saving and self.isEnabled():
            self.submit_field()
        self.end_field()
        self._revision += 1
        self._delay.stop()
        self.tasks.pool.clear()
        if target != self._target:
            self.collector.display(None, "", ())
            self._feedback.stop()
            self.title.setText("素材详情")
            self.scroll.verticalScrollBar().setValue(0)
            self.preview.setText("正在读取预览…" if target else "")
        self._target = target
        self._clear_fields()
        if target:
            self.name.display(index.data(), editable_name(index.data()))
            self._thumbnail()
            self._delay.start(55)
        return True

    def _clear_fields(self) -> None:
        self._data = None
        self._source_ready = False
        self.copy_source.pending.stop()
        for field in (self.name, self.author, self.note, self.tags, self.rating, self.dimensions,
                      self.size_label, self.format, self.imported):
            field.clear()
            field.setToolTip("")
        self._source = ""
        self._url = QUrl()
        self.open_source.hide()
        self.open_source.setEnabled(False)
        self.open_source.setToolTip("")
        self.source_caption.hide()
        self.source_box.show()
        self.origin.clear()
        self.origin.hide()
        self.expand_source.setChecked(False)
        self.expand_source.hide()
        self.copy_source.hide()
        self.copy_source.setToolTip("")
        self.source_action.hide()
        self.source.setText("正在读取…" if self._target else "")
        self.unfiled.hide()
        for item in self.folder_buttons:
            self.folders.removeWidget(item)
            item.hide()
            item.deleteLater()
        self.folder_buttons.clear()

    @Slot(QModelIndex)
    def _thumbnail_ready(self, index: QModelIndex) -> None:
        if index.row() == self._row:
            self._thumbnail()

    @Slot()
    def _thumbnail(self) -> None:
        # Reuse the grid's bounded cache, pending requests, and failure states.
        if self._row is None or not self._target:
            return
        index = self._model.index(self._row)
        if not index.isValid() or self._model.asset(self._row).id != self._target[1]:
            return
        tile = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(tile, QPixmap):
            scale = self.devicePixelRatioF()
            preview = tile.scaled(
                round(258 * scale), round(154 * scale), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            preview.setDevicePixelRatio(scale)
            self.preview.setPixmap(preview)
        elif index.data(Qt.ItemDataRole.UserRole):
            self.preview.setText("无法读取预览")

    def _read(self) -> None:
        if self._target:
            self.tasks.start((self._revision, self._target, "details"), partial(read_details, *self._target))

    @Slot(object, object, str)
    def _finished(self, key: tuple, result: object, error: str) -> None:
        revision, target, kind = key
        if revision != self._revision or target != self._target or target[0] != self._model.library:
            return
        if kind == "source":
            self._show_source(result if isinstance(result, str) else "", saved=False)
        elif isinstance(result, AssetDetails):
            self._populate(result)
            if result.metadata.source_url:
                self._show_source(result.metadata.source_url, saved=True)
            else:
                # A slow or unreadable original must not delay the saved fields.
                self.tasks.start((revision, target, "source"), partial(embedded_source, target[0], result.asset))
        else:
            self.source.setText(error or "详情读取失败，请刷新后重试。")

    def _show_source(self, value: str, *, saved: bool) -> None:
        self._source_ready = True
        self.expand_source.setChecked(False)
        self._source = value
        self._url = QUrl(source_web_url(value) or "", QUrl.ParsingMode.StrictMode)
        can_open = self._url.isValid() and bool(self._url.host())
        self.source_box.show()
        self.source_caption.setVisible(not can_open)
        self.source.setCursor(Qt.CursorShape.IBeamCursor)
        self.open_source.setVisible(can_open)
        self.open_source.setEnabled(can_open)
        preview = escape(value if len(value) <= 180 else value[:179] + "…")
        if can_open:
            self.open_source.setToolTip(f"<qt>在默认浏览器中打开来源<br>{preview}</qt>")
        self.origin.setText("来自图片元数据" if value and not saved else "来源")
        self.origin.setVisible(bool(value) and not saved)
        if not saved:
            if value and self.credit.indexOf(self.source_action) < 0:
                self.credit.addWidget(self.source_action)
            elif not value and self.source_box.layout().indexOf(self.source_action) < 0:
                self.source_box.layout().addWidget(self.source_action, 0, 4)
        self.source_action.setVisible(not saved)
        self.source_action.setText("采用" if value else "补充来源")
        self.copy_source.setVisible(bool(value))
        self.copy_source.setToolTip(f"<qt>单击复制 · 双击编辑来源<br>{preview}</qt>")
        self.source.setToolTip("双击添加来源")
        self.expand_source.setVisible(
            self.source.fontMetrics().horizontalAdvance(value) > self._source_width() or "\n" in value
        )
        self._expand(False)

    def _source_width(self) -> int:
        # Reserve the scrollbar even when the selection fits, so elision stays stable.
        line = self.source_box.layout()
        margins = self.scroll.widget().layout().contentsMargins() + line.contentsMargins()
        width = self.width() - margins.left() - margins.right() - self.scroll.verticalScrollBar().sizeHint().width()
        if not self.source_caption.isHidden():
            width -= self.source_caption.sizeHint().width() + line.spacing()
        if not self.open_source.isHidden():
            width -= self.open_source.width() + line.spacing()
        return width - 2

    def _expand(self, expanded: bool) -> None:
        action = "收起来源" if expanded else "展开完整来源"
        self.expand_source.setAccessibleName(action)
        self.expand_source.setToolTip(action)
        self.expand_source.setIcon(icon("up" if expanded else "down", "#a6a8b5"))
        text = self._source or "未记录"
        if not expanded and not self.expand_source.isHidden():
            width = self._source_width() - self.expand_source.width() - self.source_box.layout().spacing()
            text = self.source.fontMetrics().elidedText(
                " ".join(text.splitlines()), Qt.TextElideMode.ElideRight, width
            )
        self.source.setText(text)

    def _open_source(self) -> None:
        if not self._url.isValid() or not self._url.host():
            return
        if not QDesktopServices.openUrl(self._url):
            self.title.setText("无法打开来源")
            self._feedback.start(2400)

    def _populate(self, details: AssetDetails) -> None:
        self._data = details
        data, asset = details.metadata, details.asset
        self.name.display(asset.image.name, editable_name(asset.image.name))
        self.author.display(data.author or "")
        self.note.display(data.note or "", note_preview(data.note or ""))
        self.tags.display("  ·  ".join(data.tags))
        self.unfiled.setVisible(not details.folders)
        for folder in details.folders:
            item = button("", "folder", "detailFolder")
            display = item.fontMetrics().elidedText(folder.path, Qt.TextElideMode.ElideMiddle, 214)
            item.setText(display.replace("&", "&&"))
            item.setToolTip(f"<qt>打开 {escape(folder.path)}</qt>")
            item.setAccessibleName(f"打开文件夹 {folder.path}")
            item.clicked.connect(lambda checked=False, key=folder.id: self.navigate.emit(key))
            self.folders.addWidget(item)
            self.folder_buttons.append(item)
        self.rating.display("★ " * data.rating + f"  {data.rating} 星" if data.rating else "")
        self.dimensions.setText(f"{asset.image.width} × {asset.image.height} px")
        self.size_label.setText(QLocale(QLocale.Language.English).formattedDataSize(asset.image.byte_size))
        self.size_label.setToolTip(f"{asset.image.byte_size:,} 字节")
        self.format.setText(asset.image.format)
        self.imported.setText(
            asset.imported_at.astimezone().strftime("%Y-%m-%d  %H:%M") if asset.imported_at else "未记录"
        )
