"""Review one perceptual match at a time, with no implicit choice of a keeper."""

from functools import partial
from threading import Event
from uuid import UUID

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from iris.domain.assets import Asset
from iris.domain.duplicates import DuplicatePair, DuplicateReport
from iris.domain.library import Library, LibraryError
from iris.services import AssetService, ImageService, Raster, TrashService
from iris.services.duplicates import DuplicateService
from iris.ui.controls import button
from iris.ui.preview import Canvas
from iris.ui.search import Choice
from iris.ui.tasks import Tasks, pixmap


def _read_pair(library: Library, pair: DuplicatePair) -> tuple[tuple[Asset, Raster], ...]:
    assets = AssetService(library).get_assets((pair.left, pair.right))
    if len(assets) != 2:
        raise LibraryError("素材已变化，请重新扫描。")
    images = ImageService(library)
    return tuple((asset, images.comparison(asset.id)) for asset in assets)


class _Card(QWidget):
    def __init__(self, side: str) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("compareCard")
        self.asset: Asset | None = None
        self.side = side
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        self.name = QLabel()
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.canvas = Canvas()
        self.canvas.setAccessibleName(side + "图，滚轮缩放，拖动平移")
        layout.addWidget(self.name)
        layout.addWidget(self.info)
        layout.addWidget(self.canvas, 1)
        row = QHBoxLayout()
        reset = QPushButton("适应窗口")
        reset.setObjectName("flat")
        reset.clicked.connect(self.canvas.fit)
        self.move = button("移入回收站…", "trash", "danger")
        self.move.setAccessibleName(f"将{side}图移入回收站")
        row.addWidget(reset)
        row.addStretch()
        row.addWidget(self.move)
        layout.addLayout(row)

    def display(self, asset: Asset, raster: Raster) -> None:
        self.asset = asset
        image = asset.image
        self.name.setText(self.fontMetrics().elidedText(
            image.name, Qt.TextElideMode.ElideMiddle, self.width() - 32,
        ))
        self.name.setToolTip(f"{image.name}\nSHA-256  {image.sha256}")
        self.info.setText(
            f"{image.width} × {image.height}    {image.format}    {image.byte_size / 1024:,.1f} KiB"
            f"    ·    {image.sha256[:8]}"
        )
        self.canvas.scene().clear()
        item = self.canvas.scene().addPixmap(pixmap(raster))
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.canvas.setSceneRect(item.boundingRect())
        self.canvas.fit()


