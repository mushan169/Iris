"""Personal artist profiles with explicit, library-scoped links to works and palettes."""

from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from html import escape
from pathlib import Path
from uuid import UUID, uuid4

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPlainTextEdit, QPushButton, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from iris.domain.library import Library
from iris.domain.saved_palettes import PaletteTarget
from iris.services.artist_matching import profile_identity
from iris.services.artists import Artist, ArtistService
from iris.services.resources import safe_url
from iris.services.saved_palettes import SavedPaletteService
from iris.ui.artist_cards import ArtCache, ArtistCards, PortraitButton, ProfileCover, homepage
from iris.ui.artist_import import ArtistImportDialog
from iris.ui.artist_matching import ArtistMatchingDialog
from iris.ui.artist_works import ArtistWorks
from iris.ui.controls import button
from iris.ui.palette_controls import label, palette_icon
from iris.ui.preview import Preview
from iris.ui.style import icon
from iris.ui.tasks import Tasks
from iris.ui.theme import themed_style

_STYLE = """
QWidget#artistForm QPushButton { padding: 0 10px; }
QWidget#artistForm QPushButton#profileLink { background: rgba(20,21,29,155);
    border: 1px solid rgba(235,231,249,60); color: #f1eefc; padding: 0 9px; min-height: 26px; }
QWidget#artistForm QPushButton#profileLink:hover { background: #49415e; }
QLabel#directoryTitle { font-size: 21px; font-weight: 600; }
QLabel#profileName { font-size: 23px; font-weight: 600; color: white; }
QLabel#artistBio { color: #dedee9; }
QListWidget#artistCards { background: transparent; border: none; outline: none; }
QWidget#artistForm QComboBox { background:#23242b; border:1px solid #40424c; padding: 0 8px;
    min-height:32px; border-radius:6px; }
QWidget#artistForm QPlainTextEdit { border-radius: 6px; }
QWidget#artistForm QPlainTextEdit:focus { border:1px solid #aa94ff; }
QTabWidget::pane { background: #1e1f25; border: 1px solid #353640; border-radius: 6px; }
QTabBar::tab { background: transparent; color: #a6a8b5; padding: 10px 16px; }
QTabBar::tab:selected { color: #e4daff; border-bottom: 2px solid #b9a7ff; }
QTabBar::tab:hover { background: #292a32; }
QListWidget#artistList { background: #1e1f25; border-radius: 6px; }
QListWidget#artistList::item { padding: 10px; border-radius: 5px; }
QListWidget#artistList::item:hover { background: #292a32; }
QListWidget#artistList::item:selected { background: #423b5e; color: #ece7ff; }
QListWidget#artistList::indicator { width: 18px; height: 18px; }
QListWidget#artistList::indicator:unchecked { border: 1px solid #88849a; border-radius: 4px; }
"""


def _list(title: str) -> QListWidget:
    view = QListWidget()
    view.setObjectName("artistList")
    view.setAccessibleName(title)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    view.setTextElideMode(Qt.TextElideMode.ElideRight)
    return view


def _search(hint: str) -> QLineEdit:
    edit = QLineEdit()
    edit.setObjectName("keywords")
    edit.setPlaceholderText(hint)
    edit.setClearButtonEnabled(True)
    return edit


