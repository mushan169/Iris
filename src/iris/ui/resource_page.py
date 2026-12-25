"""Desktop resource directory. No website is contacted to render or filter the page."""

from collections import Counter
from collections.abc import Callable
from functools import partial
from html import escape
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSizePolicy, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from iris.domain.library import Library
from iris.services.resource_links import Directory, ImportPreview, Link, LinkService, ResourceTopic, topic_links
from iris.services.resource_sources import SourceService
from iris.services.resources import safe_url
from iris.ui.controls import button
from iris.ui.folders import NavigationTree
from iris.ui.resource_cards import CardGrid, category_icon
from iris.ui.resource_dialogs import ImportDialog, LinkEditor
from iris.ui.search import Choice
from iris.ui.style import icon
from iris.ui.tasks import Tasks
from iris.ui.theme import themed_style

_STYLE = """
QPushButton#webTab { background: transparent; border: 1px solid transparent; padding: 0 10px;
    font-weight: 600; font-size: 14px; color: #a8a9b9; }
QPushButton#webTab:hover { background: #292a33; }
QPushButton#webTab:checked { color: #e6ddff; background: #39334f; }
QPushButton#webTab:focus { border-color: #b9a7ff; }
QPushButton#primary { padding: 0 11px; }
QLabel#webFeedback { color: #f3c997; font-size: 12px; }
QLabel#webHeading { font-weight: 600; font-size: 15px; color: #eeeef7; }
"""
_SIDE = "QPushButton { padding: 0 7px; }"


class ResourceSidebar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        themed_style(self, _SIDE)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 12, 0, 0)
        label = QLabel("资源分类")
        label.setObjectName("folderHeading")
        label.setIndent(14)
        box.addWidget(label)
        self.categories = NavigationTree()
        self._counts: Counter[str] = Counter()
        self.categories.setAccessibleName("资源分类")
        self.categories.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.categories.setTextElideMode(Qt.TextElideMode.ElideRight)
        box.addWidget(self.categories, 1)
        self.artists = button("画师收藏", "starOutline")
        self.artists.setToolTip("整理画师主页、个人备注和本库作品与调色盘")
        box.addWidget(self.artists)
        row = QHBoxLayout()
        self.load_file = button("导入", "folder")
        self.save_file = button("导出", "export")
        self.load_file.setToolTip("预览并合并 Iris 网站资料")
        self.save_file.setToolTip("导出个人网站、收藏、置顶、标签和备注，不含访问历史")
        row.addWidget(self.load_file)
        row.addWidget(self.save_file)
        box.addLayout(row)

    @property
    def selected(self) -> str:
        item = self.categories.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else ""

    def populate(self, counts: Counter[str]) -> None:
        if list(self._counts.items()) == list(counts.items()):
            return
        self._counts = counts
        selected = self.selected
        with QSignalBlocker(self.categories):
            self.categories.clear()
            for i, (name, count) in enumerate([("", counts.total()), *counts.items()]):
                item = QTreeWidgetItem([name or "全部分类", str(count)])
                item.setData(0, Qt.ItemDataRole.UserRole, name)
                item.setToolTip(0, escape(name))
                item.setIcon(0, category_icon(i - 1) if name else icon("board"))
                self.categories.addTopLevelItem(item)
            row = list(counts).index(selected) + 1 if selected in counts else 0
            self.categories.setCurrentItem(self.categories.topLevelItem(row))


