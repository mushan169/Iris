"""Paged visible assets, with thumbnail requests driven by painting."""

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from uuid import UUID

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QPixmap

from iris.domain.assets import Asset, AssetOrder, AssetPage, AssetQuery
from iris.domain.library import Library
from iris.services import AssetService, ImageService, Raster, ThumbnailSize
from iris.ui.tasks import Tasks, pixmap


class AssetModel(QAbstractListModel):
    SCORE_ROLE = Qt.ItemDataRole.UserRole + 1
    page_loaded = Signal(int)
    failed = Signal(str)
    repaint_needed = Signal()
    orientation_changed = Signal()
    MEMORY_LIMIT = 128 * 1024 * 1024
    MAX_REQUESTS = 24

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.library: Library | None = None
        self._page_reader: Callable[[int], AssetPage] | None = None
        self.folder_id: UUID | None = None
        self.query = AssetQuery()
        self.trashed = False
        self.ranked = False
        self._scores: tuple[float, ...] = ()
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self.fetchMore)
        self.order: AssetOrder = "newest"
        self.size: ThumbnailSize = "small"
        self.total = 0
        self.pending_colors: int | None = None
        self.paging_paused = False
        self._items: list[Asset] = []
        self._rotated: set[int] = set()
        self._loading = False
        self._revision = 0
        self._image_revision = 0
        self._cache: OrderedDict[int, QPixmap] = OrderedDict()
        self._memory = 0
        self._pending: set[int] = set()
        self._errors: dict[int, str] = {}
        self._deferred = False
        self.tasks = Tasks(self, 3)
        self.tasks.finished.connect(self._receive, Qt.ConnectionType.QueuedConnection)

    def load(
        self, library: Library | None, order: AssetOrder = "newest", folder_id: UUID | None = None,
        query: AssetQuery = AssetQuery(), *, defer: bool = False, trashed: bool = False,
        ranking: tuple[tuple[Asset, float], ...] | None = None,
        page_reader: Callable[[int], AssetPage] | None = None,
    ) -> None:
        self.beginResetModel()
        self._delay.stop()
        self._revision += 1
        self.tasks.pool.clear()
        self.library, self.order = library, order
        self._page_reader = page_reader
        self.folder_id = folder_id
        self.query = query
        self.trashed = trashed
        self.ranked = ranking is not None
        self._rotated.clear()
        self._items = [asset for asset, _ in ranking or ()]
        self._scores = tuple(score for _, score in ranking or ())
        self.total = len(self._items)
        self.pending_colors = None
        self._loading = False
        self._clear_images()
        self.endResetModel()
        if self.ranked:
            return
        if defer:
            self._delay.start(220)
        else:
            self.fetchMore()

    def stop_pending_read(self) -> None:
        self._delay.stop()

    def _clear_images(self) -> None:
        self._image_revision += 1
        self._pending.clear()
        self._cache.clear()
        self._errors.clear()
        self._memory = 0
        self._deferred = False

    def set_size(self, size: ThumbnailSize) -> None:
        if size != self.size:
            self.size = size
            self._clear_images()
            self.repaint_needed.emit()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._items)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        flags = super().flags(index)
        if index.isValid() and not self.trashed:
            flags |= Qt.ItemFlag.ItemIsDragEnabled
        return flags

    def canFetchMore(self, parent: QModelIndex = QModelIndex()) -> bool:
        return (
            not parent.isValid() and self.library is not None and not self.paging_paused
            and not self._loading and self.rowCount() < self.total
        )

    def fetchMore(self, parent: QModelIndex = QModelIndex()) -> None:
        if self.ranked or parent.isValid() or not self.library or self._loading or self.paging_paused:
            return
        if self._items and self.rowCount() >= self.total:
            return
        self._loading = True
        if self._page_reader is not None:
            work = partial(self._page_reader, self.rowCount())
        else:
            work = partial(
                AssetService(self.library).list_assets, order=self.order,
                offset=self.rowCount(), folder_id=self.folder_id, query=self.query,
                trashed=self.trashed,
            )
        self.tasks.start((self._revision, None, None), work, priority=1)

    def asset(self, row: int) -> Asset:
        return self._items[row]

    def display_rename(self, asset_id: UUID, name: str) -> None:
        """Reflect a completed rename without discarding the current page or its pixmaps."""
        for row, asset in enumerate(self._items):
            if asset.id == asset_id:
                self._items[row] = replace(asset, image=replace(asset.image, name=name))
                index = self.index(row)
                self.dataChanged.emit(index, index, [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole])
                break

    def display_size(self, row: int) -> tuple[int, int]:
        image = self._items[row].image
        return (image.height, image.width) if row in self._rotated else (image.width, image.height)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        row = index.row()
        info = self.asset(row).image
        if role == Qt.ItemDataRole.DisplayRole:
            return info.name
        if role == self.SCORE_ROLE:
            return self._scores[row] if self.ranked else None
        if role == Qt.ItemDataRole.ToolTipRole:
            width, height = self.display_size(row)
            detail = self._errors.get(row, f"{info.format}   {width} × {height}")
            if self.ranked:
                detail += f"\n相似度  {self._scores[row]:.4f}"
            for i, swatch in enumerate(self.asset(row).matched_colors, 1):
                detail += f"\n命中 {i}    {swatch.hex}    {swatch.weight:.2%}"
            return f"{info.name}\n{detail}"
        if role == Qt.ItemDataRole.UserRole:
            return self._errors.get(row)
        if role == Qt.ItemDataRole.DecorationRole:
            if row in self._cache:
                self._cache.move_to_end(row)
                return self._cache[row]
            if row not in self._pending and row not in self._errors and self.library:
                if len(self._pending) >= self.MAX_REQUESTS:
                    self._deferred = True
                else:
                    self._pending.add(row)
                    self.tasks.start(
                        (self._revision, row, self._image_revision),
                        partial(
                            ImageService(self.library, trashed=self.trashed).thumbnail,
                            self.asset(row).id, self.size,
                        ),
                    )
        return None

    @Slot(object, object, str)
    def _receive(self, key: tuple, value: AssetPage | Raster | None, error: str) -> None:
        revision, row, image_revision = key
        if revision != self._revision:
            return
        if row is None:
            self._loading = False
            if not isinstance(value, AssetPage):
                self.total = self.rowCount()
                self.failed.emit(error)
                return
            self.total = value.total
            self.pending_colors = value.pending if self.query.color_ranges else None
            if value.items:
                first = self.rowCount()
                self.beginInsertRows(QModelIndex(), first, first + len(value.items) - 1)
                self._items.extend(value.items)
                self.endInsertRows()
            self.page_loaded.emit(self.total)
            return
        if image_revision != self._image_revision:
            return
        self._pending.discard(row)
        if isinstance(value, Raster):
            tile = pixmap(value)
            self._cache[row] = tile
            # Stored dimensions precede EXIF correction. Remember quarter turns
            # even after cache eviction or switching thumbnail resolutions.
            image = self._items[row].image
            if row not in self._rotated and (image.width - image.height) * (tile.width() - tile.height()) < 0:
                self._rotated.add(row)
                self.orientation_changed.emit()
            self._memory += tile.width() * tile.height() * 4
            while self._memory > self.MEMORY_LIMIT and self._cache:
                _, old = self._cache.popitem(last=False)
                self._memory -= old.width() * old.height() * 4
        else:
            self._errors[row] = error
        index = self.index(row)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.DecorationRole])
        if self._deferred:
            self._deferred = False
            self.repaint_needed.emit()
