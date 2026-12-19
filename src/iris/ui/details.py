"""Selection-bound inspector. Only the GUI thread touches widgets and thumbnail pixmaps."""

from functools import partial
from html import escape
from uuid import UUID

from PySide6.QtCore import QLocale, QModelIndex, QRect, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from iris.domain.colors import MAX_COLORS, ColorSwatch
from iris.domain.library import Library
from iris.services.details import AssetDetails, read_details
from iris.services.provenance import embedded_source
from iris.ui.asset_model import AssetModel
from iris.ui.controls import button
from iris.ui.style import icon
from iris.ui.tasks import Tasks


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

    def __init__(self, model: AssetModel) -> None:
        super().__init__()
        self.setObjectName("inspector")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(302)
        self._model = model
        self._row: int | None = None
        self._revision = 0
        self._target: tuple[Library, UUID] | None = None
        self._source = ""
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
        self._build_palette(form)
        _divider(form)
        self.name = _label("", "detailTitle", wrap=True)
        form.addWidget(self.name)
        self.author = _label(wrap=True)
        author = QHBoxLayout()
        author.addWidget(_label("作者", "detailLabel"), 1)
        author.addWidget(self.author, 4)
        form.addLayout(author)
        source_row = QHBoxLayout()
        source_row.setSpacing(3)
        source_row.addWidget(_label("来源", "detailLabel"), 1)
        self.expand_source = _action("展开")
        self.expand_source.setCheckable(True)
        self.expand_source.toggled.connect(self._expand)
        self.copy_source = _action("复制")
        self.copy_source.setAccessibleName("复制来源")
        self.copy_source.clicked.connect(lambda: self._copy(self._source, "来源"))
        self.source_action = _action("补充来源")
        self.source_action.clicked.connect(lambda: self.edit_source.emit(self._source))
        for item in (self.expand_source, self.copy_source, self.source_action):
            source_row.addWidget(item)
        form.addLayout(source_row)
        self.origin = _label("", "detailAccent")
        self.source = _label(wrap=True)
        form.addWidget(self.origin)
        form.addWidget(self.source)
        form.addWidget(_label("备注", "detailLabel"))
        self.note = _label(wrap=True)
        form.addWidget(self.note)
        _divider(form)
        form.addWidget(_label("标签", "detailLabel"))
        self.tags = _label(wrap=True)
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
        facts = QGridLayout()
        facts.setColumnMinimumWidth(0, 76)
        facts.setColumnStretch(1, 1)
        self.rating, self.dimensions, self.size_label, self.format, self.imported = (
            _label() for _ in range(5)
        )
        for i, (title, field) in enumerate((
            ("评分", self.rating), ("尺寸", self.dimensions), ("文件大小", self.size_label),
            ("格式", self.format), ("导入时间", self.imported),
        )):
            facts.addWidget(_label(title, "detailLabel"), i, 0)
            facts.addWidget(field, i, 1)
        form.addLayout(facts)
        form.addStretch()
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)
        self.hide()

    def _build_palette(self, form: QVBoxLayout) -> None:
        self.hint = _label("", "detailLabel")
        form.addWidget(self.hint)
        self.strip = QHBoxLayout()
        self.strip.setSpacing(1)
        form.addLayout(self.strip)
        self.codes = QGridLayout()
        self.codes.setSpacing(1)
        form.addLayout(self.codes)
        self.swatches: list[QPushButton] = []
        self.copies: list[QPushButton] = []
        for i in range(MAX_COLORS):
            chip = _action("", "strip")
            chip.setMinimumWidth(4)
            chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            chip.clicked.connect(lambda checked=False, b=chip: self.filter_color.emit(b.property("hex")))
            self.strip.addWidget(chip)
            self.swatches.append(chip)
            copy = _action("", "detailHex")
            copy.clicked.connect(lambda checked=False, b=chip: self._copy(b.property("hex"), "色值"))
            self.codes.addWidget(copy, i // 2, i % 2)
            self.copies.append(copy)

    def _copy(self, text: str, kind: str) -> None:
        if text:
            QApplication.clipboard().setText(text)
            self.title.setText(f"已复制{kind}")
            self._feedback.start(1400)

    def show_palette(self, message: str, palette: tuple[ColorSwatch, ...]) -> None:
        if self._target is None:
            return
        self.hint.setText("主色    ·    点色条筛选，点色值复制" if palette else message)
        for i, (chip, copy) in enumerate(zip(self.swatches, self.copies, strict=True)):
            chip.setVisible(i < len(palette))
            copy.setVisible(i < len(palette))
            if i >= len(palette):
                continue
            color = palette[i]
            self.strip.setStretch(i, max(1, round(color.weight * 10000)))
            chip.setProperty("hex", color.hex)
            chip.setStyleSheet(
                f"QWidget#inspector QPushButton#strip {{ background: {color.hex}; "
                "border: 1px solid rgba(255,255,255,30); padding: 0; min-height: 18px; border-radius: 3px; }"
                "QWidget#inspector QPushButton#strip:hover, QWidget#inspector QPushButton#strip:focus "
                "{ border-color: white; }"
            )
            chip.setAccessibleName(f"按 {color.hex} 筛选")
            chip.setToolTip(f"{color.hex}   {color.weight:.2%}   ·   点击筛选")
            copy.setIcon(icon("swatch", color.hex))
            percent = f"{color.weight:.0%}" if color.weight >= .01 else "<1%"
            copy.setText(f"{color.hex}  {percent}")
            copy.setAccessibleName(f"复制 {color.hex}")
            copy.setToolTip(f"复制 {color.hex}    ·    占比 {color.weight:.2%}")
        if palette:
            columns = 1 if any(b.sizeHint().width() > 130 for b in self.copies[:len(palette)]) else 2
            for i, item in enumerate(self.copies):
                self.codes.removeWidget(item)
                self.codes.addWidget(item, i // columns, i % columns)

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
                f"已选 {count} 张素材\n\n可批量编辑标签、评分和出处" if count
                else f"{scope}    ·    {self._model.total} 张\n\n选择一张素材查看详情"
            )
        self._row = index.row() if target else None
        if target == self._target and not (refresh and target):
            return False
        self._revision += 1
        self._delay.stop()
        self.tasks.pool.clear()
        if target != self._target:
            self._feedback.stop()
            self.title.setText("素材详情")
            self.scroll.verticalScrollBar().setValue(0)
            self.preview.setText("正在读取预览…" if target else "")
        self._target = target
        self._clear_fields()
        if target:
            self.name.setText(index.data())
            self._thumbnail()
            self._delay.start(55)
        return True

    def _clear_fields(self) -> None:
        for field in (self.name, self.author, self.note, self.tags, self.rating, self.dimensions,
                      self.size_label, self.format, self.imported):
            field.clear()
        self._source = ""
        self.origin.clear()
        self.origin.hide()
        self.expand_source.setChecked(False)
        self.expand_source.hide()
        self.copy_source.hide()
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
        self._source = value
        self.origin.setText("来自图片元数据" if value and not saved else "")
        self.origin.setVisible(bool(value and not saved))
        self.source_action.setVisible(not saved)
        self.source_action.setText("采用" if value else "补充来源")
        self.copy_source.setVisible(bool(value))
        self.expand_source.setVisible(self.source.fontMetrics().horizontalAdvance(value) > 258)
        self._expand(False)

    def _expand(self, expanded: bool) -> None:
        self.expand_source.setText("收起" if expanded else "展开")
        text = self._source or "未记录"
        if not expanded:
            text = self.source.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 258)
        self.source.setText(text)

    def _populate(self, details: AssetDetails) -> None:
        data, asset = details.metadata, details.asset
        self.name.setText(asset.image.name)
        self.author.setText(data.author or "未记录")
        self.note.setText(data.note or "未记录")
        self.tags.setText("  ·  ".join(data.tags) or "无标签")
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
        self.rating.setText("★ " * data.rating + f"  {data.rating} 星" if data.rating else "未评分")
        self.dimensions.setText(f"{asset.image.width} × {asset.image.height} px")
        self.size_label.setText(QLocale(QLocale.Language.English).formattedDataSize(asset.image.byte_size))
        self.size_label.setToolTip(f"{asset.image.byte_size:,} 字节")
        self.format.setText(asset.image.format)
        self.imported.setText(
            asset.imported_at.astimezone().strftime("%Y-%m-%d  %H:%M") if asset.imported_at else "未记录"
        )