class ArtistDialog(QDialog):
    def __init__(
        self, parent: QWidget, service: ArtistService, library: Library, selection: tuple[UUID, ...],
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.library = library
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.busy = False
        self.closing = False
        self._artists: tuple[Artist, ...] = ()
        self._palettes: tuple[PaletteTarget, ...] = ()
        self._palette_ids: tuple[UUID, ...] = ()
        self._current: Artist | None = None
        self._row = -1
        self.selection = selection
        self._selected_ids = frozenset(selection)
        self._avatar = ""
        self._displaying = False
        self._after_load = ""
        self._child: ArtistImportDialog | ArtistMatchingDialog | None = None
        self._original: tuple[Artist, ...] = ()
        self.art = ArtCache(self, service, library)
        self.setWindowTitle("画师收藏")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        themed_style(self, _STYLE)
        screen = parent.screen().availableGeometry()
        self.resize(min(1120, screen.width() - 36), min(760, screen.height() - 72))
        self.stack = QStackedWidget()
        self.form = QWidget()
        self.form.setObjectName("artistForm")
        self.stack.addWidget(self.form)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.stack)
        body = QVBoxLayout(self.form)
        body.setContentsMargins(18, 12, 18, 12)
        body.setSpacing(6)
        self.pages = QStackedWidget()
        self.gallery = self._gallery()
        self.detail = self._detail()
        self.pages.addWidget(self.gallery)
        self.pages.addWidget(self.detail)
        body.addWidget(self.pages, 1)
        self.status = label("", "detailAccent", elide=True)
        body.addWidget(self.status)
        self.works.changed.connect(self._changed)
        self.palettes.itemChanged.connect(self._checked_palettes)
        for field in (self.name, self.urls, self.note, self.posts):
            field.textChanged.connect(self._changed)
        self.tabs.currentChanged.connect(self._tab_selected)
        self.preview = Preview(self, self.works.model)
        self.stack.addWidget(self.preview)
        self.preview.back.setToolTip("返回画师作品  Esc")
        self.works.grid.preview.connect(self.preview.show_row)
        self.preview.opened.connect(self._show_preview)
        self.preview.closed.connect(self._hide_preview)
        for control in self.findChildren(QPushButton):
            control.setAutoDefault(False)
        QShortcut(QKeySequence("Ctrl+S"), self.form, activated=self.save.click)
        QShortcut(QKeySequence("Alt+Left"), self.detail, activated=self.back.click)
        QShortcut(QKeySequence("Ctrl+F"), self.gallery, activated=self.search.setFocus)
        self._load()

    def _gallery(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(label("画师收藏", "directoryTitle"))
        self.total = label("", "muted")
        actions.addWidget(self.total)
        actions.addStretch()
        self.reload = button("", "reload", "flat")
        self.reload.setAccessibleName("重新加载")
        self.reload.setToolTip("重新加载画师资料")
        self.reload.clicked.connect(self._load)
        actions.addWidget(self.reload)
        self.match = button("匹配作品", "link")
        self.match.clicked.connect(self._match)
        actions.addWidget(self.match)
        self.import_profiles = button("导入资料", "folder")
        self.import_profiles.clicked.connect(self._import)
        actions.addWidget(self.import_profiles)
        self.new = button("新增画师", "plus", "primary")
        self.new.clicked.connect(self._new)
        actions.addWidget(self.new)
        box.addLayout(actions)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.search = _search("搜索画师、账号、主页或备注")
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setAccessibleName("搜索画师")
        self.search.textChanged.connect(self._filter)
        filters.addWidget(self.search, 1)
        self.scope = QComboBox()
        self.scope.setAccessibleName("按资料完整度筛选")
        self.scope.addItems(["全部画师", "已关联作品", "未关联作品", "待补头像", "待补主页"])
        if self.selection:
            self.scope.addItem("已关联所选图片")
        self.scope.currentIndexChanged.connect(self._filter)
        filters.addWidget(self.scope)
        self.order = QComboBox()
        self.order.setAccessibleName("画师排序")
        self.order.addItems(["添加顺序", "最近添加", "作品最多", "按署名"])
        self.order.currentIndexChanged.connect(self._sort)
        filters.addWidget(self.order)
        box.addLayout(filters)
        self.names = ArtistCards(self.art)
        self.names.currentRowChanged.connect(self._select)
        self.names.clicked.connect(self._open_card)
        self.names.activated.connect(self._open_card)
        box.addWidget(self.names, 1)
        self.empty = QWidget()
        placeholder = QVBoxLayout(self.empty)
        placeholder.addStretch()
        self.headline = label("", "directoryTitle")
        self.hint = label("", "muted")
        self.hint.setWordWrap(True)
        for text in (self.headline, self.hint):
            text.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder.addWidget(text)
        self.start = button("从资料夹导入", "folder", "primary")
        self.start.clicked.connect(self._start)
        placeholder.addSpacing(8)
        placeholder.addWidget(self.start, 0, Qt.AlignmentFlag.AlignCenter)
        placeholder.addStretch()
        box.addWidget(self.empty, 1)
        return page

    def _detail(self) -> QWidget:
        page = QWidget()
        editor = QVBoxLayout(page)
        editor.setContentsMargins(0, 0, 0, 0)
        editor.setSpacing(8)
        row = QHBoxLayout()
        self.back = button("画师收藏", "back", "flat")
        self.back.clicked.connect(self._back)
        row.addWidget(self.back)
        row.addStretch()
        self.revert = button("撤销更改", "restore", "flat")
        self.revert.clicked.connect(self._revert)
        row.addWidget(self.revert)
        self.save = QPushButton("保存画师")
        self.save.setObjectName("primary")
        self.save.setToolTip("保存资料及当前素材库中的关联  Ctrl+S")
        self.save.clicked.connect(self._save)
        row.addWidget(self.save)
        editor.addLayout(row)
        self.cover = ProfileCover(self.art)
        hero = QHBoxLayout(self.cover)
        hero.setContentsMargins(22, 8, 22, 8)
        hero.setSpacing(18)
        self.portrait = PortraitButton(self.cover)
        self.portrait.clicked.connect(self._choose_avatar)
        hero.addWidget(self.portrait)
        heading = QVBoxLayout()
        heading.setSpacing(5)
        self.display_name = label("", "profileName", elide=True)
        self.bio = label("", "artistBio", elide=True)
        heading.addStretch()
        heading.addWidget(self.display_name)
        heading.addWidget(self.bio)
        links = QHBoxLayout()
        self.links = []
        for i in range(3):
            link = button("", "external", "profileLink")
            link.clicked.connect(partial(self._visit, i))
            links.addWidget(link)
            self.links.append(link)
        self.all_links = QPushButton()
        self.all_links.setObjectName("profileLink")
        self.all_links.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
        links.addWidget(self.all_links)
        links.addStretch()
        heading.addLayout(links)
        heading.addStretch()
        hero.addLayout(heading, 1)
        editor.addWidget(self.cover)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._profile(), "个人资料")
        self.works = ArtistWorks(self.library, self.selection)
        self.tabs.addTab(self.works, "本库作品")
        self.tabs.addTab(self._colors(), "本库调色盘")
        editor.addWidget(self.tabs, 1)
        return page

    def _profile(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setSpacing(5)
        row = QHBoxLayout()
        row.addWidget(label("署名"))
        self.name = QLineEdit()
        self.name.setPlaceholderText("画师名或别名")
        row.addWidget(self.name, 1)
        self.clear_image = QPushButton("恢复默认头像")
        self.clear_image.clicked.connect(lambda: self._set_avatar(""))
        row.addWidget(self.clear_image)
        self.remove = QPushButton("移除画师")
        self.remove.setObjectName("danger")
        self.remove.clicked.connect(self._remove)
        row.addWidget(self.remove)
        box.addLayout(row)
        columns = QHBoxLayout()
        box.addLayout(columns, 1)
        left, right = QVBoxLayout(), QVBoxLayout()
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        self.urls = QPlainTextEdit()
        self.urls.setPlaceholderText("X、Pixiv 或个人网站，每行一个网址")
        self.urls.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.open_url = QPushButton("打开当前行")
        self.open_url.setObjectName("profileLink")
        self.open_url.clicked.connect(self._open_url)
        self.posts = QPlainTextEdit()
        self.posts.setPlaceholderText("用于匹配本库图片，每行一个作品网址")
        self.posts.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText("记录喜欢的作品、用色或练习方向")
        for field, title, column in ((self.urls, "画师主页", left), (self.posts, "作品原帖", left),
                                     (self.note, "个人备注", right)):
            field.setTabChangesFocus(True)
            field.setAccessibleName(title)
            field.setMinimumHeight(44)
            bar = QHBoxLayout()
            bar.addWidget(label(title, "detailLabel"))
            bar.addStretch()
            if field is self.urls:
                bar.addWidget(self.open_url)
            column.addLayout(bar)
            column.addWidget(field, 1)
        return page

    def _colors(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        self.find_palette = _search("按组名或调色盘名称搜索")
        self.find_palette.textChanged.connect(self._filter_palettes)
        box.addWidget(self.find_palette)
        self.palette_hint = label("", "muted")
        box.addWidget(self.palette_hint)
        self.palettes = _list("勾选要关联的调色盘")
        self.palettes.setIconSize(QSize(26, 26))
        box.addWidget(self.palettes, 1)
        return page

    def _show_preview(self) -> None:
        self.preview.inspector.hide()
        self.preview.region_button.hide()
        self.stack.setCurrentWidget(self.preview)

    def _hide_preview(self) -> None:
        self.stack.setCurrentWidget(self.form)
        self.works.grid.setFocus()

    def _open_url(self) -> None:
        raw = self.urls.textCursor().block().text().strip()
        self._open_link(raw)

    def _open_link(self, raw: str) -> None:
        target = QUrl(safe_url(raw) or "", QUrl.ParsingMode.StrictMode)
        if not target.isValid() or not target.host():
            self.status.setText("请将光标移到有效的 HTTP 或 HTTPS 网址所在行。")
        elif not QDesktopServices.openUrl(target):
            self.status.setText("打开失败，请检查系统默认浏览器。")
        else:
            self.status.setText("已交给系统默认浏览器。")

    def _run(self, key: str, work: Callable[[], object]) -> None:
        self.busy = True
        self.form.setEnabled(False)
        self.status.setText("正在读取…" if key == "load" else "正在保存…")
        self.tasks.start(key, work)

    def _load(self) -> None:
        if not self._can_discard():
            return
        service, library = self.service, self.library

        def read() -> tuple[tuple[PaletteTarget, ...], tuple[Artist, ...]]:
            return SavedPaletteService(library).catalog().targets, service.load(library)

        self._run("load", read)

    @Slot(object, object, str)
    def _finished(self, key: str, result: object, error: str) -> None:
        self.busy = False
        self.form.setEnabled(True)
        if error:
            self._after_load = ""
            self.status.setText(error)
            if self._current is None:
                for widget in (self.name, self.tabs, self.new, self.remove, self.save,
                               self.match, self.import_profiles, self.start):
                    widget.setEnabled(False)
            return
        if key == "avatar":
            self._set_avatar(str(result))
            return
        if key == "load":
            for widget in (self.name, self.tabs, self.new, self.import_profiles, self.start):
                widget.setEnabled(True)
            self._palettes, self._original = result
            self.art.reset()
        else:
            self._original = result
        self._rebuild(reset=key != "save")
        if key == "remove":
            self.pages.setCurrentWidget(self.gallery)
            self.status.setText("已移除画师，作品与调色盘已保留。")
        elif key == "save":
            self.status.setText("画师资料与关联已保存")
        else:
            self.status.setText(self._after_load)
            self._after_load = ""

    def _rebuild(self, *, reset: bool) -> None:
        active = self._current.id if self._current else None
        order = self.order.currentIndex()
        rows = self._original
        if order == 1:
            rows = rows[::-1]
        elif order == 2:
            rows = tuple(sorted(rows, key=lambda a: -len(a.asset_ids)))
        elif order == 3:
            rows = tuple(sorted(rows, key=lambda a: a.name.casefold()))
        self._artists = rows
        self.match.setEnabled(bool(rows))
        row = next((i for i, artist in enumerate(rows) if artist.id == active), 0)
        with QSignalBlocker(self.names):
            self.names.clear()
            counts = Counter(artist.name for artist in rows)
            for artist in rows:
                title = artist.name
                if counts[title] > 1:
                    title += "    ·    " + (artist.urls[0] if artist.urls else str(artist.id)[:8])
                self.names.add_artist(artist, title, counts[artist.name] > 1)
        self._display(row if rows else -1, reset=reset)
        self._filter()

    def _sort(self) -> None:
        if self._current and self._can_discard():
            self._rebuild(reset=True)

    def _filter(self) -> None:
        word = self.search.text().strip().casefold().removeprefix("@")
        mode = self.scope.currentIndex()
        count = 0
        with QSignalBlocker(self.names):
            for row, a in enumerate(self._artists):
                visible = (not self._selected_ids.isdisjoint(a.asset_ids) if mode == 5 else
                           (True, bool(a.asset_ids), not a.asset_ids, not a.avatar, not a.urls)[mode])
                if word and visible:
                    visible = any(word in s.casefold() for s in (a.name, a.note, a.x_id, *a.urls, *a.work_urls))
                item = self.names.item(row)
                if item.isHidden() == visible:
                    item.setHidden(not visible)
                count += int(visible)
        total = len(self._artists)
        self.total.setText(f"{count} / {total}" if count != total else str(total))
        self.names.setVisible(bool(count))
        self.empty.setVisible(not count)
        self.headline.setText("没有符合条件的画师" if total else "收藏喜欢的画师")
        self.hint.setText("试试其他署名或账号，或清除筛选条件。" if total else
                          "导入已经整理好的画师资料夹，或新增一位画师，关联本库中的作品。")
        self.start.setText("清除筛选" if total else "从资料夹导入")
        self.start.setIcon(icon("reload" if total else "folder", "#201b33"))

    def _start(self) -> None:
        if self._artists:
            self.search.clear()
            self.scope.setCurrentIndex(0)
        else:
            self._import()

    def _new(self) -> None:
        if self._can_discard():
            self._display(-1)
            self.pages.setCurrentWidget(self.detail)
            self.name.setFocus()

    def _open_card(self, index) -> None:
        if self._row == index.row() and self.pages.currentWidget() is self.gallery:
            self.pages.setCurrentWidget(self.detail)
            self.tabs.setCurrentIndex(1)
            self.status.clear()

    def _tab_selected(self, index: int) -> None:
        if not self._displaying and self._current:
            self.pages.setCurrentWidget(self.detail)

    def _back(self) -> None:
        if not self._can_discard():
            return
        if self._dirty():
            self._display(self._row)
        self.pages.setCurrentWidget(self.gallery)
        self.names.setFocus()
        self.status.clear()

    def _revert(self) -> None:
        if self._can_discard():
            self._display(self._row, reset=False)

    def _select(self, row: int) -> None:
        if row < 0 or row == self._row:
            return
        if self._can_discard():
            self._display(row)
        else:
            with QSignalBlocker(self.names):
                self.names.setCurrentRow(self._row)

    def _display(self, row: int, *, reset: bool = True) -> None:
        self._displaying = True
        self._row = row
        with QSignalBlocker(self.names):
            self.names.setCurrentRow(row)
        self._current = artist = self._artists[row] if row >= 0 else Artist(uuid4(), "")
        self._avatar = artist.avatar
        self.remove.setEnabled(row >= 0)
        if reset:
            self.tabs.setCurrentIndex(0)
        with (QSignalBlocker(self.name), QSignalBlocker(self.urls), QSignalBlocker(self.posts),
              QSignalBlocker(self.note), QSignalBlocker(self.works)):
            self.name.setText(artist.name)
            self.urls.setPlainText("\n".join(artist.urls))
            self.posts.setPlainText("\n".join(artist.work_urls))
            self.note.setPlainText(artist.note)
            self.works.set_ids(artist.asset_ids)
        self._show_palettes(artist.palette_ids)
        self._changed()
        self._displaying = False

    def _choose_avatar(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择画师头像", "", "图片 (*.jpg *.jpeg *.png *.webp *.bmp)")
        if path:
            self._run("avatar", partial(self.service.store_avatar, Path(path)))

    def _set_avatar(self, key: str) -> None:
        self._avatar = key
        self._changed()

    def _visit(self, i: int) -> None:
        self._open_link(self._draft().urls[i])

    def _import(self) -> None:
        self._batch(importing=True)

    def _match(self) -> None:
        self._batch(importing=False)

    def _batch(self, *, importing: bool) -> None:
        if self.busy or self._child or not self._can_discard():
            return
        if self._dirty():
            self._display(self._row)
        self._child = (ArtistImportDialog(self.library, self.service, self) if importing else
                       ArtistMatchingDialog(self.library, self.service, self.selection, self))
        self._child.finished.connect(self._batch_done)
        self._child.open()

    def _batch_done(self, result: int) -> None:
        dialog = self._child
        if not dialog:
            return
        if isinstance(dialog, ArtistMatchingDialog) and dialog.thumbs.pool.activeThreadCount():
            QTimer.singleShot(20, self, partial(self._batch_done, result))
            return
        self._child = None
        dialog.deleteLater()
        if result == QDialog.DialogCode.Accepted:
            if isinstance(dialog, ArtistImportDialog):
                self._after_load = f"已导入或补充 {dialog.total} 位画师"
                self.search.clear()
                self.scope.setCurrentIndex(0)
            else:
                self._after_load = f"已关联 {dialog.linked_count} 张作品"
            self._load()

    def _show_palettes(self, ids: tuple[UUID, ...]) -> None:
        self.find_palette.clear()
        self._palette_ids = ids
        checked = set(ids)
        known = {p.id: p for p in self._palettes}
        self.palette_hint.setText("勾选要关联的调色盘，取消勾选即可解除关联。" if known or ids
                                  else "本库还没有调色盘，请先到调色盘管理中创建。")
        with QSignalBlocker(self.palettes):
            self.palettes.clear()
            for uid in dict.fromkeys((*ids, *known)):
                item = QListWidgetItem(self.palettes)
                item.setData(Qt.ItemDataRole.UserRole, uid)
                if target := known.get(uid):
                    item.setText(f"{target.label}    ·    {target.count} 色")
                    item.setIcon(palette_icon(target))
                else:
                    item.setText(f"调色盘已不可用    ·    {str(uid)[:8]}")
                item.setToolTip(escape(item.text()))
                item.setCheckState(Qt.CheckState.Checked if uid in checked else Qt.CheckState.Unchecked)

    def _checked_palettes(self) -> None:
        self._palette_ids = tuple(
            item.data(Qt.ItemDataRole.UserRole) for i in range(self.palettes.count())
            if (item := self.palettes.item(i)).checkState() == Qt.CheckState.Checked
        )
        self._changed()

    def _filter_palettes(self) -> None:
        word = self.find_palette.text().strip().casefold()
        for row in range(self.palettes.count()):
            item = self.palettes.item(row)
            item.setHidden(word not in item.text().casefold())

    def _draft(self) -> Artist:
        def links(field: QPlainTextEdit) -> tuple[str, ...]:
            return tuple(line.strip() for line in field.toPlainText().splitlines() if line.strip())

        return replace(
            self._current, name=self.name.text(), urls=links(self.urls), work_urls=links(self.posts),
            note=self.note.toPlainText(), asset_ids=self.works.ids, palette_ids=self._palette_ids,
            avatar=self._avatar,
        )

    def _dirty(self) -> bool:
        return self._current is not None and self._draft() != self._current

    def _changed(self) -> None:
        self.tabs.setTabText(1, f"本库作品  {len(self.works.ids)}")
        draft = self._draft()
        self.tabs.setTabText(2, f"本库调色盘  {len(draft.palette_ids)}")
        dirty = draft != self._current
        self.status.setText("有尚未保存的更改" if dirty else "")
        self.save.setEnabled(dirty)
        self.revert.setVisible(dirty)
        if dirty and not self._displaying:
            self.pages.setCurrentWidget(self.detail)
        self.clear_image.setEnabled(bool(draft.avatar))
        self.cover.artist = draft
        self.cover.update()
        self.portrait.update()
        self.display_name.setText(draft.name or "新增画师")
        self.display_name.setToolTip(escape(draft.name))
        handle = next((caption for title, caption in map(homepage, draft.urls)
                       if title in {"X", "Pixiv"}), "")
        summary = (draft.note.strip().splitlines()[0] if draft.note.strip() else
                   f"{len(draft.asset_ids)} 张作品    ·    {len(draft.palette_ids)} 个调色盘")
        self.bio.setText("    ·    ".join(filter(None, (handle, summary))))
        self.bio.setToolTip(escape(draft.note))
        for i, link in enumerate(self.links):
            raw = draft.urls[i] if i < len(draft.urls) else ""
            title, _ = homepage(raw)
            link.setVisible(bool(title))
            link.setText(title if len(title) <= 11 else "个人网站")
            link.setToolTip(escape(raw))
        extra = len(draft.urls) - len(self.links)
        self.all_links.setVisible(extra > 0 or not draft.urls)
        self.all_links.setText(f"+{extra}" if extra > 0 else "添加主页")

    def _save(self) -> None:
        draft = self._draft()
        if self._row < 0 or draft.urls != self._current.urls:
            keys = {k for u in draft.urls if (k := profile_identity(u))}
            if keys and any(a.id != draft.id and any(profile_identity(u) in keys for u in a.urls)
                            for a in self._artists):
                if not self._confirm("其他画师已经使用相同的 X 或 Pixiv 账号，继续单独保存吗？"):
                    return
        self._run("save", partial(self.service.save, self.library, draft, new=self._row < 0))

    def _confirm(self, message: str) -> bool:
        buttons = QMessageBox.StandardButton
        return QMessageBox.question(self, "画师收藏", message, buttons.Yes | buttons.No, buttons.No) == buttons.Yes

    def _can_discard(self) -> bool:
        return not self._dirty() or self._confirm("放弃尚未保存的画师资料和关联修改？")

    def _remove(self) -> None:
        if self._confirm("移除此画师的资料和所有库中的关联，并放弃当前修改？作品和调色盘将保留。"):
            self._run("remove", partial(self.service.remove, self.library, self._current.id, confirmed=True))

    def reject(self) -> None:
        if self.busy or self.closing or self._child is not None or not self._can_discard():
            return
        self.closing = True
        self.preview.reject()
        self.art.reset()
        self.works.model.load(None)
        self.hide()
        self._finish_close()

    def _finish_close(self) -> None:
        if any(queue.pool.activeThreadCount() for queue in (
            self.tasks, self.art.tasks, self.works.model.tasks, self.preview.tasks, self.preview.analysis.tasks,
        )):
            QTimer.singleShot(20, self, self._finish_close)
        else:
            super().reject()
