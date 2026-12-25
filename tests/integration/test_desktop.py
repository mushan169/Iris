"""Real Qt event-loop checks. No display server or personal library is needed."""

import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QMimeData, QPointF, QTimer, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox, QPlainTextEdit

from iris.domain.assets import AssetPage, AssetQuery
from iris.services import (
    AssetService, FolderService, ImageService, ImportResult, ImportService, LibraryService, Raster,
    MetadataPatch, MetadataSelection, MetadataService, TrashService,
)
from iris.domain.library import LibraryError
from iris.ui.folders import FolderPicker
from iris.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app() -> QApplication:
    application = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    application.setQuitOnLastWindowClosed(False)
    return application


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timeout = QTimer()
    timer.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    timer.start(10)
    timeout.start(10000)
    loop.exec()
    timer.stop()
    timeout.stop()
    assert ready()


@pytest.fixture
def window(app: QApplication) -> Iterator[MainWindow]:
    browser = MainWindow()
    browser.show()
    try:
        yield browser
    finally:
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


def test_desktop_create_drop_select_preview_and_sort(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "绘画.irislib"
    root.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **kw: str(root))
    window.empty.primary.click()
    wait_for(lambda: window.model.library is not None and window.stack.currentWidget() == window.empty)
    assert window.model.library.root == root
    files = [tmp_path / name for name in ("a.png", "b.png", "bad.jpg")]
    Image.new("RGB", (620, 300), "orange").save(files[0])
    Image.new("RGB", (300, 640), "blue").save(files[1])
    files[2].write_bytes(b"broken")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in [*files, files[0]]])
    center = window.empty.mapTo(window, window.empty.rect().center())
    args = (QPointF(center), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier)
    move = QDragEnterEvent(args[0], Qt.DropAction.MoveAction, *args[2:])
    QApplication.sendEvent(window, move)
    assert not move.isAccepted()
    for event in (QDragEnterEvent(*args), QDropEvent(*args)):
        QApplication.sendEvent(window, event)
        assert event.isAccepted()
    model = window.model
    wait_for(lambda: window.import_dialog is not None)
    window.import_dialog.confirm.click()
    wait_for(lambda: len(model._cache) == 2)
    assert model.total == 2 and window.footer.detail.isVisible()
    assert "已导入 2" in window.footer.message.text() and "重复 1" in window.footer.message.text()
    details = []

    def read_error_list() -> None:
        dialog = QApplication.activeModalWidget()
        details.append(dialog.findChild(QPlainTextEdit).toPlainText())
        dialog.close()

    QTimer.singleShot(0, read_error_list)
    window.footer.detail.click()
    assert "bad.jpg" in details[0]
    assert model.asset(0).image.name == "b.png"

    grid = window.grid
    left = Qt.MouseButton.LeftButton
    first = grid.visualRect(model.index(0)).center()
    second = grid.visualRect(model.index(1)).center()
    QTest.mouseClick(grid.viewport(), left, pos=first)
    QTest.mouseClick(grid.viewport(), left, Qt.KeyboardModifier.ControlModifier, second)
    assert "已选 2" in window.footer.count.text()
    QTest.keyClick(grid, Qt.Key.Key_Escape)
    assert not grid.selectedIndexes()
    QTest.mouseClick(grid.viewport(), left, pos=first)
    QTest.mouseDClick(grid.viewport(), left, pos=first)
    viewer = window.preview
    wait_for(lambda: viewer.isVisible() and viewer.actual.isEnabled())
    assert viewer.canvas.sceneRect().height() == 640
    viewer.actual.click()
    assert viewer.canvas.pixel_scale() == pytest.approx(1)
    viewer.canvas.zoom(2)
    assert viewer.scale_label.text() == "200%"
    viewer.fit.click()
    assert viewer.canvas.fitting
    viewer.next.click()
    wait_for(lambda: viewer.actual.isEnabled() and viewer.row == 1)
    assert viewer.canvas.sceneRect().width() == 620
    QTest.keyClick(viewer, Qt.Key.Key_Escape)
    assert not viewer.isVisible() and not viewer.canvas.scene().items()

    window.header.sort.menu().actions()[2].trigger()
    wait_for(lambda: model.rowCount() == 2 and model.asset(0).image.name == "a.png")
    width = grid.visualRect(model.index(0)).width()
    window.footer.zoom.setValue(340)
    window.footer.zoom.setValue(136)
    window.footer.zoom.setValue(340)
    wait_for(lambda: len(model._cache) == 2 and grid.visualRect(model.index(0)).width() > width)
    assert model.size == "medium"
    assert max(model._cache[0].width(), model._cache[0].height()) == 512
    assert list((root / "thumbnails" / "medium").rglob("*.png"))


