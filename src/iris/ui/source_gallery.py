"""Read-only, paged view of the current library for a single website."""

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from iris.services.resource_sources import SourceService, source_site
from iris.services.resources import Resource
from iris.ui.asset_model import AssetModel
from iris.ui.controls import button
from iris.ui.grid import AssetGrid
from iris.ui.preview import Preview


class SourceGallery(QStackedWidget):
    def __init__(self) -> None:
        super().__init__()
        self.model = AssetModel(self)
        self._service: SourceService | None = None
        self._url = ""
        self.listing = QWidget()
        self.addWidget(self.listing)
        layout = QVBoxLayout(self.listing)
        layout.setContentsMargins(14, 12, 14, 8)
        layout.setSpacing(10)
        top = QHBoxLayout()
        self.back = button("资源导航", "back", "flat")
        self.back.setToolTip("返回资源导航  Esc")
        self.back.setAccessibleName("返回资源导航")
        top.addWidget(self.back)
        labels = QVBoxLayout()
        labels.setSpacing(2)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("muted")
        for label in (self.title, self.subtitle):
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            label.setTextFormat(Qt.TextFormat.PlainText)
            labels.addWidget(label)
        top.addLayout(labels, 1)
        self.total = QLabel()
        top.addWidget(self.total)
        self.refresh = button("", "reload", "flat")
        self.refresh.setToolTip("刷新来源素材  F5")
        self.refresh.setAccessibleName("刷新来源素材")
        self.refresh.clicked.connect(self._reload)
        top.addWidget(self.refresh)
        layout.addLayout(top)

        self.message = QLabel()
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.setObjectName("muted")
        layout.addWidget(self.message, 1)
        self.grid = AssetGrid(self.model)
        self.grid.setAccessibleName("同来源素材")
        self.grid.setDragEnabled(False)
        layout.addWidget(self.grid, 1)
        self.preview = Preview(self, self.model)
        self.addWidget(self.preview)
        self.preview.back.setToolTip("返回来源素材  Esc")
        self.preview.back.setAccessibleName("返回来源素材")
        self.grid.preview.connect(self.preview.show_row)
        self.preview.opened.connect(self._preview_row)
        self.preview.closed.connect(self._return_to_grid)
        self.model.page_loaded.connect(self._loaded)
        self.model.failed.connect(self._failed)
        QShortcut(QKeySequence("Esc"), self.listing, activated=self.back.click)
        QShortcut(QKeySequence("F5"), self.listing, activated=self.refresh.click)

    def browse(self, service: SourceService, site: Resource) -> None:
        self.title.setText(site.name)
        self.subtitle.setText(f"{source_site(site.url)}   ·   {service.library.name}   ·   最新导入")
        for label in (self.title, self.subtitle):
            label.setToolTip(escape(label.text()))
        self._url = site.url
        self._service = service
        self._reload()

    def _reload(self) -> None:
        # Bind this request's URL and library before handing it to the worker.
        service, url = self._service, self._url
        if service is None:
            return
        self.grid.hide()
        self.total.clear()
        self.message.setText("正在查找同来源素材…")
        self.message.show()
        self.refresh.setEnabled(False)
        self.model.load(service.library, page_reader=lambda offset: service.list_assets(url, offset=offset))

    def _loaded(self, total: int) -> None:
        self.total.setText(f"本库 {total} 张")
        self.refresh.setEnabled(True)
        self.message.setText("当前库中没有这个网站的素材")
        self.message.setVisible(not total)
        self.grid.setVisible(bool(total))
        if total and self.listing.isVisible() and not self.grid.currentIndex().isValid():
            self.grid.setCurrentIndex(self.model.index(0))
            self.grid.setFocus()

    def _failed(self, error: str) -> None:
        self.refresh.setEnabled(True)
        self.total.clear()
        self.grid.hide()
        self.message.setText(f"{error}\n按 F5 重新加载来源素材")
        self.message.show()

    def _preview_row(self, row: int) -> None:
        # The main browser owns the inspector and the actions on selected regions.
        self.preview.inspector.hide()
        self.preview.region_button.hide()
        self.setCurrentWidget(self.preview)
        self.grid.setCurrentIndex(self.model.index(row))

    def _return_to_grid(self) -> None:
        self.setCurrentWidget(self.listing)
        self.grid.setFocus()
        self.grid.scrollTo(self.grid.currentIndex())

    def clear(self) -> None:
        self.preview.reject()
        self.model.load(None)
        self._service = None
        self._url = ""
