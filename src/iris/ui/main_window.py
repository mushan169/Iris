"""Iris desktop library browser."""

from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from threading import Event
from typing import Literal
from uuid import UUID

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QPointF, QSignalBlocker, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QCloseEvent, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QKeySequence, QResizeEvent,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QPlainTextEdit, QPushButton,
    QInputDialog, QMessageBox, QStackedWidget, QVBoxLayout, QWidget,
)

from iris import __version__
from iris.domain.assets import Asset, AssetOrder, AssetQuery, ImageRegion
from iris.domain.folders import Folder
from iris.domain.backup import BackupProgress
from iris.domain.colors import ColorRange
from iris.domain.library import Library, LibraryError, LibraryUpgrade
from iris.domain.trash import PurgeRecovery
from iris.services import (
    AssetService, FolderService, ImportProgress, ImportReport, ImportResult, ImportService, LibraryService,
    MetadataPatch, MetadataSelection, MetadataService, PaletteService, Raster, RegionQuery, SmartFolder,
    SmartFolderService, TagSuggestion, TrashService,
)
from iris.services.artists import ArtistService
from iris.services.boards import MAX_BOARD_ITEMS, BoardItem
from iris.services.browser_drop import BrowserImage
from iris.services.extension_clip import ExtensionClip
from iris.services.resource_links import LinkService, ResourceTopic
from iris.services.resources import Resource
from iris.ui.ai_bar import AIBar
from iris.ui.app_menu import AppMenu
from iris.ui.artists import ArtistDialog
from iris.ui.asset_menu import AssetMenu
from iris.ui.asset_model import AssetModel
from iris.ui.backup import BackupDialog
from iris.ui.board_drops import BoardDrops
from iris.ui.board_source import BoardSourceDialog
from iris.ui.boards import BoardDialog
from iris.ui.browser_drop import Payload, run_import
from iris.ui.clip_bridge import ChromeDrop
from iris.ui.color_ranges import ColorRangesDialog
from iris.ui.controls import EmptyState, Footer, Header
from iris.ui.desktop_session import DesktopPreferences, DesktopSession
from iris.ui.details import DetailsPanel
from iris.ui.drops import DropController
from iris.ui.duplicates import DuplicateDialog
from iris.ui.folders import FolderPanel, FolderPicker
from iris.ui.grid import AssetGrid
from iris.ui.import_conflict import Conflict, ImportConflictDialog, ImportDecisions
from iris.ui.import_feedback import describe_import
from iris.ui.metadata import MetadataPanel
from iris.ui.palette_manager import PaletteManager
from iris.ui.preview import Preview
from iris.ui.resource_page import ResourcePage, ToolResourcesDialog
from iris.ui.search import SearchBar
from iris.ui.smart_folders import SmartDialog
from iris.ui.source_gallery import SourceGallery
from iris.ui.style import STYLE, icon
from iris.ui.suggestions import TagDialog
from iris.ui.tasks import Tasks
from iris.ui.theme import is_light, set_light, themed_style
from iris.ui.upgrade import UpgradeDialog


type Navigation = tuple[tuple[Folder, ...], tuple[str, ...], tuple[SmartFolder, ...]]
type OpenedLibrary = tuple[Library, list[ImportResult], PurgeRecovery, Navigation, bool]


def _navigation(library: Library) -> Navigation:
    return (
        FolderService(library).list_folders(), MetadataService(library).list_tags(),
        SmartFolderService(library).list_folders(),
    )


def _extract_palettes(
    library: Library, stop: Event, progress: Callable[[int, int], None],
) -> tuple[int, list[str]]:
    service = PaletteService(library)
    ready, total = service.counts()
    failures = []
    completed = 0
    for i, result in enumerate(service.index_pending(cancel=stop), 1):
        if result.error:
            failures.append(f"{result.name}    {result.error}")
        else:
            completed += 1
        progress(i, total - ready)
    return completed, failures


def _open(
    path: Path, create: bool, session: DesktopSession | None = None, *, expected_id: UUID | None = None,
    confirmed: LibraryUpgrade | None = None, backup: Path | None = None, cancel: Event | None = None,
    progress: Callable[[BackupProgress], None] | None = None,
    on_upgraded: Callable[[], None] | None = None,
) -> OpenedLibrary | LibraryUpgrade:
    recovered: list[ImportResult] = []
    purges: list[PurgeRecovery] = []
    library = LibraryService().create(path) if create else LibraryService.open_desktop(
        path, expected_id=expected_id, confirmed=confirmed, backup=backup, cancel=cancel,
        on_progress=progress, on_upgraded=on_upgraded, on_recovery=recovered.append,
        on_purge_recovery=purges.append,
    )
    if isinstance(library, LibraryUpgrade):
        return library
    navigation = _navigation(library)
    remembered = session is None or session.remember(library)
    return library, recovered, purges[0] if purges else PurgeRecovery(), navigation, remembered


def _reopen(session: DesktopSession) -> OpenedLibrary | LibraryUpgrade | None:
    try:
        previous = session.last_library()
    except LibraryError:
        session.forget()
        raise
    if previous is None:
        return None
    # A disconnected drive may be back next launch. Keep the last successful
    # selection until a different library has actually opened.
    root, identity = previous
    return _open(root, create=False, expected_id=identity)