def test_switch_rejects_late_images_and_failed_open_preserves_active_library(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = LibraryService().create(tmp_path / "first")
    second = LibraryService().create(tmp_path / "second")
    for lib, color in [(first, "blue"), (second, "red")]:
        path = tmp_path / f"{color}.png"
        Image.new("RGB", (32, 32), color).save(path)
        ImportService(lib).import_file(path)
    started, release = Event(), Event()
    thumbnail = ImageService.thumbnail
    workers = []

    def delayed(service: ImageService, *args: object) -> Raster:
        workers.append(get_ident())
        if service._library == first:
            started.set()
            assert release.wait(10)
        return thumbnail(service, *args)

    monkeypatch.setattr(ImageService, "thumbnail", delayed)
    window.open_library(first.root)
    try:
        wait_for(started.is_set)
        window.open_library(second.root)
        wait_for(lambda: window.model.library == second and 0 in window.model._cache)
    finally:
        release.set()
    wait_for(lambda: window.model.tasks.pool.activeThreadCount() == 0)
    window.open_library(tmp_path / "missing")
    wait_for(lambda: not window._busy)
    assert window.model.library == second and window.footer.message.text()
    assert window.model._cache[0].toImage().pixelColor(0, 0).name() == "#ff0000"
    assert get_ident() not in workers


def test_scroll_loads_next_page_and_reports_missing_original(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = LibraryService().create(tmp_path / "library")
    source = tmp_path / "source"
    source.mkdir()
    for i in range(24):
        Image.new("RGB", (40 + i, 50)).save(source / f"{i:02d}.png")
    report = ImportService(library).import_paths(source)
    assert len(report.results) == 24
    original = AssetService.list_assets

    def page(service: AssetService, **options: object) -> AssetPage:
        return original(service, limit=20, **options)

    monkeypatch.setattr(AssetService, "list_assets", page)
    window.resize(840, 520)
    window.open_library(library.root)
    model = window.model
    wait_for(lambda: model.rowCount() == 20 and bool(model._cache))
    assert model.total == 24 and model.canFetchMore()
    assert 19 not in model._cache
    window.grid.scrollToBottom()
    wait_for(lambda: model.rowCount() == 24)
    assert not model.canFetchMore()
    target = library.root / model.asset(23).image.relative_path
    target.rename(tmp_path / "missing.png")
    window.grid.setCurrentIndex(model.index(23))
    QTest.keyClick(window.grid, Qt.Key.Key_Space)
    wait_for(lambda: "无法读取" in window.preview.message.text())
    assert not window.preview.actual.isEnabled()
    assert not window.preview.canvas.scene().items()


def test_desktop_cancel_keeps_first_file_and_skips_the_rest(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = LibraryService().create(tmp_path / "work")
    window.open_library(library.root)
    wait_for(lambda: window.model.library and window.stack.currentWidget() == window.empty)
    for i in range(3):
        Image.new("RGB", (30 + i, 30)).save(tmp_path / f"{i}.png")
    started, resume = Event(), Event()
    original = ImportService.import_file

    def pause(
        service: ImportService, path: Path, *, cancel: Event, folder_id: UUID | None = None,
    ) -> ImportResult:
        result = original(service, path, cancel=cancel, folder_id=folder_id)
        started.set()
        assert resume.wait(10)
        return result

    monkeypatch.setattr(ImportService, "import_file", pause)
    window.import_paths([tmp_path])
    try:
        wait_for(started.is_set)
        assert window.footer.cancel.isVisible() and not window.header.isEnabled()
        window.footer.cancel.click()
    finally:
        resume.set()
    wait_for(lambda: not window._busy and window.model.total == 1)
    assert "已取消" in window.footer.message.text()
    assert window.model.asset(0).image.name == "0.png"
    assert not AssetService(library).pending_imports()


def test_hamburger_menu_routes_commands_and_mirrors_controls(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    header, menu = window.header, window.app_menu
    window.resize(840, 520)
    wait_for(window.isActiveWindow)
    assert header.layout().itemAt(0).widget() is header.menu_button
    assert header.menu_button.menu() is menu and header.menu_button.isVisible()
    QTest.mouseClick(header.menu_button, Qt.MouseButton.LeftButton)
    wait_for(menu.isVisible)
    assert not menu.file.isEnabled() and menu.preferences.isEnabled()
    assert header.open in menu.library.actions() and not header.backup.isEnabled()
    menu.close()
    library = LibraryService().create(tmp_path / "绘画和场景参考库")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args, **kw: str(library.root))
    header.open.trigger()
    wait_for(lambda: window.model.library == library and window.empty.isVisible())
    assert header.files.geometry().right() < header.width()
    assert not header.library.geometry().intersects(header.menu_button.geometry())
    QTest.mouseClick(header.menu_button, Qt.MouseButton.LeftButton)
    wait_for(menu.isVisible)
    assert menu.file.isEnabled() and header.backup.isEnabled()
    assert not menu.edit.actions()[0].isEnabled()
    menu.close()
    menu.inspector.trigger()
    assert menu.inspector.isChecked() and window.details.isVisible()
    window.footer.inspector.click()
    assert not menu.inspector.isChecked() and window.details.isHidden()
    menu.palette.trigger()
    assert window.search.colors.isVisible()
    window.folders.trash.click()
    wait_for(lambda: window.model.trashed)
    menu.sync()
    assert not menu.palette.isEnabled() and not menu.ai.isEnabled()
    assert not menu.inspector.isEnabled()
    QTest.keyClick(window, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
    wait_for(menu.preferences.isVisible)
    point = menu.preferences.actionGeometry(menu.include_subfolders).center()
    QTest.mouseClick(menu.preferences, Qt.MouseButton.LeftButton, pos=point)
    assert not window.preferences.include_subfolders and not menu.preferences.isVisible()


def test_parent_browsing_switch_filters_and_preserves_child_links(window: MainWindow, tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "绘画")
    service = FolderService(library)
    parent = service.create("风景").id
    child = service.create("海景", parent).id
    leaf = service.create("海岸", child).id
    other = service.create("人物").id
    ids = []
    for i, (name, target) in enumerate([("日出", parent), ("远帆", leaf), ("日落", child), ("人物", other)]):
        path = tmp_path / f"{name}.png"
        with Image.new("RGB", (30 + i, 20), "orange") as image:
            image.save(path)
        ids.append(ImportService(library).import_file(path, folder_id=target).operation.asset.id)
    service.add_assets(leaf, [ids[0]])
    window.open_library(library.root)
    model, tree = window.model, window.folders.tree
    wait_for(lambda: model.rowCount() == 4)
    tree.items[parent].setExpanded(False)
    tree.setCurrentItem(tree.items[parent])
    wait_for(lambda: model.rowCount() == 3)
    assert tree.items[parent].text(1) == "3" and tree.items[child].text(1) == "3"
    assert "含子文件夹" in window.footer.count.text()
    assert {model.asset(i).id for i in range(3)} == set(ids[:3])
    window.search.text.setText("日")
    wait_for(lambda: model.total == 2)
    toggle = window.app_menu.include_subfolders
    assert toggle.isChecked()
    toggle.trigger()
    wait_for(lambda: model.total == 1)
    assert model.asset(0).id == ids[0] and model.query.text == "日"
    assert tree.items[parent].text(1) == "1" and not tree.items[parent].isExpanded()
    toggle.trigger()
    wait_for(lambda: model.total == 2)
    assert tree.items[parent].text(1) == "3" and model.folder_id == parent
    window.move_assets(other, (ids[0], ids[2]))
    wait_for(lambda: not window._busy)
    assert "取消移动" in window.footer.message.text()
    assert set(service.memberships(ids[0])) == {parent, leaf}
    window.grid.selectAll()
    QTest.keyClick(window.grid, Qt.Key.Key_Delete)
    wait_for(lambda: not window._busy and model.rowCount() == 2)
    assert service.memberships(ids[0]) == (leaf,) and service.memberships(ids[2]) == (child,)
    assert AssetService(library).list_assets(trashed=True).total == 0
    assert tree.items[parent].text(1) == "3"
    toggle.trigger()
    wait_for(window.empty.isVisible)
    assert tree.items[parent].text(1) == "0"


def test_folder_navigation_multi_select_move_and_delete(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = LibraryService().create(tmp_path / "folders")
    sources = tmp_path / "input"
    sources.mkdir()
    for i in range(3):
        Image.new("RGB", (40 + i, 50)).save(sources / f"{i}.png")
    ImportService(library).import_paths(sources)
    workers = []
    original = FolderService.list_folders

    def record(service: FolderService) -> tuple:
        workers.append(get_ident())
        return original(service)

    monkeypatch.setattr(FolderService, "list_folders", record)
    panel, model = window.folders, window.model
    assert not panel.isVisible()
    window.open_library(library.root)
    wait_for(lambda: model.rowCount() == 3)
    assert panel.isVisible() and panel.hint.isVisible() and panel.all_assets.isChecked()
    names = iter(["人物", "动态", "姿势", "光影", "人物"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kw: (next(names), True))
    panel.create.click()
    wait_for(lambda: len(panel.folders) == 1)
    parent = panel.folders[0]
    panel.tree.setCurrentItem(panel.tree.items[parent.id])
    wait_for(lambda: window.stack.currentWidget() == window.empty)
    assert "文件夹" in window.empty.title.text() and panel.more.isEnabled()
    panel.menu.actions()[0].trigger()
    wait_for(lambda: len(panel.folders) == 2)
    child = panel.folders[1]
    assert child.parent_id == parent.id
    panel.tree.setCurrentItem(panel.tree.items[child.id])
    wait_for(lambda: window.stack.currentWidget() == window.empty)
    panel.menu.actions()[1].trigger()
    wait_for(lambda: panel.tree.items[child.id].text(0) == "姿势")
    window.empty.primary.click()
    wait_for(lambda: model.rowCount() == 3)
    panel.create.click()
    wait_for(lambda: len(panel.folders) == 3)
    light = next(f for f in panel.folders if f.name == "光影")
    panel.create.click()
    wait_for(lambda: not window._busy)
    assert "同名" in window.footer.message.text() and len(panel.folders) == 3

    window.grid.selectAll()
    assert panel.add.isEnabled()
    picked = []

    def choose() -> None:
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, FolderPicker):
            picked.append(set(dialog.tree.items))
            dialog.tree.setCurrentItem(dialog.tree.items[destination.id])
            dialog.confirm.click()

    for destination in [child, light]:
        QTimer.singleShot(0, choose)
        panel.add.click()
        wait_for(lambda: not window._busy)
        assert panel.tree.items[destination.id].text(1) == "3"
        assert len(window.grid.selectedIndexes()) == 3

    panel.tree.setCurrentItem(panel.tree.items[child.id])
    wait_for(lambda: model.folder_id == child.id and model.rowCount() == 3)
    window.header.sort.menu().actions()[2].trigger()
    wait_for(lambda: model.rowCount() == 3 and model.asset(0).image.name == "0.png")
    window.grid.setCurrentIndex(model.index(0))
    assert panel.remove.isEnabled()
    panel.remove.click()
    wait_for(lambda: model.rowCount() == 2)
    assert model.folder_id == child.id and panel.tree.items[light.id].text(1) == "3"
    destination = light
    panel.tree.setCurrentItem(panel.tree.items[parent.id])
    wait_for(lambda: model.folder_id == parent.id and model.rowCount() == 2)
    assert panel.tree.items[parent.id].text(1) == "2"
    assert panel.tree.selected_folder().asset_count == 0
    QTimer.singleShot(0, choose)
    panel.menu.actions()[2].trigger()
    wait_for(lambda: not window._busy)
    assert picked[-1] == {light.id}
    assert panel.tree.items[parent.id].parent() == panel.tree.items[light.id]
    panel.tree.setCurrentItem(panel.tree.items[child.id])
    wait_for(lambda: model.rowCount() == 2)

    def respond() -> None:
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QMessageBox):
            if confirm:
                next(b for b in dialog.buttons() if b.text() == "删除文件夹").click()
            else:
                dialog.defaultButton().click()

    for confirm in (False, True):
        QTimer.singleShot(0, respond)
        panel.menu.actions()[-1].trigger()
        wait_for(lambda: not window._busy)
        assert (child.id not in panel.tree.items) == confirm
    assert panel.folder_id == parent.id
    panel.all_assets.click()
    wait_for(lambda: model.folder_id is None and model.total == 3)
    assert workers and get_ident() not in workers
    second = LibraryService().create(tmp_path / "second")
    window.open_library(second.root)
    wait_for(lambda: model.library == second and window.stack.currentWidget() == window.empty)
    assert not panel.tree.items and panel.all_assets.isChecked()


def test_folder_filter_survives_paging_sort_refresh_and_library_switch(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = LibraryService().create(tmp_path / "first")
    sources = tmp_path / "files"
    sources.mkdir()
    for i in range(8):
        Image.new("RGB", (30, 28 + i)).save(sources / f"{i}.png")
    ImportService(library).import_paths(sources)
    folders = FolderService(library)
    target = folders.create("光影")
    assets = AssetService(library).list_assets(order="name").items
    members = assets[::2]
    folders.add_assets(target.id, [a.id for a in members])
    original = AssetService.list_assets

    def tiny_pages(service: AssetService, **options: object) -> AssetPage:
        return original(service, limit=2, **options)

    monkeypatch.setattr(AssetService, "list_assets", tiny_pages)
    window.open_library(library.root)
    model = window.model
    wait_for(lambda: model.total == 8)
    # Two pages of similarly sized images should fit in a single wide row.
    window.footer.inspector.setChecked(False)
    tree = window.folders.tree
    tree.setCurrentItem(tree.items[target.id])
    window.header.sort.menu().actions()[2].trigger()
    wait_for(lambda: model.total == 4)
    if model.canFetchMore():
        model.fetchMore()
    wait_for(lambda: model.rowCount() == 4)
    assert tuple(model.asset(i) for i in range(4)) == members
    assert window.grid.visualRect(model.index(3)).top() == window.grid.visualRect(model.index(0)).top()
    folders.remove_assets(target.id, [members[0].id])
    window.header.reload.click()
    wait_for(lambda: model.total == 3 and tree.items[target.id].text(1) == "3")
    assert model.folder_id == target.id and model.asset(0) == members[1]
    window.open_library(tmp_path / "missing")
    wait_for(lambda: not window._busy)
    assert model.folder_id == target.id and window.folders.folder_id == target.id
    second = LibraryService().create(tmp_path / "other")
    window.open_library(second.root)
    wait_for(lambda: model.library == second and window.stack.currentWidget() == window.empty)
    assert not tree.items and model.folder_id is None and window.folders.all_assets.isChecked()


@pytest.fixture
def metadata_window(window: MainWindow, tmp_path: Path) -> MainWindow:
    library = LibraryService().create(tmp_path / "metadata")
    for i in range(2):
        source = tmp_path / f"光影{i}.png"
        Image.new("RGB", (64, 48 + i), "orange").save(source)
        ImportService(library).import_file(source)
    window.open_library(library.root)
    wait_for(lambda: window.model.total == 2)
    window.grid.setCurrentIndex(window.model.index(0))
    return window


def test_trash_navigation_preview_restore_and_confirm(
    metadata_window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = metadata_window
    model, panel = window.model, window.folders
    original = model.asset(0)
    workers = []
    purge = TrashService.delete_permanently

    def record(service: TrashService, ids: tuple, **options: object) -> int:
        workers.append(get_ident())
        return purge(service, ids, **options)

    monkeypatch.setattr(TrashService, "delete_permanently", record)
    window.resize(840, 520)
    window.grid.setFocus()
    QTest.keyClick(window.grid, Qt.Key.Key_Delete)
    wait_for(lambda: model.total == 1 and not window._busy)
    assert not panel.purge.isVisible() and model.asset(0).id != original.id
    window.import_paths([tmp_path / original.image.name])
    wait_for(lambda: window.import_dialog is not None)
    assert "回收站" in window.import_dialog.reuse.text()
    window.import_dialog.skip.click()
    wait_for(lambda: not window._busy and model.total == 1)
    assert "已跳过 1" in window.footer.message.text()
    panel.trash.click()
    wait_for(lambda: model.trashed and len(model._cache) == 1)
    assert panel.trash.isChecked() and not panel.edit_info.isVisible()
    assert not panel.purge.isEnabled()
    window.grid.setCurrentIndex(model.index(0))
    QTest.keyClick(window.grid, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(window.grid, Qt.Key.Key_Delete)
    assert not window._busy and not window.metadata.isVisible()
    window.preview.show_row(0)
    wait_for(lambda: window.preview.actual.isEnabled())
    window.preview.reject()
    panel.restore.click()
    wait_for(lambda: window.stack.currentWidget() == window.empty)
    assert "回收站" in window.empty.title.text()
    window.empty.primary.click()
    wait_for(lambda: model.total == 2)
    assert model.asset(0) == original
    window.grid.selectAll()
    panel.move_to_trash.click()
    wait_for(lambda: window.stack.currentWidget() == window.empty)
    panel.trash.click()
    wait_for(lambda: model.total == 2)
    window.search.text.setText("光影1")
    wait_for(lambda: model.total == 1)
    window.refresh()
    wait_for(lambda: not window._busy and model.total == 1)
    assert model.trashed and model.asset(0).id == original.id
    window.grid.setCurrentIndex(model.index(0))
    prompts = []

    def respond(confirm: bool) -> None:
        dialog = QApplication.activeModalWidget()
        prompts.append((dialog.defaultButton().text(), dialog.text(), dialog.informativeText()))
        if confirm:
            next(b for b in dialog.buttons() if b.text() == "永久删除").click()
        else:
            QTest.keyClick(dialog, Qt.Key.Key_Return)

    QTimer.singleShot(0, lambda: respond(False))
    panel.purge.click()
    default, title, details = prompts[0]
    assert default == "取消" and "1 张" in title and original.image.name in details
    assert not workers and not window._busy
    QTimer.singleShot(0, lambda: respond(True))
    panel.purge.click()
    wait_for(lambda: window.stack.currentWidget() == window.empty)
    assert len(workers) == 1 and workers[0] != get_ident()
    assert "已永久删除 1 张" in window.footer.message.text()
    window.empty.primary.click()
    wait_for(lambda: model.total == 1)
    assert model.trashed and model.asset(0).id != original.id
    window.open_library(tmp_path / "新库", create=True)
    wait_for(lambda: not window._busy and not model.trashed)
    assert panel.all_assets.isChecked() and not panel.purge.isVisible()


def test_edit_all_fields_with_keyboard_and_reopen(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = metadata_window
    library = window.model.library
    asset_id = window.model.asset(0).id
    panel = window.metadata
    workers = []
    read = MetadataService.read
    update = MetadataService.update

    def record_read(service: MetadataService, ids: tuple) -> MetadataSelection:
        workers.append(get_ident())
        return read(service, ids)

    def record_write(service: MetadataService, ids: tuple, patch: MetadataPatch) -> int:
        workers.append(get_ident())
        return update(service, ids, patch)

    monkeypatch.setattr(MetadataService, "read", record_read)
    monkeypatch.setattr(MetadataService, "update", record_write)
    ctrl = Qt.KeyboardModifier.ControlModifier
    QTest.keyClick(window.grid, Qt.Key.Key_E, ctrl)
    wait_for(panel.isVisible)
    assert panel.data.asset_ids == (asset_id,) and panel.rating.value == 0
    assert not window.grid.isEnabled() and not window.header.isEnabled()
    panel.rating.stars[4].click()
    panel.tags.entry.setText("光影，Sky,sky")
    QTest.keyClick(panel.tags.entry, Qt.Key.Key_Return)
    assert panel.tags.tags.count() == 2
    panel.author.input.setText("作者甲")
    panel.source.input.setText("https://example.invalid/a?x=1&y=2")
    panel.note.input.setPlainText("中文备注\n<原样显示>")
    panel.tags.entry.setText("色彩")
    QTest.keyClick(panel.tags.entry, Qt.Key.Key_S, ctrl)
    wait_for(lambda: not window._busy)
    assert len(workers) == 2 and get_ident() not in workers
    assert window.grid.isEnabled() and len(window.grid.selectedIndexes()) == 1
    window.open_library(library.root)
    wait_for(lambda: not window._busy and window.model.rowCount() == 2)
    window.grid.setCurrentIndex(window.model.index(0))
    window.folders.edit_info.click()
    wait_for(panel.isVisible)
    assert panel.rating.value == 5 and set(panel.data.tags) == {"光影", "Sky", "色彩"}
    assert panel.author.input.text() == "作者甲"
    assert panel.source.input.text() == "https://example.invalid/a?x=1&y=2"
    assert panel.note.input.toPlainText() == "中文备注\n<原样显示>"
    assert panel.changes() == MetadataPatch()
    QTest.keyClick(panel.tags.entry, Qt.Key.Key_Escape)
    wait_for(lambda: not panel.isVisible())


def test_batch_metadata_handles_mixed_fields_and_partial_tags(metadata_window: MainWindow) -> None:
    window = metadata_window
    window.resize(840, 520)
    panel = window.metadata
    service = MetadataService(window.model.library)
    ids = [window.model.asset(i).id for i in range(2)]
    service.update(ids[:1], MetadataPatch(
        rating=4, author="甲", note="保留", source_url="来源甲", add_tags=("共用", "单独", "暖色")
    ))
    service.update(ids[1:], MetadataPatch(author="乙", source_url="来源乙", add_tags=("共用",)))
    window.grid.selectAll()
    window.folders.edit_info.click()
    wait_for(panel.isVisible)
    assert panel.data.rating is None and panel.changes() == MetadataPatch()
    assert "不同" in panel.author.input.placeholderText()
    assert panel.scroll.verticalScrollBar().maximum() > 0
    panel.rating.clear.click()
    panel.source.clear.click()
    panel.author.clear.click()
    panel.author.clear.click()
    assert panel.changes() == MetadataPatch(rating=0, source_url="")
    tags = panel.tags.tags
    for key in ("共用", "暖色"):
        pos = tags.visualItemRect(tags.by_key[key]).center()
        QTest.mouseClick(tags.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        QApplication.processEvents()
    assert panel.changes().remove_tags == ("共用",)
    assert panel.changes().add_tags == ("暖色",)
    panel.save.click()
    wait_for(lambda: not window._busy)
    a, b = (service.read([key]) for key in ids)
    assert a.rating == b.rating == 0 and a.source_url == b.source_url == ""
    assert (a.author, b.author, a.note, b.note) == ("甲", "乙", "保留", "")
    assert set(a.tags) == {"单独", "暖色"} and b.tags == ("暖色",)


def test_metadata_failed_save_keeps_draft_and_can_retry(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = metadata_window
    panel = window.metadata
    window.edit_metadata()
    wait_for(panel.isVisible)
    ids = panel.data.asset_ids
    service = MetadataService(window.model.library)
    panel.note.input.setPlainText("草稿")

    def fail(*args: object) -> None:
        raise LibraryError("模拟写入失败")

    with monkeypatch.context() as patch:
        patch.setattr(MetadataService, "update", fail)
        panel.save.click()
        wait_for(panel.error.isVisible)
    assert "模拟写入失败" in panel.error.text()
    assert panel.note.input.toPlainText() == "草稿" and service.read(ids).note == ""
    assert panel.save.isEnabled() and window._busy
    panel.save.click()
    wait_for(lambda: not window._busy)
    assert service.read(ids).note == "草稿"


def test_metadata_cancel_protects_unsaved_changes(metadata_window: MainWindow) -> None:
    window = metadata_window
    window.edit_metadata()
    panel = window.metadata
    wait_for(panel.isVisible)
    panel.author.input.setText("草稿")
    ids = panel.data.asset_ids

    def respond() -> None:
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QMessageBox):
            if discard:
                next(b for b in dialog.buttons() if b.text() == "放弃修改").click()
            else:
                dialog.defaultButton().click()

    discard = False
    QTimer.singleShot(0, respond)
    window.close()
    assert panel.isVisible() and panel.author.input.text() == "草稿"
    discard = True
    QTimer.singleShot(0, respond)
    panel.cancel.click()
    assert not window._busy and not panel.isVisible()
    assert MetadataService(window.model.library).read(ids).author == ""


def test_search_filter_folder_empty_reset_and_library_switch(
    metadata_window: MainWindow, tmp_path: Path
) -> None:
    window = metadata_window
    model, search = window.model, window.search
    library = model.library
    keys = [model.asset(i).id for i in range(2)]
    folders = FolderService(library)
    folder = folders.create("夜景")
    folders.add_assets(folder.id, keys[:1])
    MetadataService(library).update(
        keys[:1], MetadataPatch(author="插画师甲", rating=4, add_tags=("暖光",))
    )
    window.refresh()
    wait_for(lambda: not window._busy and model.total == 2)
    window.resize(840, 520)
    QTest.keyClick(window.grid, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert search.text.hasFocus()
    search.text.setText("光影")
    wait_for(lambda: model.total == 2 and model.query.text == "光影")
    assert search.text.hasFocus()
    search.field.setCurrentIndex(search.field.findData("author"))
    wait_for(lambda: window.stack.currentWidget() == window.empty)
    assert "没有匹配" in window.empty.title.text()
    search.text.setText("插画")
    QTest.keyClick(search.text, Qt.Key.Key_Return)
    search.tag.setCurrentIndex(search.tag.findData("暖光"))
    search.rating.setCurrentIndex(search.rating.findData(4))
    search.orientation.setCurrentIndex(search.orientation.findData("landscape"))
    search.format.setCurrentIndex(search.format.findData("PNG"))
    window.folders.tree.setCurrentItem(window.folders.tree.items[folder.id])
    window.header.sort.menu().actions()[-1].trigger()
    wait_for(lambda: model.total == 1 and model.order == "rating")
    assert model.query == AssetQuery(
        text="插画", field="author", tag="暖光", rating=4, orientation="landscape", format="PNG"
    )
    assert model.asset(0).id == keys[0] and model.folder_id == folder.id
    assert "找到 1 张" in window.footer.count.text()
    window.refresh()
    wait_for(lambda: not window._busy and model.total == 1)
    assert model.query == search.query() and model.query.tag == "暖光"
    search.rating.setCurrentIndex(search.rating.findData(0))
    wait_for(lambda: window.stack.currentWidget() == window.empty)
    assert model.query.rating == 0
    window.empty.primary.click()
    wait_for(lambda: model.total == 1 and model.query == AssetQuery())
    assert model.folder_id == folder.id
    window.folders.all_assets.click()
    wait_for(lambda: model.total == 2)
    search.text.setText("甲")
    wait_for(lambda: model.total == 1)
    window.open_library(tmp_path / "missing")
    wait_for(lambda: not window._busy)
    assert model.total == 1 and search.query().text == "甲"
    window.open_library(tmp_path / "empty", create=True)
    wait_for(lambda: model.library != library and window.stack.currentWidget() == window.empty)
    assert search.tag.count() == 1 and search.query() == model.query == AssetQuery()


def test_edit_while_filtered_updates_membership_and_tag_choices(metadata_window: MainWindow) -> None:
    window = metadata_window
    search = window.search
    search.rating.setCurrentIndex(search.rating.findData(0))
    wait_for(lambda: window.model.total == 2 and window.model.query.rating == 0)
    window.grid.setCurrentIndex(window.model.index(0))
    first = window.model.asset(0).id
    window.edit_metadata()
    wait_for(window.metadata.isVisible)
    window.metadata.rating.stars[2].click()
    window.metadata.tags.entry.setText("新标签")
    window.metadata.save.click()
    wait_for(lambda: not window._busy and window.model.total == 1)
    assert window.model.asset(0).id != first
    assert search.tag.findData("新标签") > 0
    search.clear.click()
    wait_for(lambda: window.model.total == 2)
    search.tag.setCurrentIndex(search.tag.findData("新标签"))
    wait_for(lambda: window.model.total == 1)
    assert window.model.asset(0).id == first
    search.focus_search()
    QTest.keyClick(search.text, Qt.Key.Key_Escape)
    wait_for(lambda: window.model.total == 2)
    assert window.model.query == AssetQuery()


def test_late_query_cannot_replace_current_results(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = metadata_window
    started, release = Event(), Event()
    workers = []
    original = AssetService.list_assets

    def delayed(service: AssetService, *, query: AssetQuery, **options: object) -> AssetPage:
        workers.append(get_ident())
        if query.text == "光影0":
            started.set()
            assert release.wait(10)
        return original(service, query=query, **options)

    monkeypatch.setattr(AssetService, "list_assets", delayed)
    try:
        window.search.text.setText("光影0")
        wait_for(started.is_set)
        window.search.text.setText("光影1")
        wait_for(lambda: window.model.total == 1)
    finally:
        release.set()
    wait_for(lambda: window.model.tasks.pool.activeThreadCount() == 0)
    QApplication.processEvents()
    assert window.model.rowCount() == 1 and window.model.asset(0).image.name == "光影1.png"
    assert get_ident() not in workers


def test_window_closes_during_background_work() -> None:
    script = """
from time import sleep
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from iris.ui.main_window import MainWindow

app = QApplication(["Iris", "-platform", "offscreen"])
window = MainWindow()
window.show()
window.tasks.start("probe", lambda: sleep(0.25))
QTimer.singleShot(10, window.close)
QTimer.singleShot(4000, lambda: app.exit(2))
raise SystemExit(app.exec())
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2] / "src",
        timeout=15, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