class DuplicateDialog(QDialog):
    progress = Signal(str, int, int)

    def __init__(self, parent: QWidget, library: Library) -> None:
        super().__init__(parent)
        self.setWindowTitle("查找近似重复图片")
        self.resize(930, 640)
        self.setMinimumSize(760, 450)
        self.library = library
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)
        self._action = ""
        self._stop = Event()
        self._closing = False
        self._pairs: tuple[DuplicatePair, ...] = ()
        self._position = 0
        self.moved_ids: list[UUID] = []
        self.protected: set[UUID] = set()
        self.stale = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(12)
        head = QHBoxLayout()
        title = QLabel("近似重复")
        title.setObjectName("editTitle")
        head.addWidget(title)
        head.addStretch()
        head.addWidget(QLabel("最大指纹差异"))
        self.threshold = Choice("最大指纹差异", 86, [(f"{n} 位", n) for n in range(17)])
        self.threshold.setCurrentIndex(6)
        self.threshold.setToolTip("比较 64 位感知指纹，差异越小越相似。0 位也可能是不同图片。")
        self.threshold.currentIndexChanged.connect(self._reset)
        self.scan = button("扫描全库", "compare", "primary")
        self.scan.clicked.connect(self._scan)
        self.cancel = QPushButton("取消扫描")
        self.cancel.clicked.connect(self._cancel)
        self.cancel.hide()
        for control in (self.threshold, self.scan, self.cancel):
            head.addWidget(control)
        layout.addLayout(head)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.details = QPushButton("失败详情")
        self.details.setObjectName("flat")
        self.details.clicked.connect(self._show_failures)
        self._failures: tuple[str, ...] = ()
        summary = QHBoxLayout()
        summary.addWidget(self.status, 1)
        summary.addWidget(self.details)
        layout.addLayout(summary)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(5)
        self.bar.setTextVisible(False)
        self.bar.hide()
        layout.addWidget(self.bar)
        self.stack = QStackedWidget()
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.stack.addWidget(self.message)
        self.cards = QWidget()
        row = QHBoxLayout(self.cards)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(14)
        self.left, self.right = _Card("左"), _Card("右")
        for card in (self.left, self.right):
            row.addWidget(card, 1)
            card.move.clicked.connect(partial(self._move, card))
        self.stack.addWidget(self.cards)
        layout.addWidget(self.stack, 1)
        nav = QHBoxLayout()
        self.previous = button("上一对", "prev")
        self.next = button("下一对", "next")
        self.previous.clicked.connect(lambda: self._show_pair(self._position - 1))
        self.next.clicked.connect(lambda: self._show_pair(self._position + 1))
        self.position = QLabel()
        self.distance = QLabel()
        self.distance.setObjectName("compareDistance")
        for control in (self.previous, self.position, self.next, self.distance):
            nav.addWidget(control)
        nav.addStretch()
        self.close_button = QPushButton("关闭")
        self.close_button.clicked.connect(self.reject)
        nav.addWidget(self.close_button)
        layout.addLayout(nav)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        QShortcut(QKeySequence("Left"), self, activated=self.previous.click)
        QShortcut(QKeySequence("Right"), self, activated=self.next.click)
        self._reset()

    def _reset(self) -> None:
        self._pairs = ()
        self._failures = ()
        self.details.hide()
        self._busy("")
        self.status.setText("扫描全部已导入的素材，跳过回收站。首次扫描会在本地生成图片指纹。")
        self._message("点击「扫描全库」查找缩放、压缩等产生的相似图片。\n\n"
                      "候选需要逐对核对。只有你确认的图片才会移入回收站。")

    def _message(self, text: str) -> None:
        self.message.setText(text)
        self.stack.setCurrentWidget(self.message)
        for card in (self.left, self.right):
            card.asset = None
            card.canvas.scene().clear()

    def _busy(self, action: str) -> None:
        self._action = action
        self.scan.setVisible(action != "scan")
        self.cancel.setVisible(action == "scan")
        self.bar.setVisible(action == "scan")
        for widget in (self.scan, self.threshold, self.cards, self.details):
            widget.setEnabled(not action)
        self.previous.setEnabled(not action and 0 < self._position < len(self._pairs))
        self.next.setEnabled(not action and self._position + 1 < len(self._pairs))
        for widget in (self.previous, self.position, self.next, self.distance):
            widget.setVisible(bool(self._pairs))

    def _scan(self) -> None:
        self._reset()
        self._stop = Event()
        self._busy("scan")
        self.cancel.setEnabled(True)
        self.bar.setRange(0, 0)
        self._message("正在读取全库图片指纹…")
        self.tasks.start("scan", partial(
            DuplicateService(self.library).scan, threshold=self.threshold.currentData(),
            cancel=self._stop, on_progress=self.progress.emit,
        ))

    def _cancel(self) -> None:
        self._stop.set()
        self.cancel.setEnabled(False)
        self.message.setText("正在停止扫描…")

    @Slot(str, int, int)
    def _progress(self, stage: str, done: int, total: int) -> None:
        if self._action == "scan" and not self._stop.is_set():
            self.bar.setRange(0, max(total, 1))
            self.bar.setValue(done)
            label = "生成图片指纹" if stage == "hash" else "比较图片指纹"
            self.message.setText(f"{label}    {done} / {total}")

    def _show_pair(self, index: int) -> None:
        if self._action or not 0 <= index < len(self._pairs):
            return
        self._position = index
        pair = self._pairs[index]
        self.position.setText(f"  {index + 1} / {len(self._pairs)}  ")
        self.distance.setText(f"指纹差异 {pair.distance} 位")
        self._message("正在核验并读取两张原图…")
        self._busy("read")
        self.tasks.start("read", partial(_read_pair, self.library, pair))

    def _show_failures(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("未完成指纹提取的图片")
        layout = QVBoxLayout(dialog)
        info = QPlainTextEdit()
        info.setReadOnly(True)
        info.setPlainText("\n".join(self._failures))
        layout.addWidget(info)
        dialog.resize(520, 320)
        dialog.exec()
        dialog.deleteLater()

    def _confirm(self, side: str, asset: Asset) -> bool:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("确认移入回收站")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"将{side}图「{asset.image.name}」移入回收站？")
        dialog.setInformativeText(f"SHA-256 前八位为 {asset.image.sha256[:8]}。另一张图片会保留。"
                                  "如需撤销，可从回收站恢复。")
        move = dialog.addButton("移入回收站", QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        accepted = dialog.clickedButton() == move
        dialog.deleteLater()
        return accepted

    @property
    def moved(self) -> int:
        return len(self.moved_ids)

    def _move(self, card: _Card) -> None:
        selected = card.asset
        keep = (self.left if card is self.right else self.right).asset
        if self._action or not selected or not keep:
            return
        if selected.id in self.protected:
            self.status.setText("请先保存参考板或移出刚添加的图片，再将素材移至回收站。")
            return
        if not self._confirm(card.side, selected):
            return
        self._busy("move")
        self.status.setText("正在核验两张原图并移入回收站…")
        self.tasks.start(selected.id, partial(
            TrashService(self.library).move_duplicate, selected, keep, confirmed=True,
        ))

    @Slot(object, object, str)
    def _finished(self, key: object, result: object, error: str) -> None:
        self._busy("")
        if isinstance(key, UUID) and not error:
            self.moved_ids.append(key)
        if error and key != "scan":
            self.stale = True
        if self._closing:
            super().reject()
            return
        if error:
            self._message(error)
            self.status.setText("操作未完成。请核对原图后重新扫描。")
        elif isinstance(result, DuplicateReport):
            self._failures = result.failures
            self.details.setVisible(bool(self._failures))
            if result.cancelled or self._stop.is_set():
                self._message("扫描已停止。再次扫描将复用已完成的指纹。")
                return
            self._pairs = result.pairs
            summary = f"已比较 {result.scanned} 张，发现 {result.total} 对候选"
            if len(self._pairs) < result.total:
                summary += f"，展示差异最小的 {len(self._pairs)} 对"
            if self._failures:
                summary += f"，失败 {len(self._failures)} 张"
            self.status.setText(summary + "。请核对画面，滚轮可缩放。")
            if self._pairs:
                self._show_pair(0)
            else:
                self._message("当前条件下没有近似重复候选。")
        elif isinstance(key, UUID):
            self._pairs = tuple(p for p in self._pairs if key not in (p.left, p.right))
            self.status.setText(f"已移入回收站 {self.moved} 张。已移除相关候选对。")
            if self._pairs:
                self._show_pair(min(self._position, len(self._pairs) - 1))
            else:
                self._busy("")
                self._message("本次展示的候选已处理。可重新扫描或关闭窗口。")
        elif isinstance(result, tuple):
            self.stack.setCurrentWidget(self.cards)
            for card, data in zip((self.left, self.right), result, strict=True):
                card.display(*data)

    def reject(self) -> None:
        if self._action:
            self._closing = True
            self._stop.set()
            self.setEnabled(False)
            return
        super().reject()
