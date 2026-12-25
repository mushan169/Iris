"""Explicit offline AI controls with one serialized model session per window."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from threading import Event
from uuid import UUID

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from iris.domain.assets import Asset, AssetQuery
from iris.domain.library import Library, LibraryError
from iris.services import AssetService, EmbeddingProgress, ImageService, Raster, RegionQuery, TagSuggestion
from iris.services.ai import AISession, AISettings, DeviceUnavailableError
from iris.ui.controls import button
from iris.ui.search import Choice
from iris.ui.style import icon
from iris.ui.tasks import ModelTasks


@dataclass(frozen=True, slots=True)
class _Result:
    progress: EmbeddingProgress
    device: str
    ranking: tuple[tuple[Asset, float], ...] = ()
    suggestions: tuple[TagSuggestion, ...] = ()
    thumbnail: Raster | None = None
    region: RegionQuery | None = None


def _work(
    session: AISession, library: Library, settings: AISettings, stop: Event,
    report: Callable[[EmbeddingProgress], None], action: str,
    source: str | UUID | Path | RegionQuery | None, query: AssetQuery, folder: UUID | None, limit: int,
) -> _Result | DeviceUnavailableError | None:
    if stop.is_set():
        return None
    try:
        if action in ("index", "retry"):
            progress = session.index(
                library, settings, retry=action == "retry", cancel=stop, on_progress=report,
            )
            return _Result(progress, session.active_device)
        if action == "suggest" and isinstance(source, UUID):
            tags = session.suggest_tags(library, settings, source, cancel=stop)
            if stop.is_set():
                return None
            image = ImageService(library).thumbnail(source, "medium") if tags else None
            return _Result(
                session.status(library, settings), session.active_device,
                suggestions=tags, thumbnail=image,
            )
        ranking = ()
        region = source if isinstance(source, RegionQuery) else None
        if action == "region":
            # A first request from the viewer may have no prior model or index check.
            progress = session.status(library, settings)
            if stop.is_set():
                return None
            if not progress.completed:
                return _Result(progress, session.active_device)
            # Restore valid controls even if the first on-demand encoding fails.
            report(progress)
        if action in ("search", "region") and source is not None:
            if isinstance(source, str):
                # Recheck coverage on the model worker, including imports since the bar opened.
                progress = session.status(library, settings)
                if stop.is_set():
                    return None
                if progress.unindexed or progress.queued:
                    report(progress)
                    progress = session.index(
                        library, settings, retry=False, cancel=stop, on_progress=report,
                    )
                if stop.is_set():
                    return None
                if not progress.completed:
                    report(progress)
                    raise LibraryError("没有可检索的图片，请检查原图或重试索引。")
            hits = session.search(
                library, settings, source, query=query, folder_id=folder, top_k=limit, cancel=stop,
            )
            if stop.is_set():
                return None
            scores = {hit.asset_id: hit.score for hit in hits}
            assets = AssetService(library).get_assets(tuple(scores), color_ranges=query.color_ranges)
            ranking = tuple((asset, scores[asset.id]) for asset in assets)
        return _Result(session.status(library, settings), session.active_device, ranking, region=region)
    except DeviceUnavailableError as exc:
        # Pass a message without retaining the inference traceback or GPU tensors.
        return DeviceUnavailableError(str(exc))


class AIBar(QWidget):
    searching = Signal()
    results = Signal(object)
    region_status = Signal(bool, str)
    board_requested = Signal(object, object)
    tags_ready = Signal(object, object, object)
    cleared = Signal()
    progress = Signal(object, object)
    PROMPT = "描述想找的画面，例如「夕阳下的帆船」"

    def __init__(self, filters: Callable[[], tuple[AssetQuery, UUID | None]]) -> None:
        super().__init__()
        self.setObjectName("aiBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._filters = filters
        self._session = AISession()
        self.tasks = ModelTasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)
        self._delay = QTimer(self, singleShot=True, interval=220)
        self._delay.timeout.connect(lambda: self._start("search"))
        self._stop = Event()
        self._action = ""
        self._counts: EmbeddingProgress | None = None
        self._library: Library | None = None
        self.selected: Asset | None = None
        self.source: str | Path | UUID | RegionQuery | None = None
        self._device = ""

        box = QVBoxLayout(self)
        box.setContentsMargins(22, 9, 22, 8)
        box.setSpacing(5)
        inputs, tools = QHBoxLayout(), QHBoxLayout()
        for row in (inputs, tools):
            row.setSpacing(8)
            box.addLayout(row)
        self.text = QLineEdit()
        self.text.setPlaceholderText(self.PROMPT)
        self.text.setAccessibleName("AI 画面描述")
        self.text.setClearButtonEnabled(True)
        self.text.addAction(icon("spark", "#c6b7ff"), QLineEdit.ActionPosition.LeadingPosition)
        self.submit = button("语义搜索", "search", "primary")
        self.similar = button("查找相似", "image")
        self.similar.setToolTip("选中一张素材，用它查找其他相似图片")
        self.suggest = button("标签建议", "tag")
        self.suggest.setToolTip("单选一张图获取本地标签建议，无需预先建索引。确认后才会添加。")
        self.file = button("库外图片", "folder")
        self.file.setToolTip("选择一张参考图，不导入素材库")
        self.limit = Choice("最多返回", 90, [("前 20 张", 20), ("前 50 张", 50), ("前 100 张", 100)])
        self.clear = QPushButton("清除 AI")
        self.clear.setObjectName("flat")
        self.clear.setToolTip("退出相似度排序，保留关键词和筛选")
        inputs.addWidget(self.text, 1)
        for widget in (self.submit, self.similar, self.suggest, self.file, self.limit, self.clear):
            inputs.addWidget(widget)

        self.model = Choice("检索模型", 152, [
            ("Chinese-CLIP", "chinese"), ("CLIP", "clip"), ("Qwen3-VL 2B", "qwen"),
        ])
        self.model.setItemData(
            2, "Qwen3-VL-Embedding-2B · 首次文本搜索会单独建立索引，建议使用 CUDA",
            Qt.ItemDataRole.ToolTipRole,
        )
        self.device = Choice("推理设备", 98, [("自动设备", "auto"), ("CPU", "cpu"), ("CUDA", "cuda")])
        self.status = QLabel()
        self.status.setMinimumWidth(0)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setObjectName("aiStatus")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(78, 5)
        self.bar.hide()
        self.region_board = button("原选区上板", "board")
        self.region_board.setAccessibleName("将局部搜图的原选区放入参考板")
        self.region_board.clicked.connect(self._place_region)
        self.index = QPushButton("更新索引")
        self.index.setToolTip("为全库尚未索引的素材补齐当前模型的向量")
        self.retry = QPushButton("重试")
        self.retry.setToolTip("仅重试失败和取消的任务，每张图每个模型最多运行三次")
        self.cpu = QPushButton("切换 CPU")
        self.cpu.hide()
        self.cancel = QPushButton("取消")
        for widget in (self.model, self.device, self.status, self.region_board, self.bar, self.cpu,
                       self.index, self.retry, self.cancel):
            tools.addWidget(widget, 1 if widget is self.status else 0)
        self.submit.clicked.connect(self._by_text)
        self.text.returnPressed.connect(self._by_text)
        self.text.textChanged.connect(self._controls)
        self.text.textEdited.connect(self._edited)
        self.similar.clicked.connect(self._by_asset)
        self.suggest.clicked.connect(lambda: self._start("suggest"))
        self.file.clicked.connect(self._by_file)
        self.limit.currentIndexChanged.connect(lambda: self.repeat())
        self.clear.clicked.connect(self.clear_search)
        self.model.currentIndexChanged.connect(self._settings_changed)
        self.device.currentIndexChanged.connect(self._settings_changed)
        self.cpu.clicked.connect(lambda: self.device.setCurrentIndex(self.device.findData("cpu")))
        self.index.clicked.connect(lambda: self._index(False))
        self.retry.clicked.connect(lambda: self._index(True))
        self.cancel.clicked.connect(self._cancel)
        esc = QShortcut(QKeySequence("Esc"), self, activated=self.clear_search)
        esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._controls()
        self.hide()

    def activate(self, library: Library) -> None:
        self._library = library
        self.show()
        self._settings_changed()
        self.text.setFocus()

    def dismiss(self) -> None:
        self._invalidate()
        self._library = None
        self._counts = None
        self._device = ""
        self.source = None
        self.text.clear()
        self.text.setPlaceholderText(self.PROMPT)
        self._controls()
        self.hide()
        self.tasks.start(None, self._session.close)

    def selection(self, selected: Asset | None) -> None:
        if selected != self.selected:
            self.cancel_suggestions()
        self.selected = selected
        self._controls()

    def _settings_changed(self) -> None:
        self._invalidate()
        self._counts = None
        self._device = ""
        self.cpu.hide()
        self._edited()
        self.refresh()

    def refresh(self) -> None:
        if self._library and self._action in ("", "status") and self.source is None:
            self._start("status")

    def _controls(self) -> None:
        busy = bool(self._action)
        available = not busy and self._counts is not None
        counts = self._counts or EmbeddingProgress()
        ready = available and counts.completed > 0
        searchable = available and bool(counts.completed or counts.unindexed or counts.queued)
        self.submit.setEnabled(searchable and bool(self.text.text().strip()))
        self.similar.setEnabled(ready and self.selected is not None)
        self.suggest.setEnabled(available and self.selected is not None)
        self.file.setEnabled(ready)
        region_search = isinstance(self.source, RegionQuery)
        self.region_board.setVisible(region_search)
        self.region_board.setEnabled(region_search and not busy)
        self.clear.setEnabled(self.source is not None or bool(self.text.text()))
        self.index.setEnabled(available and bool(counts.unindexed or counts.queued))
        self.retry.setEnabled(available and bool(counts.failed or counts.cancelled))
        self.retry.setVisible(bool(counts.failed or counts.cancelled))
        self.cancel.setVisible(self._action in ("search", "region", "index", "retry", "suggest"))
        self.cancel.setEnabled(not self._stop.is_set())
        indexing = self._action in ("index", "retry") or (
            self._action == "search" and isinstance(self.source, str)
            and bool(counts.unindexed or counts.queued or counts.running)
        )
        self.index.setVisible(not indexing)
        self.bar.setVisible(indexing)
        for widget in (self.model, self.device, self.limit):
            widget.setEnabled(self._action not in ("index", "retry"))

    def _message(self, text: str, *, error: bool = False) -> None:
        name = "aiError" if error else "aiStatus"
        if self.status.objectName() != name:
            self.status.setObjectName(name)
            self.status.style().polish(self.status)
        self.status.setText(text)
        self.status.setToolTip(text)

    def _show_counts(self, prefix: str = "") -> None:
        counts = self._counts
        if counts is None:
            return
        total = (counts.unindexed + counts.queued + counts.running + counts.failed
                 + counts.completed + counts.cancelled)
        self.bar.setRange(0, max(1, total))
        self.bar.setValue(counts.completed)
        parts = [prefix or self._device.upper(), f"已索引 {counts.completed} / {total}"]
        for label, value in (("待处理", counts.unindexed), ("排队", counts.queued),
                             ("运行中", counts.running), ("失败", counts.failed),
                             ("已取消", counts.cancelled)):
            if value:
                parts.append(f"{label} {value}")
        if not total:
            parts.append("请先导入图片")
        elif (counts.unindexed or counts.queued) and not self._action:
            parts.append("文本搜索会自动补齐索引")
        self._message("   ·   ".join(filter(None, parts)))

    def _invalidate(self) -> None:
        self._delay.stop()
        self._stop.set()
        self._stop = Event()
        if self._action == "region":
            self.region_status.emit(False, "")
        self._action = ""

    def _edited(self) -> None:
        if self.source is not None:
            self._invalidate()
            self.source = None
            self.text.setPlaceholderText(self.PROMPT)
            self._show_counts()
            self.cleared.emit()
        self._controls()

    def clear_search(self) -> None:
        self.text.clear()
        self._edited()

    def cancel_suggestions(self) -> None:
        if self._action == "suggest":
            self._invalidate()
            self._show_counts("已取消标签建议")
            self._controls()

    def _cancel(self) -> None:
        if self._action == "region":
            self.cancel_region()
        elif self._action == "suggest":
            self.cancel_suggestions()
        elif self._action == "search":
            self._edited()
            self._show_counts("已取消查询")
            self.refresh()
        else:
            self._stop.set()
            self.cancel.setEnabled(False)
            self._message("正在结束当前图片的处理…")

    def search_region(self, library: Library, request: RegionQuery) -> None:
        """Keep the current grid and AI source intact until the selection query succeeds."""
        if self._action == "region":
            self.cancel_region()
        elif self._action not in ("", "status"):
            self.region_status.emit(False, "请先等待当前 AI 任务完成，或返回网格取消任务。")
        else:
            # The viewer starts its own preflight, without queuing a second status check.
            self._library = library
            self.show()
            self._start("region", request)
            self.region_status.emit(True, f"正在用 {self.model.currentText()} 查找与选区相似的图片…")

    def cancel_region(self) -> None:
        if self._action == "region":
            self._invalidate()
            self._show_counts("已取消局部搜图")
            self._controls()
            if self._counts is None:
                self.refresh()

    def _place_region(self) -> None:
        # The selected result may be unrelated to the crop that started this search.
        if isinstance(self.source, RegionQuery) and not self._action:
            self.board_requested.emit(self.source.asset_id, self.source.region)

    def _by_text(self) -> None:
        if self.submit.isEnabled():
            self.source = self.text.text().strip()
            self.repeat()

    def _by_asset(self) -> None:
        if self.selected:
            self.source = self.selected.id
            self.text.clear()
            self.text.setPlaceholderText("相似图  ·  " + self.selected.image.name)
            self.repeat()

    def _by_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择参考图片", "", "图片 (*.jpg *.jpeg *.png *.bmp *.webp)"
        )
        if path:
            self.source = Path(path)
            self.text.clear()
            self.text.setPlaceholderText("库外参考  ·  " + self.source.name)
            self.repeat()

    def repeat(self, *, defer: bool = False) -> None:
        if self.source is None:
            return
        self._invalidate()
        self.searching.emit()
        if defer:
            self._action = "search"
            self._controls()
            self._delay.start()
        else:
            self._start("search")

    def _index(self, retry: bool) -> None:
        self._edited()
        self._start("retry" if retry else "index")

    def _start(self, action: str, region: RegionQuery | None = None) -> None:
        if self._library is None:
            return
        source = region or self.source
        if action == "suggest":
            if self.selected is None:
                return
            source = self.selected.id
        self._invalidate()
        self._action = action
        self.cpu.hide()
        self._controls()
        self._message({"status": "正在检查本地模型…", "search": "正在检索…", "region": "正在局部搜图…",
                       "suggest": "正在计算标签建议…",
                       "retry": "正在重试…", "index": "正在准备索引…"}[action])
        stop = self._stop
        settings = AISettings(self.model.currentData(), self.device.currentData())
        self.tasks.start(stop, partial(
            _work, self._session, self._library, settings, stop, partial(self.progress.emit, stop),
            action, source, *self._filters(), self.limit.currentData(),
        ))

    @Slot(object, object)
    def _progress(self, stop: Event, counts: EmbeddingProgress) -> None:
        if stop is self._stop:
            self._counts = counts
            if not stop.is_set():
                self._controls()
                prefix = {"region": "正在局部搜图", "search": "自动补齐索引后搜索"}.get(self._action)
                self._show_counts(prefix or "正在编码")

    def _region_results(self, result: _Result) -> None:
        if result.region is None:
            self.region_status.emit(False, "当前模型还没有索引，请返回网格，在「AI 搜图」中更新索引或重试。")
            return
        self.region_status.emit(False, "")
        self.source = result.region
        box = result.region.region
        name = self.selected.image.name if self.selected else ""
        self.text.clear()
        size = f"{box.right - box.left} × {box.bottom - box.top}"
        self.text.setPlaceholderText(f"局部搜图  ·  {size}  ·  {name}")
        self.region_board.setToolTip(f"将「{name}」的 {size} 像素选区放入参考板")
        self.searching.emit()
        self.results.emit(result.ranking)

    @Slot(object, object, str)
    def _finished(self, stop: Event, result: object, error: str) -> None:
        if stop is not self._stop:
            return
        action, self._action = self._action, ""
        if isinstance(result, _Result):
            self._counts = result.progress
            self._device = result.device
            self._show_counts("已停止" if stop.is_set() else "")
            if action == "region":
                self._region_results(result)
            elif action == "search":
                self.results.emit(result.ranking)
            elif action == "suggest" and self.selected is not None:
                if result.thumbnail is not None and result.suggestions:
                    self.tags_ready.emit(self.selected, result.suggestions, result.thumbnail)
                else:
                    self._show_counts("没有新的可选标签")
        else:
            if action == "status":
                self._counts = None
            if action == "search":
                self._edited()
            if isinstance(result, DeviceUnavailableError):
                self.cpu.show()
                error = str(result)
            error = error or "AI 任务未完成，请重试。"
            self._message(error, error=True)
            if action == "region":
                self.region_status.emit(False, error)
        self._controls()