class ResourcePage(QWidget):
    source_requested = Signal(object)
    LIMIT = CardGrid.PAGE_SIZE
    VIEWS = ("资源发现", "我的收藏", "最近访问", "自定义网站")

    def __init__(self, service: LinkService, *, topic: ResourceTopic | None = None) -> None:
        super().__init__()
        themed_style(self, _STYLE)
        self.service = service
        self.topic = topic
        self.directory: Directory | None = None
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.source_tasks = Tasks(self)
        self.source_tasks.finished.connect(self._counted, Qt.ConnectionType.QueuedConnection)
        self.sources: SourceService | None = None
        self._revision = 0
        self._counts: dict[str, int] | None = None
        self.busy = False
        self.editor: LinkEditor | None = None
        self.review: ImportDialog | None = None
        self.sidebar = ResourceSidebar()
        self._page = 0
        self._matches: list[Link] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(14, 13, 20, 12)
        top.setSpacing(4)
        self.back = button("", "back", "flat")
        self.back.setFixedWidth(36)
        self.back.setToolTip("返回素材视图  Esc")
        self.back.setAccessibleName("返回素材视图")
        top.addWidget(self.back)
        self.tabs = QButtonGroup(self)
        for i, name in enumerate(self.VIEWS):
            tab = QPushButton(name)
            tab.setObjectName("webTab")
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            tab.setCheckable(True)
            self.tabs.addButton(tab, i)
            tab.setChecked(i == 0)
            top.addWidget(tab)
        top.addStretch()
        self.add = button("添加网站", "plus", "primary")
        top.addWidget(self.add)
        layout.addLayout(top)
        filters = QHBoxLayout()
        filters.setSpacing(8)
        filters.setContentsMargins(20, 2, 20, 8)
        self.search = QLineEdit()
        self.search.setObjectName("keywords")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("搜索网站")
        self.search.setPlaceholderText("搜索名称、用途、标签或域名")
        self.search.addAction(icon("search", "#a5a6b6"), QLineEdit.ActionPosition.LeadingPosition)
        filters.addWidget(self.search, 1)
        self.language = Choice("全部语言", 118, [])
        self.cost = Choice("全部费用", 116, [])
        self.reset = QPushButton("清除筛选")
        self.reset.setObjectName("flat")
        for widget in (self.language, self.cost, self.reset):
            filters.addWidget(widget)
        layout.addLayout(filters)
        info = QHBoxLayout()
        info.setContentsMargins(20, 3, 20, 8)
        self.title = QLabel()
        self.title.setObjectName("webHeading")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setObjectName("webFeedback")
        self.status.setWordWrap(True)
        self.clear_recent = QPushButton("清空最近访问")
        self.clear_recent.setObjectName("flat")
        self.reload = button("", "reload", "flat")
        self.reload.setToolTip("刷新网站和当前库来源数量  F5")
        self.reload.setAccessibleName("刷新网站和当前库来源数量")
        self.source_error = QLabel()
        self.source_error.setObjectName("webFeedback")
        self.source_error.hide()
        info.addWidget(self.title, 1)
        info.addWidget(self.source_error)
        info.addWidget(self.status)
        info.addWidget(self.clear_recent)
        info.addWidget(self.reload)
        layout.addLayout(info)
        self.grid = CardGrid()
        layout.addWidget(self.grid, 1)
        self.empty = QLabel()
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.pager = QWidget()
        pages = QHBoxLayout(self.pager)
        self.prev = button("", "prev", "flat")
        self.next = button("", "next", "flat")
        self.prev.setAccessibleName("上一页")
        self.next.setAccessibleName("下一页")
        self.page_label = QLabel()
        pages.addStretch()
        pages.addWidget(self.prev)
        pages.addWidget(self.page_label)
        pages.addWidget(self.next)
        pages.addStretch()
        layout.addWidget(self.pager)
        self.pager.hide()
        self.clear_recent.hide()
        self.empty.hide()
        self.tabs.idClicked.connect(self._filter)
        self.search.textChanged.connect(self._filter)
        self.sidebar.categories.itemSelectionChanged.connect(self._filter)
        self.language.currentIndexChanged.connect(self._filter)
        self.cost.currentIndexChanged.connect(self._filter)
        self.reset.clicked.connect(self._reset)
        self.add.clicked.connect(lambda: self._edit(None))
        self.clear_recent.clicked.connect(self._clear_recent)
        self.reload.clicked.connect(self.activate)
        self.grid.command.connect(self._command)
        self.sidebar.load_file.clicked.connect(self._import)
        self.sidebar.save_file.clicked.connect(self._export)
        self.prev.clicked.connect(lambda: self._show_page(self._page - 1))
        self.next.clicked.connect(lambda: self._show_page(self._page + 1))
        QShortcut(QKeySequence("Esc"), self, activated=self.back.click)
        QShortcut(QKeySequence("F5"), self, activated=self.activate)

    def enter(self, library: Library) -> None:
        self.sources = SourceService(library)
        self.activate()

    def leave(self) -> None:
        self.sources = None
        self.refresh_sources()

    def refresh_sources(self) -> None:
        # Personal links span libraries. Never attach a count to the persisted link.
        self._revision += 1
        self.source_tasks.pool.clear()
        self._counts = None
        self.source_error.clear()
        self.source_error.hide()
        self._show_counts()
        if self.sources is not None:
            self.source_tasks.start(self._revision, self.sources.counts)

    @Slot(object, object, str)
    def _counted(self, revision: int, counts: dict[str, int] | None, error: str) -> None:
        if revision != self._revision:
            return
        self._counts = counts
        if error:
            self.source_error.setText("来源统计失败，按 F5 重试")
            self.source_error.setToolTip(escape(error))
            self.source_error.show()
        self._show_counts()

    def _show_counts(self) -> None:
        for card in self.grid.cards:
            if self.topic:
                card.sources.hide()
            else:
                card.set_sources(self._counts, self.source_error.text())

    def activate(self) -> None:
        self.search.setFocus()
        self.refresh_sources()
        self.reload_links()

    def reload_links(self) -> None:
        self._run("load", self.service.load)

    def _run(self, action: str, work: Callable[[], object]) -> None:
        if self.busy:
            return
        self.busy = True
        self._controls()
        self.status.setText("正在读取…" if action == "load" else "")
        self.tasks.start(action, work)

    def _controls(self) -> None:
        available = not self.busy and self.directory is not None
        for widget in (self.add, self.clear_recent, self.grid, self.sidebar.load_file,
                       self.sidebar.save_file, self.pager):
            widget.setEnabled(available)
        self.reload.setEnabled(not self.busy)

    @Slot(object, object, str)
    def _finished(self, action: str, result: object, error: str) -> None:
        self.busy = False
        if isinstance(result, Directory):
            self.directory = result
            self._update_options()
            if action in ("add", "merge"):
                self.tabs.button(3 if action == "add" else 0).setChecked(True)
                self._reset()
                if action == "add" and len(self._matches) > self.LIMIT:
                    self._show_page((len(self._matches) - 1) // self.LIMIT)
            else:
                self._filter(keep=action in ("favorite", "visit", "remove", "move", "edit", "load"))
        elif error and action == "load":
            self.directory = None
            self.grid.hide()
            self.empty.setText("请检查个人网站资料，然后点击刷新")
            self.empty.show()
            self.pager.hide()
            self.title.setText("读取失败")
        self._controls()
        self.status.setText(error)
        if self.editor and action in ("add", "edit"):
            self.editor.saved(error)
        if error:
            return
        if isinstance(result, ImportPreview) and self.isVisible():
            self.review = ImportDialog(self, result)
            self.review.accepted.connect(lambda: self._run("merge", partial(self.service.merge, result)))
            self.review.finished.connect(self._end_dialog)
            self.review.open()
        elif action == "export":
            self.status.setText(f"已导出 {result} 条个人网站资料")
        elif action in ("add", "merge"):
            self.status.setText("已添加网站" if action == "add" else "已合并网站资料")

    def _update_options(self) -> None:
        counts = Counter(link.resource.category for link in self.directory.links)
        self.sidebar.populate(counts)
        for combo, field in ((self.language, "language"), (self.cost, "cost")):
            values = sorted({getattr(link.resource, field) for link in self.directory.links})
            saved = combo.currentData()
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem(combo.accessibleName(), "")
                for value in values:
                    combo.addItem(value, value)
                combo.setCurrentIndex(max(0, combo.findData(saved)))
            combo.setToolTip(escape(combo.currentText()))

    def _reset(self) -> None:
        with QSignalBlocker(self.sidebar.categories):
            self.sidebar.categories.setCurrentItem(self.sidebar.categories.topLevelItem(0))
        for combo in (self.language, self.cost):
            with QSignalBlocker(combo):
                combo.setCurrentIndex(0)
            combo.setToolTip(combo.accessibleName())
        if self.search.text():
            self.search.clear()
        else:
            self._filter()

    def _filter(self, *, keep: bool = False) -> None:
        if self.directory is None:
            return
        self.status.clear()
        tab = self.tabs.checkedId()
        category = self.sidebar.selected
        keyword = self.search.text().strip().casefold()
        language, cost = self.language.currentData(), self.cost.currentData()
        self.clear_recent.setVisible(not self.topic and tab == 2 and bool(self.directory.recent))
        links = self.directory.links
        if tab == 1:
            links = tuple(link for link in links if link.favorite)
        elif tab == 2:
            by_url = {link.resource.url: link for link in links}
            links = tuple(by_url[url] for url in self.directory.recent if url in by_url)
        elif tab == 3:
            links = tuple(link for link in links if link.custom)
        hits = []
        for link in links:
            site = link.resource
            if ((category and site.category != category) or (language and site.language != language)
                    or (cost and site.cost != cost)):
                continue
            if keyword and not any(keyword in s.casefold() for s in
                                   (site.name, site.purpose, site.domain, *link.tags)):
                continue
            hits.append(link)
        if tab in (0, 1):
            hits.sort(key=lambda link: not link.pinned)
        if self.topic:
            hits = topic_links(hits, self.topic, prioritize=tab in (0, 1))
        self._matches = hits
        caption = self.topic or category or ("搜索结果" if keyword else "全部网站")
        self.title.setText(f"{caption}   ·   {len(hits)}")
        self.reset.setEnabled(bool(category or keyword or cost or language))
        self.empty.setText("没有匹配的网站，试试清除筛选" if self.reset.isEnabled() else (
            "暂无网站", "点击网站卡片上的星标即可收藏", "还没有访问记录",
            "在资源导航中添加相关网站或标签" if self.topic else "点击「添加网站」保存常用页面",
        )[tab])
        self._show_page(self._page if keep else 0, keep=keep)

    def _show_page(self, number: int, *, keep: bool = False) -> None:
        last = max(0, (len(self._matches) - 1) // self.LIMIT)
        self._page = min(max(number, 0), last)
        self.pager.setVisible(last > 0)
        self.prev.setEnabled(self._page > 0)
        self.next.setEnabled(self._page < last)
        self.page_label.setText(f"{self._page + 1} / {last + 1}")
        start = self._page * self.LIMIT
        self.empty.setVisible(not self._matches)
        self.grid.setVisible(bool(self._matches))
        self.grid.populate(self._matches[start:start + self.LIMIT])
        self._show_counts()
        # Manual order belongs to the full custom list, never to hidden neighbours.
        sorting = not self.topic and self.tabs.checkedId() == 3 and not self.reset.isEnabled()
        for offset, card in enumerate(self.grid.cards, start):
            if card.link.custom:
                card.up.setEnabled(sorting and offset > 0)
                card.down.setEnabled(sorting and offset < len(self._matches) - 1)
        if not keep:
            self.grid.verticalScrollBar().setValue(0)

    @Slot(str, object)
    def _command(self, action: str, link: Link) -> None:
        if self.busy:
            return
        url = link.resource.url
        if action == "source":
            self.source_requested.emit(link.resource)
        elif action == "open":
            target = QUrl(safe_url(url) or "", QUrl.ParsingMode.StrictMode)
            if not target.isValid() or not target.host():
                self.status.setText("无效的网址，请检查链接")
            elif QDesktopServices.openUrl(target):
                self._run("visit", partial(self.service.visit, url))
            else:
                self.status.setText("打开失败，请检查系统默认浏览器")
        elif action == "favorite":
            self._run("favorite", partial(self.service.favorite, url))
        elif action == "pin":
            self._run("pin", partial(self.service.pin, url))
        elif action == "edit":
            self._edit(link)
        elif action == "copy":
            QApplication.clipboard().setText(url)
            self.status.setText("已复制网址")
        elif action in ("up", "down"):
            self._run("move", partial(self.service.move, url, -1 if action == "up" else 1))
        elif action == "remove" and self._confirm("移除网站", "移除此链接及其收藏、备注和访问记录？"):
            self._run("remove", partial(self.service.remove, url))

    def _confirm(self, title: str, message: str) -> bool:
        options = QMessageBox.StandardButton
        return QMessageBox.question(self, title, message, options.Yes | options.No, options.No) == options.Yes

    def _edit(self, link: Link | None) -> None:
        def save(draft: Link) -> None:
            self._run("edit" if link else "add", partial(
                self.service.save, draft, link.resource.url if link else None,
            ))

        self.editor = LinkEditor(self, self.directory, link, submit=save)
        if link is None and self.sidebar.selected:
            self.editor.category.setEditText(self.sidebar.selected)
        self.editor.finished.connect(self._end_dialog)
        self.editor.open()

    def _end_dialog(self) -> None:
        if self.editor:
            self.editor.deleteLater()
            self.editor = None
        if self.review:
            self.review.deleteLater()
            self.review = None

    def _clear_recent(self) -> None:
        if self._confirm("清空最近访问", "清空此用户在所有素材库共用的网站访问记录？收藏和素材将保留。"):
            self._run("clear", self.service.clear_recent)

    def _import(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "导入网站资料", "", "Iris 网站资料 (*.json)")
        if filename:
            self._run("preview", partial(self.service.preview, Path(filename)))

    def _export(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self, "导出个人网站资料（请选择新文件）", "Iris-个人网站.json", "Iris 网站资料 (*.json)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if filename:
            path = Path(filename)
            self._run("export", partial(self.service.export_file, path if path.suffix else path.with_suffix(".json")))


class ToolResourcesDialog(QDialog):
    """Browse a topic over the live palette or board, without replacing its editor."""

    def __init__(self, owner: QWidget, service: LinkService, topic: ResourceTopic) -> None:
        super().__init__(owner)
        self.setWindowTitle(f"{topic}  ·  Iris")
        self.setWindowIcon(icon("compass"))
        # The independent board and the main directory share one personal link service.
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.page = page = ResourcePage(service, topic=topic)
        self._closing = False
        page.tasks.finished.connect(self._finish_close, Qt.ConnectionType.QueuedConnection)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(page)
        page.sidebar.setParent(page)
        page.sidebar.hide()
        page.add.hide()
        target = "返回调色盘" if topic == ResourceTopic.COLORS else "返回参考板"
        page.back.setText(target)
        page.back.setFixedWidth(118)
        page.back.setToolTip(f"{target}  Esc")
        page.back.setAccessibleName(target)
        page.back.clicked.connect(self.reject)
        page.search.setPlaceholderText(f"在{topic}中搜索名称、用途、标签或域名")
        page.reload.setToolTip("刷新网站  F5")
        page.reload.setAccessibleName("刷新网站")
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        room = owner.screen().availableGeometry()
        self.resize(min(930, room.width() - 24), min(560, room.height() - 68))

    def _focus_search(self) -> None:
        self.page.search.setFocus()
        self.page.search.selectAll()

    def reject(self) -> None:
        if self.page.busy:
            self._closing = True
            self.setEnabled(False)
            return
        super().reject()

    @Slot(object, object, str)
    def _finish_close(self, action: str, result: object, error: str) -> None:
        if self._closing:
            self._closing = False
            if error and action != "load":
                # Let the user see a failed write and retry before returning.
                self.setEnabled(True)
            else:
                self.reject()