class MainWindow(QMainWindow):
    progress = Signal(object)
    palette_progress = Signal(int, int)
    conflict = Signal(object)

    def __init__(self, *, session: DesktopSession | None = None) -> None:
        super().__init__()
        self._session = session
        self.artist_service = ArtistService(session.path.with_name("artists.json") if session else None)
        self.artist_dialog: ArtistDialog | None = None
        self.preferences = DesktopPreferences()
        self._preference_writes = 0
        self._inline_pending = False
        self._close_after_inline = False
        self.setWindowTitle(f"Iris {__version__}")
        self.setWindowIcon(icon("iris"))
        self.resize(1140, 760)
        self.setMinimumSize(840, 520)
        if is_light():
            set_light(False)
        themed_style(self, STYLE)
        self.setAcceptDrops(True)
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.progress.connect(self._progress, Qt.ConnectionType.QueuedConnection)
        self.palette_progress.connect(self._palette_progress, Qt.ConnectionType.QueuedConnection)
        self.conflict.connect(self._ask_duplicate, Qt.ConnectionType.QueuedConnection)
        self.import_dialog: ImportConflictDialog | None = None
        self._stop = Event()
        self._busy = False
        self._closing = False
        self._details = ""
        self._retry_assets: tuple[Asset, ...] = ()
        self.model = AssetModel(self)
        self.preview = Preview(self, self.model)
        self.header = Header()
        self.duplicates: DuplicateDialog | None = None
        self.tag_dialog: TagDialog | None = None
        self.smart_dialog: SmartDialog | None = None
        self.color_dialog: ColorRangesDialog | None = None
        self.palette_manager: PaletteManager | None = None
        self.boards: BoardDialog | None = None
        self.board_source: BoardSourceDialog | None = None
        self.backup_dialog: BackupDialog | None = None
        self.upgrade_dialog: UpgradeDialog | None = None
        self.search = SearchBar()
        self.footer = Footer()
        self.empty = EmptyState()
        self.grid = AssetGrid(self.model)
        self.folders = FolderPanel(self._selected_ids)
        self.folders.tree.show_counts(self.preferences.include_subfolders)
        self.ai = AIBar(lambda: (self._browse_query(), self.folders.folder_id))
        self.metadata = MetadataPanel()
        self.details = DetailsPanel(self.model, session)
        self._wide: bool | None = None
        self._reselect: UUID | None = None
        self.stack = QStackedWidget()
        self.loading = QLabel("正在读取素材…")
        self.loading.setTextFormat(Qt.TextFormat.PlainText)
        self.loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for widget in (self.empty, self.loading, self.grid):
            self.stack.addWidget(widget)
        central = QWidget()
        central.setObjectName("canvas")
        layout = QVBoxLayout(central)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)
        self.browser_tools = QWidget()
        tools = QVBoxLayout(self.browser_tools)
        tools.setSpacing(0)
        tools.setContentsMargins(0, 0, 0, 0)
        for toolbar in (self.header, self.search, self.ai):
            tools.addWidget(toolbar)
        layout.addWidget(self.browser_tools)
        # Keep the grid alive while viewing an original, even when its last
        # loaded row requests another page or the current query is empty.
        self.center = QStackedWidget()
        self.center.addWidget(self.stack)
        self.center.addWidget(self.preview)
        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(self.folders)
        self.pages = QStackedWidget()
        body.addWidget(self.pages, 1)
        self.browser = QWidget()
        self.pages.addWidget(self.browser)
        browser = QHBoxLayout(self.browser)
        browser.setContentsMargins(0, 0, 0, 0)
        browser.setSpacing(0)
        browser.addWidget(self.center, 1)
        browser.addWidget(self.details)
        browser.addWidget(self.metadata)
        self._links = LinkService(session.path.with_name("resources.json") if session else None)
        self.resources: ResourcePage | None = None
        self.tool_resources: ToolResourcesDialog | None = None
        self.source_gallery: SourceGallery | None = None
        layout.addLayout(body, 1)
        layout.addWidget(self.footer)
        self.stack.setContentsMargins(14, 8, 14, 8)
        self.footer.hide()
        self.setCentralWidget(central)
        self.drops = DropController(self)
        self.asset_menu = AssetMenu(self)

        self.header.create.triggered.connect(lambda: self.choose_library(True))
        self.header.open.triggered.connect(lambda: self.choose_library(False))
        self.header.backup.triggered.connect(lambda: self._show_backup(restore=False))
        self.header.restore.triggered.connect(lambda: self._show_backup(restore=True))
        self.header.files.clicked.connect(self.choose_files)
        self.header.folder.clicked.connect(self.choose_folder)
        self.header.sort_changed.connect(self.reload)
        self.header.reload.clicked.connect(self.refresh)
        self.header.duplicates.clicked.connect(self._find_duplicates)
        self.search.changed.connect(lambda defer: self.reload(defer=defer))
        self.search.palette_button.toggled.connect(self._toggle_colors)
        self.search.colors.multi.clicked.connect(self._edit_colors)
        self.search.colors.index.clicked.connect(self._index_palettes)
        self.search.ai.toggled.connect(self._toggle_ai)
        self.ai.searching.connect(self._searching)
        self.ai.results.connect(self._ranked)
        self.ai.board_requested.connect(self._place_region)
        self.ai.tags_ready.connect(self._show_tags)
        self.ai.cleared.connect(self.reload)
        self.folders.navigate.connect(self._navigate)
        self.folders.resources.toggled.connect(self._toggle_resources)
        self.folders.boards.clicked.connect(self._open_boards)
        self.folders.palettes.clicked.connect(self._open_palettes)
        self.folders.smart.edit.connect(self._edit_smart)
        self.folders.smart.opened.connect(lambda entry: self.refresh(smart_id=entry.id))
        self.folders.edit.connect(self._edit_folders)
        self.folders.edit_info.clicked.connect(self.edit_metadata)
        self.folders.move_to_trash.clicked.connect(lambda: self._trash_action("move"))
        self.folders.restore.clicked.connect(lambda: self._trash_action("restore"))
        self.folders.purge.clicked.connect(lambda: self._trash_action("purge"))
        self.metadata.save_requested.connect(self._save_metadata)
        self.metadata.cancelled.connect(self._cancel_metadata)
        self.footer.inspector.toggled.connect(self._sync_details)
        self.preview.opened.connect(self._preview_row)
        self.preview.closed.connect(self._return_to_grid)
        self.preview.inspector.toggled.connect(self._sync_details)
        self.preview.region_requested.connect(self._search_region)
        self.preview.board_requested.connect(self._place_region)
        self.preview.canvas.region_changed.connect(self.ai.cancel_region)
        self.ai.region_status.connect(self.preview.region_bar.search_status)
        self.details.collapse.clicked.connect(self._collapse_details)
        self.details.edit.clicked.connect(self.edit_metadata)
        self.details.edit_source.connect(self._edit_source)
        self.details.save_field.connect(self._save_field)
        self.details.filter_color.connect(self._filter_color)
        self.details.navigate.connect(self._visit_folder)
        self.search.colors.inspected.connect(self.details.show_palette)
        self.details.retry.clicked.connect(self.search.colors.refresh)
        # Serialize saves, target changes and library switches without locking the grid.
        self.details.collector.requested.connect(lambda work: self.tasks.start("saved-palettes", work))
        self.empty.primary.clicked.connect(self._primary)
        self.empty.secondary.clicked.connect(
            lambda: self.choose_folder() if self.model.library else self.choose_library(False)
        )
        self.grid.selectionModel().selectionChanged.connect(self._count)
        self.grid.preview.connect(self.preview.show_row)
        self.footer.zoom.valueChanged.connect(self.grid.set_width)
        self.footer.cancel.clicked.connect(self.cancel_batch)
        self.footer.detail.clicked.connect(self._show_details)
        self.model.page_loaded.connect(self._page_loaded)
        self.model.modelAboutToBeReset.connect(self.preview.reject)
        self.model.modelReset.connect(self._model_reset)
        self.model.failed.connect(self._page_failed)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=partial(self.choose_library, False))
        QShortcut(QKeySequence("Ctrl+N"), self, activated=partial(self.choose_library, True))
        QShortcut(QKeySequence("Ctrl+I"), self.browser, activated=self.choose_files)
        QShortcut(QKeySequence("Ctrl+E"), self.browser, activated=self.edit_metadata)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("F5"), self.browser, activated=self.refresh)
        delete = QShortcut(QKeySequence("Delete"), self.grid)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.setAutoRepeat(False)
        delete.activated.connect(self._delete_selection)
        remove = QShortcut(QKeySequence("Shift+Delete"), self.grid, activated=self._remove_selection)
        remove.setContext(Qt.ShortcutContext.WidgetShortcut)
        remove.setAutoRepeat(False)
        self.chrome_drop = ChromeDrop(self)
        self.app_menu = AppMenu(self)
        self.header.menu_button.setMenu(self.app_menu)
        if session is not None:
            self._set_busy(True)
            self.footer.message.setText("正在读取偏好设置…")
            self.tasks.start("preferences", session.preferences)

    def set_reopen_last_library(self, enabled: bool) -> None:
        self._apply_preferences(replace(self.preferences, reopen_last_library=enabled))

    def set_include_subfolders(self, enabled: bool) -> None:
        self._apply_preferences(replace(self.preferences, include_subfolders=enabled))

    def set_light_theme(self, enabled: bool) -> None:
        self._apply_preferences(replace(self.preferences, light_theme=enabled))

    def _apply_preferences(self, preferences: DesktopPreferences, *, save: bool = True) -> None:
        previous = self.preferences
        self.preferences = preferences
        self.app_menu.sync()
        if previous.light_theme != preferences.light_theme:
            set_light(preferences.light_theme)
        if previous.include_subfolders != preferences.include_subfolders:
            self.folders.tree.show_counts(preferences.include_subfolders)
            self.folders.update_actions()
            if self.model.library and self._browse_query() != self.model.query:
                self.reload()
        if save and self._session and previous != preferences:
            self._preference_writes += 1
            self.tasks.start("save-preferences", partial(self._session.remember_preferences, preferences))

    def _browse_query(self) -> AssetQuery:
        query = self.search.query()
        if self.folders.tree.browsing_subfolders():
            return replace(query, include_subfolders=True)
        return query

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        wide = event.size().width() >= 1040
        if wide != self._wide:
            self._wide = wide
            self.footer.inspector.setChecked(wide)
            if self.preview.row >= 0:
                self._sync_details()

    def _focus_search(self) -> None:
        if self.resources and self.folders.resources.isChecked():
            if self.source_gallery and self.pages.currentWidget() is self.source_gallery:
                self._return_to_resources()
            self.resources.search.setFocus()
            self.resources.search.selectAll()
            return
        if not self._busy:
            self.preview.reject()
            self.search.focus_search()

    @Slot(int)
    def _preview_row(self, row: int) -> None:
        if self.center.currentWidget() is not self.preview:
            self.browser_tools.hide()
            self.footer.hide()
            self.center.setCurrentWidget(self.preview)
        if not self.preview.reviewing:
            self.grid.selectionModel().setCurrentIndex(
                self.model.index(row), QItemSelectionModel.SelectionFlag.ClearAndSelect,
            )
        self._sync_details()

    def _return_to_grid(self) -> None:
        if self._closing:
            return
        self.center.setCurrentWidget(self.stack)
        self.browser_tools.show()
        self.footer.show()
        self._sync_details()
        if self.stack.currentWidget() is self.grid:
            self.grid.setFocus()
            QTimer.singleShot(0, self, self._reveal_selection)

    def _collapse_details(self) -> None:
        if self.preview.row >= 0:
            self.preview.inspector.setChecked(False)
            self.preview.setFocus()
        else:
            self.footer.inspector.setChecked(False)

    def _model_reset(self) -> None:
        self._reselect = None
        self._sync_details()

    @Slot()
    def _sync_details(self, *, refresh: bool = False) -> None:
        if self._closing:
            return
        library = self.model.library if not self.model.trashed else None
        self.footer.inspector.setVisible(library is not None)
        viewing = self.preview.row >= 0
        toggle = self.preview.inspector if viewing else self.footer.inspector
        visible = bool(library and toggle.isChecked() and not self.preview.reviewing and self.metadata.data is None)
        compact = viewing and not self._wide and (visible or self.metadata.data is not None)
        self.folders.setVisible(self.folders.resources.isChecked() or (
            self.model.library is not None and not compact and not self.preview.reviewing
        ))
        resized = self.details.isHidden() == visible
        self.details.setVisible(visible)
        indexes = self.grid.selectedIndexes() if library else []
        index = indexes[0] if len(indexes) == 1 else QModelIndex()
        if resized and index.isValid() and not viewing:
            QTimer.singleShot(0, self, self._reveal_selection)
        scope = self.folders.smart.active or self.folders.tree.selected_folder()
        title = scope.name if scope else "全部素材"
        if self.model.query.active or self.model.ranked:
            title += " · 搜索结果"
        changed = self.details.select(
            index if visible else QModelIndex(), len(indexes) if visible else 0, title, refresh=refresh,
        )
        colors = self.search.colors
        selected = self.model.asset(index.row()).id if index.isValid() else None
        interested = not colors.isHidden() or (visible and selected is not None)
        colors.selection(library if interested else None, selected if interested else None)
        if changed and visible and selected:
            self.details.show_palette(colors.hint.text(), colors.palette, colors.failed)

    def _reveal_selection(self) -> None:
        selected = self.grid.selectedIndexes()
        if len(selected) == 1:
            self.grid.scrollTo(selected[0])

    def _visit_folder(self, folder_id: UUID) -> None:
        if self._busy or self.model.trashed:
            return
        if folder_id not in self.folders.tree.items:
            self._notice("文件夹已变化，请刷新后重试。")
            return
        self._hide_ai()
        self.search.reset(notify=False)
        self.folders.select_target(folder_id)
        self.reload()

    def _filter_color(self, value: str) -> None:
        if not self._busy and not self.model.trashed:
            self.search.palette_button.setChecked(True)
            self.search.colors.apply_color(value)

    def _primary(self) -> None:
        if self.model.ranked:
            self.ai.clear_search()
        elif (active := self.folders.smart.active) and not active.available:
            self._edit_smart(active)
        elif self.model.query.active:
            self.search.reset()
        elif self.model.folder_id or self.model.trashed:
            self.folders.show_all()
        elif self.model.library:
            self.choose_files()
        else:
            self.choose_library(True)

    def _selected_ids(self) -> tuple[UUID, ...]:
        return tuple(self.model.asset(index.row()).id for index in self.grid.selectedIndexes())

    def _show_backup(self, *, restore: bool) -> None:
        if self._busy or (not restore and self.model.library is None):
            return
        self._set_busy(True)
        self.model.paging_paused = True
        self.backup_dialog = BackupDialog(self, self.model.library, restore=restore)
        self.backup_dialog.finished.connect(self._end_backup)
        self.backup_dialog.open()

    def _end_backup(self) -> None:
        if self.backup_dialog is None:
            return
        root = self.backup_dialog.open_root
        self.backup_dialog.deleteLater()
        self.backup_dialog = None
        self._set_busy(False)
        if root is not None:
            self.open_library(root)
        elif self.stack.currentWidget() is self.loading and self.ai.source is None:
            self.reload()

    def _place_region(self, asset_id: UUID, region: ImageRegion) -> None:
        self._open_boards(region=(asset_id, region))

    def _open_boards(
        self, *, add_selection: bool = False, region: tuple[UUID, ImageRegion] | None = None,
    ) -> None:
        if self._busy or self.model.trashed or not self.model.library:
            return
        if self.boards is not None:
            if self.boards.isMinimized():
                self.boards.showNormal()
            self.boards.raise_()
            self.boards.activateWindow()
            if region:
                self.boards.place_region(*region)
            elif add_selection:
                self.boards.add.click()
            return
        board = BoardDialog(self.model.library, self._selected_ids(), initial_region=region)
        self.boards = board
        BoardDrops(self, board, self.model.library)
        board.finished.connect(self._end_boards)
        board.cancel_import.clicked.connect(self.cancel_batch)
        board.browse_requested.connect(self._browse_board)
        board.region_requested.connect(self._show_board_source)
        board.resources_requested.connect(partial(self._open_tool_resources, board))
        # Leave the grid reachable on the same screen, even on a small laptop.
        screen = self.screen().availableGeometry()
        board.resize(min(1080, screen.width() // 2), min(710, screen.height() - 80))
        board.move(screen.right() - board.width() - 16, screen.center().y() - board.height() // 2)
        board.show()

    def _show_board_source(self, item: BoardItem) -> None:
        board = self.boards
        if (self._busy or not self.model.library or not board or board.busy or board._closing
                or self.board_source is not None or item.status != "active"
                or item.asset_id is None or item.region is None):
            return
        dialog = self.board_source = BoardSourceDialog(board, self.model, item.asset_id, item.region)
        dialog.finished.connect(self._end_board_source)
        dialog.show()

    def _end_board_source(self) -> None:
        if self.board_source is not None:
            self.board_source.deleteLater()
            self.board_source = None

    def _browse_board(self) -> None:
        board = self.boards
        if not board or board.busy or not board.board or self._busy:
            return
        files, _ = QFileDialog.getOpenFileNames(
            board, "添加图片到参考板", "", "图片 (*.jpg *.jpeg *.png *.bmp *.webp);;所有文件 (*)"
        )
        if files and self.boards is board:
            center = board.canvas.mapToScene(board.canvas.viewport().rect().center())
            self.import_paths(files, board_point=center)

    def _end_boards(self) -> None:
        if self.board_source is not None:
            # A dismissed viewer may still own a running decode. Keep its Qt parent alive.
            self.board_source.finished.connect(self._end_boards)
            self.board_source.reject()
            return
        if self.boards is not None:
            self.boards.deleteLater()
            self.boards = None

    def _navigate(self) -> None:
        self.folders.resources.setChecked(False)
        if self.folders.smart.active:
            self.folders.smart.set_active(None)
            self.search.reset(notify=False)
        self.reload()

    def _toggle_resources(self, active: bool) -> None:
        if active:
            if self.resources is None:
                self.resources = ResourcePage(self._links)
                self.pages.addWidget(self.resources)
                self.folders.layout().addWidget(self.resources.sidebar, 1)
                self.resources.back.clicked.connect(self.folders.resources.click)
                self.resources.source_requested.connect(self._browse_source)
                self.resources.sidebar.artists.clicked.connect(self._open_artists)
            self.drops.clear()
            self.pages.setCurrentWidget(self.resources)
            self.browser_tools.hide()
            self.footer.hide()
            self.folders.library_tools.hide()
            self.resources.sidebar.show()
            self.resources.enter(self.model.library)
        elif self.resources:
            # The original widgets still own their draft, selection, zoom and scroll position.
            if self.source_gallery and self.pages.currentWidget() is self.source_gallery:
                self.source_gallery.clear()
            self.resources.leave()
            self.resources.sidebar.setEnabled(True)
            self.resources.sidebar.hide()
            self.folders.library_tools.show()
            self.browser_tools.setVisible(self.preview.row < 0)
            self.footer.setVisible(self.preview.row < 0)
            self.centralWidget().layout().activate()
            self.pages.setCurrentWidget(self.browser)
            self._sync_details()
            if self.metadata.data is None:
                (self.preview if self.preview.row >= 0 else self.grid).setFocus()
        self.folders.update_actions()

    def _open_artists(self) -> None:
        if self.artist_dialog or not self.model.library:
            return
        selection = () if self.model.trashed else self._selected_ids()
        dialog = ArtistDialog(self, self.artist_service, self.model.library, selection)
        self.artist_dialog = dialog
        dialog.finished.connect(self._end_artists)
        dialog.open()

    def _end_artists(self) -> None:
        self.artist_dialog.deleteLater()
        self.artist_dialog = None

    def _browse_source(self, site: Resource) -> None:
        if not self.resources or not self.resources.isVisible() or not self.resources.sources:
            return
        if self.source_gallery is None:
            self.source_gallery = SourceGallery()
            self.pages.addWidget(self.source_gallery)
            self.source_gallery.back.clicked.connect(self._return_to_resources)
        self.resources.sidebar.setEnabled(False)
        self.pages.setCurrentWidget(self.source_gallery)
        self.source_gallery.browse(self.resources.sources, site)

    def _return_to_resources(self) -> None:
        if not self.resources or not self.source_gallery:
            return
        self.source_gallery.clear()
        self.resources.sidebar.setEnabled(True)
        self.pages.setCurrentWidget(self.resources)
        self.resources.refresh_sources()

    def _open_tool_resources(self, owner: QDialog, topic: ResourceTopic) -> None:
        if self.tool_resources or self._closing or not owner.isVisible() or not owner.isEnabled():
            return
        if owner is self.boards and (self._busy or self.boards.busy or self.boards._closing):
            return
        if self.resources and self.resources.busy:
            # Finish any directory write before handing the shared service to the tool.
            QTimer.singleShot(25, owner, partial(self._open_tool_resources, owner, topic))
            return
        if self.resources and (self.resources.editor or self.resources.review):
            # An independent board can remain interactive during a main-window link edit.
            pending = self.resources.editor or self.resources.review
            pending.raise_()
            pending.activateWindow()
            return
        dialog = self.tool_resources = ToolResourcesDialog(owner, self._links, topic)
        dialog.finished.connect(self._end_tool_resources)
        dialog.show()
        dialog.page.activate()

    def _end_tool_resources(self) -> None:
        dialog, self.tool_resources = self.tool_resources, None
        if dialog:
            if (self.resources and self.folders.resources.isChecked()
                    and self.resources.directory != dialog.page.directory):
                self.resources.reload_links()
            dialog.deleteLater()

    def _open_palettes(self) -> None:
        if self._busy or self.model.trashed or not self.model.library:
            return
        collector = self.details.collector
        if collector.pending:
            QTimer.singleShot(25, self, self._open_palettes)
            return
        self._set_busy(True)
        manager = PaletteManager(self, self.model, collector.catalog, self._session)
        self.palette_manager = manager
        manager.resources.clicked.connect(lambda: self._open_tool_resources(manager, ResourceTopic.COLORS))
        manager.requested.connect(lambda work: self.tasks.start("palette-manager", work))
        manager.finished.connect(self._end_palettes)
        manager.open()
        manager.refresh()

    def _end_palettes(self) -> None:
        manager = self.palette_manager
        self.palette_manager = None
        self._set_busy(False)
        if manager is not None:
            collector = self.details.collector
            if (manager.modified or manager.catalog.targets != collector.catalog.targets
                    or manager.catalog.groups != collector.catalog.groups):
                collector.refresh_target(manager.target_id)
            if manager.search_ranges and manager.result() == QDialog.DialogCode.Accepted:
                self.search.palette_button.setChecked(True)
                self.search.colors.apply_ranges(manager.search_ranges)
            manager.deleteLater()

    def _edit_smart(self, entry: SmartFolder | None) -> None:
        if self._busy or self.model.trashed or not self.model.library:
            return
        if entry is None and self.search.colors.ranges:
            self._notice("智能文件夹暂不支持多色条件。请先清除多色筛选。")
            return
        self._set_busy(True)
        self.smart_dialog = SmartDialog(
            self, SmartFolderService(self.model.library), self.folders.folders,
            self.search, self.folders.folder_id, entry,
        )
        self.smart_dialog.requested.connect(lambda work: self.tasks.start("smart-write", work))
        self.smart_dialog.finished.connect(self._end_smart)
        self.smart_dialog.open()

    def _end_smart(self, result: int) -> None:
        dialog = self.smart_dialog
        if dialog is None:
            return
        self.smart_dialog = None
        dialog.deleteLater()
        self._set_busy(False)
        if result == QDialog.DialogCode.Accepted:
            if dialog.saved:
                self._notice("已保存智能文件夹")
                self.refresh(smart_id=dialog.saved.id)
            else:
                self._notice("已删除智能文件夹，素材已保留")
                self.refresh()
        elif self.stack.currentWidget() is self.loading and self.ai.source is None:
            self.reload()

    def _sync_smart(self, entries: tuple[SmartFolder, ...], selected: UUID | None) -> None:
        menu = self.folders.smart
        menu.populate(entries)
        previous = menu.active
        if not previous and selected is None:
            return
        target = selected or previous.id
        rule = next((item for item in entries if item.id == target), None)
        if rule is None:
            if selected:
                self._notice("智能文件夹已删除，请重新选择。")
            if previous and previous.id == target:
                menu.set_active(None)
                self.search.reset(notify=False)
                self._hide_ai()
        elif selected is not None or rule != previous:
            self._hide_ai()
            self.grid.clearSelection()
            self.folders.clear_tree()
            menu.set_active(rule)
            self.search.apply_query(rule.query)
            self.search.palette_button.setChecked(rule.query.color is not None)
            if not rule.available:
                self._notice("原文件夹已删除，请编辑智能文件夹的范围。")
        self.folders.update_actions()

    def _find_duplicates(self) -> None:
        if self._busy or not self.model.library or self.model.trashed:
            return
        self._set_busy(True)
        self.duplicates = DuplicateDialog(self, self.model.library)
        if self.boards:
            self.duplicates.protected = self.boards.new_assets()
        self.duplicates.finished.connect(self._end_duplicates)
        self.duplicates.open()

    def _end_duplicates(self) -> None:
        dialog = self.duplicates
        if dialog is None:
            return
        self.duplicates = None
        dialog.deleteLater()
        self._set_busy(False)
        if dialog.moved:
            if self.boards:
                self.boards.canvas.update_assets(tuple(dialog.moved_ids), "trashed")
            self._notice(f"已将 {dialog.moved} 张候选素材移入回收站")
        if dialog.moved or dialog.stale:
            self.refresh()
        elif self.stack.currentWidget() is self.loading and self.ai.source is None:
            self.reload()

    def _show_tags(self, asset: Asset, tags: tuple[TagSuggestion, ...], thumbnail: Raster) -> None:
        if self._busy or self.model.trashed or self._selected_ids() != (asset.id,):
            return
        self._set_busy(True)
        self.tag_dialog = TagDialog(self, asset, tags, thumbnail, self.ai.model.currentText())
        self.tag_dialog.requested.connect(self._add_tags)
        self.tag_dialog.finished.connect(self._end_tags)
        self.tag_dialog.open()

    def _add_tags(self, names: tuple[str, ...]) -> None:
        if self.tag_dialog is not None and self.model.library:
            self.tasks.start("suggested-tags", partial(
                MetadataService(self.model.library).add_suggested_tags,
                self.tag_dialog.asset_id, names, confirmed=True,
            ))

    def _end_tags(self, result: int) -> None:
        dialog = self.tag_dialog
        if dialog is None:
            return
        self.tag_dialog = None
        self._set_busy(False)
        if result == QDialog.DialogCode.Accepted:
            self._notice(f"已添加 {dialog.added} 个标签" if dialog.added else "所选标签已存在")
            self.refresh(reload=self.model.query.active)
        dialog.deleteLater()

    def _edit_colors(self) -> None:
        if self._busy or self.model.trashed or not self.model.library:
            return
        bar = self.search.colors
        single = bar.query()
        ranges = (ColorRange(single),) if single else bar.ranges
        self._set_busy(True)
        self.color_dialog = ColorRangesDialog(self, ranges=ranges)
        self.color_dialog.finished.connect(self._end_colors)
        self.color_dialog.open()

    def _end_colors(self, result: int) -> None:
        dialog, self.color_dialog = self.color_dialog, None
        if dialog is None:
            return
        self._set_busy(False)
        if result == QDialog.DialogCode.Accepted:
            self.search.colors.apply_ranges(dialog.ranges)
        dialog.deleteLater()

    def _toggle_colors(self, enabled: bool) -> None:
        colors = self.search.colors
        if enabled and self.model.library and not self.folders.in_trash:
            colors.show()
        else:
            active = colors.query() is not None or bool(colors.ranges)
            self.search.picker.hide()
            colors.hide()
            colors.reset()
            if active:
                self.reload()
        self._sync_details()

    def _index_palettes(self) -> None:
        if self._busy or not self.model.library or self.model.trashed:
            return
        self._set_busy(True, batch=True)
        self.grid.setEnabled(False)
        self._stop = Event()
        self._notice("正在准备提取全库色板…")
        self.tasks.start("palettes", partial(
            _extract_palettes, self.model.library, self._stop, self.palette_progress.emit,
        ))

    @Slot(int, int)
    def _palette_progress(self, processed: int, total: int) -> None:
        self.footer.progress.setRange(0, total)
        self.footer.progress.setValue(processed)
        if not self._stop.is_set():
            self.footer.message.setText(f"正在提取色板  {processed} / {total}")

    def _search_region(self, request: RegionQuery) -> None:
        if self._busy or self.model.trashed or self.model.library is None:
            return
        with QSignalBlocker(self.search.ai):
            self.search.ai.setChecked(True)
        self.ai.search_region(self.model.library, request)

    def _toggle_ai(self, enabled: bool) -> None:
        if enabled and self.model.library and not self.folders.in_trash:
            self.ai.activate(self.model.library)
        else:
            self._hide_ai()
            if self.model.ranked:
                self.reload()

    def _hide_ai(self) -> None:
        if not self.ai.isHidden():
            self.ai.dismiss()
        with QSignalBlocker(self.search.ai):
            self.search.ai.setChecked(False)
        self.header.similarity.hide()
        self.header.sort.show()

    def _searching(self) -> None:
        self.loading.setText("正在按相似度检索…")
        self.stack.setCurrentWidget(self.loading)
        self.header.sort.hide()
        self.header.similarity.show()
        self._ranked((), pending=True)

    def _ranked(self, hits: tuple[tuple[Asset, float], ...], *, pending: bool = False) -> None:
        if self._closing or not self.model.library:
            return
        self.model.load(
            self.model.library, self.model.order, self.folders.folder_id, self._browse_query(),
            ranking=hits,
        )
        if not pending:
            self._page_loaded(len(hits))
        else:
            self._count()

    def _confirm_purge(self, assets: tuple[Asset, ...]) -> bool:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("永久删除")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setText(f"永久删除选中的 {len(assets)} 张素材？")
        names = "、".join(asset.image.name[:60] for asset in assets[:3])
        dialog.setInformativeText(
            names + (" 等" if len(assets) > 3 else "")
            + "\n\n将删除库内原图、素材信息和归类，无法撤销。导入前的源文件不受影响。"
        )
        remove = dialog.addButton("永久删除", QMessageBox.ButtonRole.DestructiveRole)
        remove.setObjectName("danger")
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        confirmed = dialog.clickedButton() == remove
        dialog.deleteLater()
        return confirmed

    def _remove_selection(self) -> None:
        if not self._busy and self.folders.tree.selected_folder() and not self.model.trashed:
            self.folders.remove.click()

    def _delete_selection(self) -> None:
        if self.folders.tree.selected_folder():
            self._remove_selection()
        else:
            self._trash_action("move")

    def _trash_action(self, action: Literal["move", "restore", "purge"]) -> None:
        if self._busy or not self.model.library or self.model.trashed != (action != "move"):
            return
        selected = tuple(self.model.asset(i.row()) for i in self.grid.selectedIndexes())
        if not selected:
            return
        ids = tuple(asset.id for asset in selected)
        if self.boards and action == "move" and self.boards.new_assets().intersection(ids):
            self._notice("请先保存参考板或移出刚添加的图片，再将素材移至回收站。")
            return
        service = TrashService(self.model.library)
        if action == "move":
            if self.folders.tree.selected_folder() and QMessageBox.question(
                self, "移至回收站", f"从全部文件夹移除这 {len(ids)} 张素材并移至回收站？"
                "\n只想移出当前文件夹，请取消后按 Delete。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            ) != QMessageBox.StandardButton.Yes:
                return
            work = partial(service.move_to_trash, ids)
            message = "已移至回收站"
        elif action == "restore":
            work = partial(service.restore, ids)
            message = "已恢复"
        else:
            if not self._confirm_purge(selected):
                return
            work = partial(service.delete_permanently, ids, confirmed=True, expected=selected)
            message = "已永久删除"
        self._set_busy(True)
        self.grid.setEnabled(False)
        self._notice("正在更新回收站…" if action == "move" else "正在校验并处理库内原图…")
        self.tasks.start(("trash", message, action, ids), work)

    def edit_metadata(self) -> None:
        self._begin_edit()

    def _edit_source(self, draft: str) -> None:
        if len(self._selected_ids()) == 1:
            self._begin_edit(draft)

    def _begin_edit(self, source_draft: str | None = None) -> None:
        if (self._busy or self.model.trashed or self.preview.reviewing
                or not self.model.library or not (ids := self._selected_ids())):
            return
        if self.details.inline.field:
            self.details.submit_field()
            if self.details.inline.field:
                return
        # Pin both the library and selection until the edit has finished.
        self._set_busy(True)
        self.grid.setEnabled(False)
        self._notice("正在读取素材信息…")
        name = self.grid.selectedIndexes()[0].data() if len(ids) == 1 else ""
        self.tasks.start(
            ("metadata-read", name, source_draft), partial(MetadataService(self.model.library).read, ids),
        )

    def _save_field(
        self, target: tuple[Library, UUID], change: str | MetadataPatch, adopting: bool,
    ) -> None:
        # Focus can move the selection before a blur save. Always use the editor's original ID.
        library, asset_id = target
        if self._busy or self._closing or self.model.trashed or self.model.library != library:
            self.details.inline.fail("当前无法保存，请稍后重试。")
            return
        if isinstance(change, str):
            work = partial(AssetService(library).rename, asset_id, change)
        elif adopting and change.source_url and change.source_url.strip():
            work = partial(MetadataService(library).adopt_source, asset_id, change)
        else:
            work = partial(MetadataService(library).update, (asset_id,), change)
        self._inline_pending = True
        self._set_busy(True)
        self.tasks.start(("inline", asset_id, change), work)

    def _field_saved(self, asset_id: UUID, change: str | MetadataPatch, error: str) -> None:
        self._inline_pending = False
        closing, self._close_after_inline = self._close_after_inline, False
        self._set_busy(False)
        if error:
            if self.details.inline.saving:
                self.details.inline.fail(error)
            self._notice(error)
            return
        self.details.end_field()
        if closing:
            QTimer.singleShot(0, self.close)
            return
        self._notice("已保存素材信息")
        rename = isinstance(change, str)
        if rename:
            self.model.display_rename(asset_id, change)
            row = self.preview.row
            if row >= 0 and not self.preview.reviewing and self.model.asset(row).id == asset_id:
                self.preview.display_title(self.model.asset(row))
        reorder = (rename and self.model.order == "name") or (
            not rename and change.rating is not None and self.model.order == "rating"
        )
        reload = self.model.query.active or self.folders.smart.active is not None or reorder
        if reload or (not rename and (change.add_tags or change.remove_tags)):
            self.refresh(reload=reload, retain=asset_id)
        elif self._selected_ids() == (asset_id,):
            self._sync_details(refresh=True)

    def _save_metadata(self, patch: MetadataPatch) -> None:
        if not self.metadata.data or not self.model.library or not self.metadata.isEnabled():
            return
        if patch == MetadataPatch():
            self._end_metadata("素材信息未更改")
            return
        self.metadata.setEnabled(False)
        self._notice("正在保存素材信息…")
        service = MetadataService(self.model.library)
        ids = self.metadata.data.asset_ids
        if self.metadata.adopting_source and patch.source_url:
            work = partial(service.adopt_source, ids[0], patch)
        else:
            work = partial(service.update, ids, patch)
        self.tasks.start("metadata-save", work)

    def _cancel_metadata(self) -> None:
        if self.metadata.isEnabled() and self.metadata.can_discard():
            self._end_metadata("")

    def _end_metadata(self, message: str) -> None:
        self.metadata.hide()
        self.metadata.data = None
        self._sync_details()
        self.grid.setEnabled(True)
        self._set_busy(False)
        self._notice(message)
        if self.preview.row >= 0:
            self.preview.setFocus()
        else:
            self.grid.setFocus()

    def _edit_folders(self, work: Callable[[], object], message: str, reload: bool) -> None:
        if not self._busy:
            self._set_busy(True)
            self._notice("正在更新文件夹…")
            self.tasks.start(("edit", message, reload), work)

    def refresh(
        self, *, reload: bool = True, smart_id: UUID | None = None, retain: UUID | None = None,
    ) -> None:
        if self.model.library and not self._busy:
            if self.details.inline.field:
                self.details.submit_field()
                if self.details.inline.field:
                    return
            self._set_busy(True)
            self.tasks.start(("navigation", reload, smart_id, retain), partial(_navigation, self.model.library))

    def choose_library(self, create: bool) -> None:
        if self._busy:
            return
        title = "选择或新建一个空文件夹作为素材库" if create else "打开 Iris 素材库文件夹"
        path = QFileDialog.getExistingDirectory(self, title, options=(
            QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontResolveSymlinks
        ))
        if path:
            self.open_library(Path(path), create=create)

    def _set_busy(self, busy: bool, batch: bool = False) -> None:
        if busy:
            self.folders.resources.setChecked(False)
        self._busy = busy
        if self.boards:
            self.boards.set_browser_busy(busy)
        if busy:
            self.ai.cancel_suggestions()
            self.ai.cancel_region()
            self.drops.clear()
        # Imports and new palette matches can shift offsets while paging.
        self.model.paging_paused = batch
        self.header.setEnabled(not busy)
        self.search.setEnabled(not busy)
        self.ai.setEnabled(not busy)
        self.folders.set_library_enabled(not busy)
        self.folders.resources.setEnabled(not busy)
        self.details.setEnabled(not busy)
        self.preview.setEnabled(not busy)
        self.footer.inspector.setEnabled(not busy)
        self.empty.setEnabled(not busy)
        self.footer.busy(batch)
        if busy:
            self.footer.detail.hide()
            self.footer.setVisible(self.preview.row < 0 or batch)
        else:
            self.footer.detail.setVisible(bool(self._details))
            if self.preview.row >= 0:
                self.footer.hide()

    def open_library(self, root: Path, *, create: bool = False) -> None:
        if self._busy or self.tool_resources or self.artist_dialog:
            return
        if self.board_source is not None:
            self.board_source.reject()
            if self.board_source is not None:
                QTimer.singleShot(30, partial(self.open_library, root, create=create))
                return
        if self.boards is not None:
            if self.boards.busy:
                self._notice("请等参考板处理完成再切换素材库。")
                return
            self.boards.reject()
            if self.boards is not None:
                if self.boards._closing:
                    QTimer.singleShot(30, partial(self.open_library, root, create=create))
                return
        self.chrome_drop.revoke()
        if self.model.library:
            self._toggle_ai(False)
        self._set_busy(True)
        self.footer.message.setText("正在创建素材库…" if create else "正在打开素材库…")
        self.tasks.start("library", partial(_open, root, create, self._session))

    def _confirm_upgrade(self, destination: Path | None) -> None:
        dialog = self.upgrade_dialog
        if dialog is None:
            return
        request = dialog.upgrade
        self.tasks.start("upgrade", partial(
            _open, request.library.root, False, self._session, expected_id=request.library.id,
            confirmed=request, backup=destination, cancel=dialog.stop, progress=dialog.progress.emit,
            on_upgraded=dialog.committed.set,
        ))

    def _end_upgrade(self, result: int) -> None:
        dialog, self.upgrade_dialog = self.upgrade_dialog, None
        if dialog:
            dialog.deleteLater()
        if result == QDialog.DialogCode.Rejected:
            self._set_busy(False)
            self._notice("已取消打开旧版素材库。")

    def reload(self, order: AssetOrder | None = None, *, defer: bool = False) -> None:
        if self.model.library and not self._busy:
            self.search.colors.set_pending(None)
            if rule := self.folders.smart.active:
                self.folders.smart.set_active(rule, modified=self.search.query() != rule.query)
            if self.folders.in_trash != self.model.trashed:
                self.search.reset(notify=False)
            self.search.ai.setVisible(not self.folders.in_trash)
            self.header.duplicates.setVisible(not self.folders.in_trash)
            self.search.palette_button.setVisible(not self.folders.in_trash)
            if self.folders.in_trash:
                self.search.palette_button.setChecked(False)
                self._hide_ai()
            if self.ai.source is not None:
                self.ai.repeat(defer=defer)
                return
            self.header.similarity.hide()
            self.header.sort.show()
            self.loading.setText("正在读取素材…")
            self.stack.setCurrentWidget(self.loading)
            self.model.load(
                self.model.library, order or self.model.order, self.folders.folder_id,
                self._browse_query(), defer=defer, trashed=self.folders.in_trash,
            )
            self._count()

    def _page_loaded(self, total: int) -> None:
        if self._closing:
            return
        if self.model.query.color_ranges and self.model.query == self._browse_query():
            self.search.colors.set_pending(self.model.pending_colors)
        self._count()
        if self.stack.currentWidget() != self.grid:
            if not total:
                if self.model.ranked:
                    self.empty.set_empty_query()
                    self.empty.title.setText("没有符合条件的已索引素材")
                    self.empty.subtitle.setText("请检查筛选条件，或更新全库索引后再试。")
                    self.empty.primary.setText("返回普通列表")
                elif (active := self.folders.smart.active) and not active.available:
                    self.empty.set_empty_query()
                    self.empty.title.setText("智能文件夹的范围已失效")
                    self.empty.subtitle.setText("原文件夹已删除，请重新选择查找范围。")
                    self.empty.primary.setText("编辑智能文件夹")
                elif self.model.query.active:
                    self.empty.set_empty_query()
                    if self.model.query.color_ranges:
                        self.empty.subtitle.setText("请补齐色板，或放宽各色的容差和占比。小面积颜色可能未进入前五个主色。")
                    elif self.model.query.color:
                        self.empty.subtitle.setText("请先提取全库色板，或向左调低颜色准确度后再试。")
                elif self.model.trashed:
                    self.empty.set_empty_trash()
                elif self.model.folder_id:
                    self.empty.set_empty_folder()
                else:
                    self.empty.set_library(True)
            self.stack.setCurrentWidget(self.grid if total else self.empty)
            if total:
                self.grid.scrollToTop()
                focus = QApplication.focusWidget()
                if (not self.search.picker.isVisible() and not self.folders.tree.hasFocus()
                        and not self.search.isAncestorOf(focus)
                        and not self.ai.isAncestorOf(focus)):
                    self.grid.setFocus()
        # After an edit, only select the original ID if it still matches the loaded page.
        target, self._reselect = self._reselect, None
        if target and not self.grid.selectedIndexes():
            for row in range(self.model.rowCount()):
                if self.model.asset(row).id == target:
                    self.grid.setCurrentIndex(self.model.index(row))
                    break

    def _page_failed(self, error: str) -> None:
        if not self.model.rowCount():
            self.loading.setText("读取素材失败，请按 F5 重试。")
            self.stack.setCurrentWidget(self.loading)
        self._count()
        self._notice(error)

    def _count(self) -> None:
        indexes = self.grid.selectionModel().selectedIndexes()
        selected = len(indexes)
        asset = self.model.asset(indexes[0].row()) if selected == 1 else None
        self.ai.selection(asset)
        self._sync_details()
        self.folders.selection_count = selected
        if self.boards is not None:
            self.boards.set_selection(() if self.model.trashed else self._selected_ids())
        self.folders.update_actions()
        label = "找到" if self.model.query.active else "共"
        text = f"{label} {self.model.total} 张"
        if self.model.ranked:
            text = f"相似度排序    {self.model.total} 张"
        if self.model.trashed:
            text = "回收站    " + text
        elif self.model.query.include_subfolders:
            text += " · 含子文件夹"
        self.footer.count.setText(text + (f"    已选 {selected} 张" if selected else ""))

    def choose_files(self) -> None:
        if self.model.library and not self._busy:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "选择图片", "", "图片和 Iris 图片包 (*.jpg *.jpeg *.png *.bmp *.webp *.irisclip);;所有文件 (*)"
            )
            self.import_paths(paths)

    def choose_folder(self) -> None:
        if self.model.library and not self._busy:
            path = QFileDialog.getExistingDirectory(self, "导入文件夹")
            if path:
                self.import_paths([path])

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        self.drops.enter(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        self.drops.move(event)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.drops.leave(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self.drops.drop(event)

    def move_assets(self, folder_id: UUID, ids: tuple[UUID, ...]) -> None:
        if self._busy or not self.model.library or self.model.trashed or not ids:
            return
        current = self.folders.tree.selected_folder()
        source = current.id if current else None
        if source == folder_id:
            self._notice("请从图片所属的子文件夹移入当前文件夹。"
                         if self.model.query.include_subfolders else "素材已在当前文件夹")
            return
        self._edit_folders(
            partial(self.folders.service.move_assets, source, folder_id, ids),
            "已移动", reload=source is not None,
        )

    def add_dropped_assets(self, folder_id: UUID, ids: tuple[UUID, ...]) -> None:
        if self._busy or not self.model.library or self.model.trashed or not ids:
            return
        self._assign(folder_id, ids)

    def _assign(self, folder_id: UUID, ids: tuple[UUID, ...], *, retry: bool = False) -> None:
        self._set_busy(True)
        self.footer.message.setText("正在添加到文件夹…")
        self.tasks.start(
            ("assign", folder_id, len(ids), retry),
            partial(self.folders.service.add_assets, folder_id, ids),
        )

    def import_web_image(
        self, image: BrowserImage | ExtensionClip, payload: Payload, folder_id: UUID | None,
    ) -> None:
        library = self.model.library
        if self._busy or not library or self._closing:
            return
        self._set_busy(True, batch=True)
        self._stop = Event()
        self.footer.message.setText("正在导入网页图片…")
        decisions = ImportDecisions(library, self._stop, self.conflict.emit)
        self.tasks.start("import", partial(
            run_import, library, image, payload, folder_id, self._stop, decisions, self.artist_service,
        ))

    def import_paths(
        self, paths: list[str | Path], *, folder_id: UUID | None = None, board_point: QPointF | None = None,
    ) -> None:
        if self._busy or not self.model.library or not paths:
            return
        if board_point is None and any(Path(path).suffix.lower() == ".irisclip" for path in paths):
            if len(paths) != 1:
                self._notice("请单独选择一个 .irisclip 图片包。")
                return
            self.import_web_image(ExtensionClip(Path(paths[0])), None, folder_id)
            return
        if board_point is not None:
            if self.boards is None or self.boards.busy:
                return
            if len(self.boards.canvas.pieces) + len(paths) > MAX_BOARD_ITEMS:
                self.boards._error(f"每块参考板最多放置 {MAX_BOARD_ITEMS} 张图，请减少所选数量。")
                return
            self.boards.begin_import(board_point, len(paths))
        self._set_busy(True, batch=True)
        self._stop = Event()
        self.footer.message.setText("正在扫描文件…")
        decisions = ImportDecisions(self.model.library, self._stop, self.conflict.emit)
        service = ImportService(self.model.library, resolve_duplicate=decisions)
        self.tasks.start("import", partial(
            service.import_paths, tuple(paths), files_only=board_point is not None,
            on_progress=self.progress.emit, cancel=self._stop, folder_id=folder_id,
        ))

    @Slot(object)
    def _ask_duplicate(self, request: Conflict) -> None:
        if self._stop.is_set() or self._closing:
            request.ready.set()
            return
        self.chrome_drop.pending_import()
        owner = self.boards if self.boards and self.boards.importing else self
        dialog = ImportConflictDialog(owner, request)
        self.import_dialog = dialog

        def finish() -> None:
            self.import_dialog = None
            dialog.deleteLater()
            request.ready.set()

        dialog.finished.connect(finish)
        dialog.open()

    def cancel_batch(self) -> None:
        self._stop.set()
        if self.import_dialog:
            self.import_dialog.reject()
        self.footer.cancel.setEnabled(False)
        self.footer.message.setText("正在取消…")
        if self.boards and self.boards.importing:
            self.boards.cancel_import.setEnabled(False)
            self.boards.cancel_import.setText("正在取消…")

    @Slot(object)
    def _progress(self, progress: ImportProgress) -> None:
        self.footer.progress.setRange(0, progress.total)
        self.footer.progress.setValue(progress.processed)
        if not self._stop.is_set():
            message = f"正在导入  {progress.processed} / {progress.total}"
            self.footer.message.setText(message)
            if self.boards and self.boards.importing:
                self.boards.cancel_import.setText(f"{message}    ·    取消导入")

    @Slot(object, object, str)
    def _finished(self, key: str | tuple, result: object, error: str) -> None:
        if self._closing:
            return
        if key == "preferences" and self._session:
            if isinstance(result, DesktopPreferences):
                self._apply_preferences(result, save=False)
            if self.preferences.reopen_last_library:
                self.footer.message.setText("正在打开上次使用的素材库…")
                self.tasks.start("startup", partial(_reopen, self._session))
            else:
                self._set_busy(False)
                self.footer.hide()
            return
        if key == "save-preferences":
            self._preference_writes -= 1
            if not result and not self._preference_writes:
                self._notice("无法保存偏好设置，本次更改仅在当前窗口有效。", self._details, self._retry_assets)
                self.footer.show()
            return
        if isinstance(result, LibraryUpgrade):
            dialog = self.upgrade_dialog = UpgradeDialog(self, result)
            dialog.requested.connect(self._confirm_upgrade)
            dialog.finished.connect(self._end_upgrade)
            dialog.open()
            return
        if key == "upgrade" and self.upgrade_dialog is not None:
            dialog = self.upgrade_dialog
            if error and dialog.committed.is_set():
                dialog.accept()
                self._set_busy(False)
                self._notice("数据库已升级，但打开素材库失败。请检查详情后重新打开。", error)
                return
            if error:
                dialog.failed(error)
                if dialog.stop.is_set():
                    dialog.reject()
                return
            dialog.accept()
            key = "library"
        if key == "saved-palettes":
            self.details.collector.finished(result, error)
            return
        if key == "palette-manager":
            if self.palette_manager:
                self.palette_manager.finished_work(result, error)
            return
        if key == "smart-write" and self.smart_dialog is not None:
            if error:
                self.smart_dialog.show_error(error)
            else:
                self.smart_dialog.saved = result if isinstance(result, SmartFolder) else None
                self.smart_dialog.accept()
            return
        if key == "suggested-tags" and self.tag_dialog is not None:
            if error:
                self.tag_dialog.setEnabled(True)
                self.tag_dialog.error.setText(error)
                self.tag_dialog.error.show()
            elif isinstance(result, int):
                self.tag_dialog.added = result
                self.tag_dialog.accept()
            return
        if isinstance(key, tuple) and key[0] == "inline":
            self._field_saved(key[1], key[2], error)
            return
        if isinstance(key, tuple) and key[0] == "metadata-read":
            if isinstance(result, MetadataSelection):
                self.details.hide()
                self.metadata.populate(result, key[1], key[2])
                self.folders.resources.setEnabled(True)
                self._sync_details()
                self._notice("")
            else:
                self._end_metadata(error)
            return
        if key == "metadata-save":
            if error:
                self.metadata.setEnabled(True)
                self.metadata.error.setText(error)
                self.metadata.error.show()
                self._notice("保存失败，已保留编辑内容")
            else:
                ids = self.metadata.data.asset_ids
                self._end_metadata(f"已保存 {result} 张素材的信息")
                self.refresh(
                    reload=self.model.query.active or self.model.order == "rating",
                    retain=ids[0] if len(ids) == 1 else None,
                )
            return
        self._set_busy(False)
        if key == "chrome-create":
            self.chrome_drop.finish_create(result, error)
            return
        if key == "import":
            self.chrome_drop.finish_import(result, error)
        if key == "startup" and result is None:
            if error:
                self._notice("无法自动打开上次的素材库，请手动打开。", error)
            else:
                self.footer.hide()
            return
        if key == "palettes":
            self.grid.setEnabled(True)
            if isinstance(result, tuple):
                completed, failures = result
                prefix = "已停止    " if self._stop.is_set() else ""
                message = f"{prefix}新提取色板 {completed} 张"
                if failures:
                    message += f"    失败 {len(failures)} 张，修复后可再次提取"
                self._notice(message, "\n".join(failures))
            else:
                self._notice(error)
            self.search.colors.refresh()
            # Resume a deferred first page or a failed AI search cleared during the batch.
            if self.model.query.color_ranges or self.search.query().color or (
                self.stack.currentWidget() is self.loading and self.ai.source is None
            ):
                self.reload()
            return
        if isinstance(key, tuple) and key[0] == "trash":
            if self.boards and not error:
                status = {"move": "trashed", "restore": "active", "purge": "missing"}[key[2]]
                self.boards.canvas.update_assets(key[3], status)
            self.grid.setEnabled(True)
            self._notice(error or f"{key[1]} {result} 张")
            self.refresh()
            return
        if key == "create-retry-target":
            if error:
                self._notice(error, self._details, self._retry_assets)
                self.refresh(reload=False)
            elif isinstance(result, Folder):
                self._assign(result.id, tuple(a.id for a in self._retry_assets), retry=True)
            return
        if isinstance(key, tuple) and key[0] == "assign":
            _, target, count, retry = key
            if error:
                if retry:
                    self._notice(f"未能归类，{error}", self._details, self._retry_assets)
                else:
                    self._notice(error)
                self.refresh(reload=False)
            else:
                self._notice(f"新增归类 {result}    已归类 {count - result}")
                if retry:
                    self._open_target(target)
                else:
                    self.refresh(reload=False)
            return
        if key == "import" and self.boards:
            report = result if isinstance(result, ImportReport) else None
            if report:
                restored = tuple(item.operation.asset.id for item in report.results
                                 if item.status == "restored" and item.operation)
                if restored:
                    self.boards.canvas.update_assets(restored, "active")
            if self.boards.importing:
                self.boards.finish_import(report, error)
                if report:
                    self._report(report.results, cancelled=report.cancelled)
                    if any(item.status in ("imported", "restored") for item in report.results):
                        self.refresh()
                else:
                    self._notice(error)
                return
        if error:
            if isinstance(key, tuple) and key[0] == "target":
                self._notice(f"刷新目标失败，{error}", self._details, self._retry_assets)
            else:
                self._notice(error)
            return
        if isinstance(key, tuple) and key[0] == "shell":
            self.asset_menu.deliver(key[1], result)
        elif key == "rename":
            self._notice("已重命名")
            self.refresh()
        elif key == "copy-asset" and isinstance(result, ImportResult):
            self._report([result])
            self.refresh()
        elif key == "import" and isinstance(result, ImportReport):
            self._report(result.results, cancelled=result.cancelled, targeted=result.folder_id is not None)
            if result.cancelled and all(item.status in ("skipped", "cancelled") for item in result.results):
                return
            if result.folder_id is not None:
                self._open_target(result.folder_id)
            else:
                self._reset_import_view()
                self.folders.show_all()
        elif isinstance(key, tuple):
            if key[0] == "target":
                folders, tags, smart = result
                self._reset_import_view()
                self.folders.populate(folders, reset=True)
                self.search.set_tags(tags)
                self.folders.smart.populate(smart)
                if not self.folders.select_target(key[1]):
                    self._notice(
                        f"目标文件夹已失效    {self.footer.message.text()}",
                        self._details, self._retry_assets,
                    )
                self.reload()
            elif key[0] == "edit":
                _, message, reload = key
                if isinstance(result, int):
                    message = f"{message} {result} 张"
                    if self.model.query.include_subfolders:
                        message += " · 子文件夹中的图片仍会显示"
                self._notice(message)
                self.refresh(reload=reload or self.folders.smart.active is not None)
            elif key[0] == "navigation" and isinstance(result, tuple):
                folders, tags, smart = result
                self.folders.populate(folders)
                self.search.set_tags(tags)
                previous = self.folders.smart.active
                self._sync_smart(smart, key[2])
                self.ai.refresh()
                self.search.colors.refresh()
                if (
                    key[1] or previous != self.folders.smart.active
                    or self.folders.folder_id != self.model.folder_id
                    or self._browse_query() != self.model.query
                ):
                    retain = key[3] if key[3] and self._selected_ids() == (key[3],) else None
                    self.reload()
                    self._reselect = retain
                else:
                    self._sync_details(refresh=True)
        elif key in ("library", "startup") and isinstance(result, tuple):
            library, recovered, purges, (folders, tags, smart), remembered = result
            self.setWindowTitle(f"{library.name}  ·  Iris")
            self.header.set_library(library.name)
            self.search.reset(notify=False)
            self.search.palette_button.setChecked(False)
            self.search.palette_button.show()
            self.search.set_tags(tags)
            self.search.show()
            self.search.ai.show()
            self.folders.service = FolderService(library)
            self.folders.populate(folders, reset=True)
            self.folders.smart.populate(smart)
            self.empty.set_library(True)
            self.loading.setText("正在读取素材…")
            self.stack.setCurrentWidget(self.loading)
            self.model.load(library, self.model.order)
            self.chrome_drop.start()
            self.details.collector.open_library(library)
            self._report(recovered, recovery=True, purges=purges)
            if not remembered:
                warning = "未能保存本机启动设置，下次可能需要手动打开素材库。"
                self._notice(f"{warning}    {self.footer.message.text()}".rstrip(), self._details, self._retry_assets)

    def _reset_import_view(self) -> None:
        with QSignalBlocker(self.ai):
            self.ai.clear_search()
        self.ai.refresh()
        self.search.reset(notify=False)
        self.search.colors.refresh()

    def _open_target(self, folder_id: UUID) -> None:
        self._set_busy(True)
        self.tasks.start(("target", folder_id), partial(_navigation, self.model.library))

    def _report(
        self, items: list[ImportResult] | tuple[ImportResult, ...], *, targeted: bool = False,
        recovery: bool = False, cancelled: bool = False, purges: PurgeRecovery = PurgeRecovery(),
    ) -> None:
        report = describe_import(
            items, targeted=targeted, recovery=recovery, cancelled=cancelled, purges=purges,
        )
        self._notice(report.message, report.details, report.retry)

    def _notice(self, message: str, details: str = "", retry: tuple[Asset, ...] = ()) -> None:
        self.footer.message.setText(message)
        self.footer.message.setToolTip(message)
        self.footer.detail.setVisible(bool(details))
        self._details = details
        self._retry_assets = retry
        if self.preview.row >= 0 and message:
            self.footer.show()

    def _show_details(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("任务详情")
        dialog.resize(560, 350)
        layout = QVBoxLayout(dialog)
        summary = QLabel(self.footer.message.text())
        summary.setWordWrap(True)
        summary.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(summary)
        details = QPlainTextEdit()
        details.setReadOnly(True)
        details.setPlainText(self._details)
        layout.addWidget(details)
        actions = QHBoxLayout()
        view, retry = 2, 3
        if self._retry_assets:
            preview = QPushButton("查看待归类素材")
            preview.clicked.connect(lambda: dialog.done(view))
            actions.addWidget(preview)
            assign = QPushButton("重试归类…")
            assign.setObjectName("primary")
            assign.clicked.connect(lambda: dialog.done(retry))
            actions.addWidget(assign)
        actions.addStretch()
        close = QPushButton("关闭")
        close.clicked.connect(dialog.accept)
        actions.addWidget(close)
        layout.addLayout(actions)
        action = dialog.exec()
        dialog.deleteLater()
        if action == view:
            self.preview.show_assets(self._retry_assets)
        elif action == retry:
            if not self.folders.folders:
                name, accepted = QInputDialog.getText(
                    self, "新建文件夹并重试归类", "没有可用的文件夹，请输入新文件夹名称",
                )
                if accepted:
                    self._set_busy(True)
                    self.tasks.start("create-retry-target", partial(self.folders.service.create, name))
                return
            picker = FolderPicker(self, self.folders.folders, None)
            picker.setWindowTitle(f"为 {len(self._retry_assets)} 张素材重新选择文件夹")
            if picker.exec() and (folder := picker.tree.selected_folder()):
                self._assign(folder.id, tuple(a.id for a in self._retry_assets), retry=True)
            picker.deleteLater()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.details.inline.field and not self._inline_pending:
            self.details.submit_field()
            if self.details.inline.field and not self._inline_pending:
                event.ignore()
                return
        if self._inline_pending:
            self._close_after_inline = True
            event.ignore()
            return
        if self.tool_resources:
            self.tool_resources.reject()
            if self.tool_resources:
                event.ignore()
                QTimer.singleShot(30, self.close)
                return
        if self.artist_dialog:
            self.artist_dialog.reject()
            if self.artist_dialog:
                event.ignore()
                if self.artist_dialog.busy or self.artist_dialog.closing:
                    QTimer.singleShot(30, self.close)
                return
        if self.resources and self.resources.busy:
            event.ignore()
            QTimer.singleShot(30, self.close)
            return
        if self.board_source is not None:
            self.board_source.reject()
            if self.board_source is not None:
                event.ignore()
                QTimer.singleShot(30, self.close)
                return
        if self.color_dialog is not None:
            self.color_dialog.reject()
        if self.upgrade_dialog is not None:
            self.upgrade_dialog.reject()
            if self.upgrade_dialog is not None:
                event.ignore()
                QTimer.singleShot(50, self.close)
                return
        if self.palette_manager is not None:
            self.palette_manager.close()
            if self.palette_manager is not None:
                event.ignore()
                QTimer.singleShot(30, self.close)
                return
        # Never clear a submitted collection or preference write from the shared queue.
        if self.details.collector.pending or self._preference_writes:
            event.ignore()
            QTimer.singleShot(30, self.close)
            return
        if self.backup_dialog is not None:
            self.backup_dialog.reject()
            if self.backup_dialog is not None:
                event.ignore()
                QTimer.singleShot(30, self.close)
                return
        if self.boards is not None:
            self.boards.reject()
            if self.boards is not None:
                event.ignore()
                if self.boards._closing or self.boards.importing:
                    QTimer.singleShot(30, self.close)
                return
        if self.smart_dialog is not None:
            if not self.smart_dialog.isEnabled():
                event.ignore()
                return
            self.smart_dialog.reject()
        if self.tag_dialog is not None:
            if not self.tag_dialog.isEnabled():
                event.ignore()
                return
            self.tag_dialog.reject()
        if self.duplicates is not None:
            self.duplicates.reject()
            if self.duplicates is not None:
                event.ignore()
                QTimer.singleShot(30, self.close)
                return
        if not self._closing:
            if self.metadata.data is not None:
                if not self.metadata.isEnabled() or not self.metadata.can_discard():
                    event.ignore()
                    return
            self._closing = True
            self.chrome_drop.revoke()
            if self.import_dialog:
                self.import_dialog.reject()
            self._busy = True
            self._stop.set()
            self.details.select(QModelIndex(), 0, "")
            self.search.colors.dismiss()
            self._hide_ai()
            self.ai.tasks.shutdown()
            self.grid.cancel_preparation()
            self.model.stop_pending_read()
            self.preview.reject()
            if self.resources:
                self.resources.leave()
            if self.source_gallery:
                self.source_gallery.clear()
            self.loading.setText("正在结束后台任务…")
            self.stack.setCurrentWidget(self.loading)
            self.centralWidget().setEnabled(False)
        pools = (
            self.tasks.pool, self.model.tasks.pool, self.preview.tasks.pool, self.preview.analysis.tasks.pool,
            self.search.colors.tasks.pool, self.details.tasks.pool, self.grid.exports.pool,
        )
        if self.resources:
            pools += (self.resources.source_tasks.pool,)
        if self.source_gallery:
            gallery = self.source_gallery
            pools += (gallery.model.tasks.pool, gallery.preview.tasks.pool, gallery.preview.analysis.tasks.pool)
        for pool in pools:
            pool.clear()
        # The separate serialized listener queue must finish revocation, never clear it.
        if (not self.ai.tasks.idle() or self.chrome_drop.tasks.pool.activeThreadCount()
                or any(pool.activeThreadCount() for pool in pools)):
            event.ignore()
            QTimer.singleShot(30, self.close)
        else:
            event.accept()


def run_gui() -> int:
    app = QApplication.instance() or QApplication([])
    window = MainWindow(session=DesktopSession.local())
    window.show()
    return app.exec()
