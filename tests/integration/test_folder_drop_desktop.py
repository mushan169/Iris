"""Qt folder drops, actual worker imports and persistent memberships on disposable libraries."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QContextMenuEvent, QDrag, QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QPlainTextEdit, QPushButton, QWidget

from iris.domain.assets import ImportOperation
from iris.domain.library import Library
from iris.services import (
    AssetQuery, AssetService, FolderService, ImportResult, ImportService, LibraryService,
    MetadataPatch, MetadataService, SmartFolderService, TrashService,
)
from iris.services import imports
from iris.ui.folders import FolderPicker
from iris.ui.main_window import MainWindow


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    timer, timeout = QTimer(), QTimer()
    timer.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    timer.start(10)
    timeout.start(10000)
    loop.exec()
    timer.stop()
    timeout.stop()
    assert ready()


@pytest.fixture
def window() -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    browser = MainWindow()
    browser.show()
    try:
        yield browser
    finally:
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "绘画参考.irislib")


def picture(path: Path, color: str) -> Path:
    with Image.new("RGB", (36, 32), color) as image:
        image.save(path)
    return path


def open_library(window: MainWindow, library: Library) -> None:
    window.open_library(library.root)
    wait_for(lambda: not window._busy and window.model.library == library
             and window.stack.currentWidget() is not window.loading)


def row_point(window: MainWindow, folder_id: UUID) -> QPoint:
    tree = window.folders.tree
    rect = tree.visualItemRect(tree.items[folder_id])
    assert rect.isValid() and tree.viewport().rect().contains(rect.center())
    return tree.viewport().mapTo(window, rect.center())


def drop_files(window: MainWindow, point: QPoint, *paths: Path, accepted: bool = True) -> None:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    args = (QPointF(point), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(window, QDragEnterEvent(*args))
    drop = QDropEvent(*args)
    QApplication.sendEvent(window, drop)
    assert drop.isAccepted() == accepted
    if accepted:
        assert drop.dropAction() == Qt.DropAction.CopyAction


def test_drop_directory_and_duplicate_then_repeat_on_filtered_grid(
    window: MainWindow, library: Library, tmp_path: Path,
) -> None:
    folders = FolderService(library)
    composition = folders.create("构图")
    scenes = folders.create("场景")
    light = folders.create("光影", scenes.id)
    existing = picture(tmp_path / "原图.png", "teal")
    old = ImportService(library).import_file(existing).operation.asset
    folders.add_assets(composition.id, [old.id])
    metadata = MetadataService(library)
    metadata.update([old.id], MetadataPatch(add_tags=("剪影",), source_url="画册", rating=4))
    before = metadata.read([old.id])
    directory = tmp_path / "拖入"
    (directory / "子目录").mkdir(parents=True)
    fresh = picture(directory / "子目录" / "海岸.png", "orange")
    open_library(window, library)
    tree = window.folders.tree
    tree.setCurrentItem(tree.items[composition.id])
    wait_for(lambda: window.model.folder_id == composition.id and window.model.rowCount() == 1)
    window.search.rating.setCurrentIndex(window.search.rating.findData(4))
    wait_for(lambda: window.model.query.rating == 4 and window.model.rowCount() == 1)
    # Supply a ranking without downloading or loading any model.
    window.ai.source = "海岸"
    window.ai.results.emit(((old, 0.9),))
    assert window.model.ranked
    drop_files(window, row_point(window, light.id), existing, directory)
    wait_for(lambda: window.import_dialog is not None)
    assert window.import_dialog.conflict.location == "构图"
    assert window.import_dialog.conflict.target == "场景 / 光影"
    window.import_dialog.keep_links.setChecked(True)
    window.import_dialog.confirm.click()
    wait_for(lambda: not window._busy and window.model.folder_id == light.id and window.model.rowCount() == 2)
    assert window.folders.folder_id == light.id
    assert not window.search.query().active and not window.model.ranked and window.ai.source is None
    assert tree.items[scenes.id].text(1) == "2" and tree.items[composition.id].text(1) == "1"
    assert AssetService(library).list_assets(folder_id=scenes.id).total == 0
    assert tree.items[light.id].text(1) == "2"
    assert "新导入 1" in window.footer.message.text() and "复用 1" in window.footer.message.text()
    window.search.text.setText("原图")
    wait_for(lambda: window.model.rowCount() == 1 and window.model.query.text == "原图")
    grid = window.grid.viewport()
    drop_files(window, grid.mapTo(window, grid.rect().center()), existing, fresh)
    wait_for(lambda: window.import_dialog is not None)
    window.import_dialog.repeat.setChecked(True)
    window.import_dialog.confirm.click()
    wait_for(lambda: not window._busy and window.model.rowCount() == 2)
    assert window.model.folder_id == light.id and not window.search.query().active
    assert "已归类 2" in window.footer.message.text()
    assert metadata.read([old.id]) == before
    reopened = AssetService(LibraryService().open(library.root))
    assert reopened.list_assets().total == 2
    assert reopened.list_assets(folder_id=composition.id).items == (old,)
    assert {item.image.name for item in reopened.list_assets(folder_id=light.id).items} == {
        existing.name, fresh.name,
    }


def test_drop_on_empty_folder_reports_damage_and_trashed_duplicate(
    window: MainWindow, library: Library, tmp_path: Path,
) -> None:
    folder = FolderService(library).create("光影")
    previous = FolderService(library).create("旧分类")
    trashed = picture(tmp_path / "旧稿.png", "orange")
    asset = ImportService(library).import_file(trashed, folder_id=previous.id).operation.asset
    TrashService(library).move_to_trash([asset.id])
    broken = tmp_path / "损坏.jpg"
    broken.write_bytes(b"broken")
    fresh = picture(tmp_path / "新稿.png", "red")
    open_library(window, library)
    tree = window.folders.tree
    tree.setCurrentItem(tree.items[folder.id])
    wait_for(lambda: window.model.folder_id == folder.id and window.empty.isVisible())
    drop_files(window, window.empty.mapTo(window, window.empty.rect().center()), broken, trashed, fresh)
    wait_for(lambda: window.import_dialog is not None)
    assert "回收站" in window.import_dialog.reuse.text()
    assert window.import_dialog.keep_links.isVisible()
    window.import_dialog.confirm.click()
    wait_for(lambda: not window._busy and window.model.rowCount() == 2)
    assert window.model.folder_id == folder.id and window.model.asset(0).image.name == fresh.name
    assert window.footer.detail.isVisible() and "失败 1" in window.footer.message.text()
    assert broken.name in window._details and "从回收站恢复 1" in window.footer.message.text()
    assert tree.items[folder.id].text(1) == "2" and AssetService(library).list_assets(trashed=True).total == 0
    assert AssetService(library).get_asset(asset.id) == asset
    assert FolderService(library).memberships(asset.id) == (folder.id,)


@pytest.mark.parametrize("trash", [False, True])
def test_drop_on_smart_or_trash_view_does_not_fall_back_to_import(
    window: MainWindow, library: Library, tmp_path: Path, trash: bool,
) -> None:
    target = FolderService(library).create("光影")
    rule = SmartFolderService(library).create("高分", AssetQuery(rating=5), folder_id=target.id)
    source = picture(tmp_path / "剪影.png", "teal")
    open_library(window, library)
    if trash:
        window.folders.trash.click()
        wait_for(lambda: window.model.trashed and window.empty.isVisible())
    else:
        window.folders.smart.opened.emit(rule)
        wait_for(lambda: window.folders.smart.active == rule and window.empty.isVisible())
    drop_files(window, window.empty.mapTo(window, window.empty.rect().center()), source, accepted=False)
    assert not window._busy and AssetService(library).list_assets().total == 0
    all_assets = window.folders.all_assets
    drop_files(window, all_assets.mapTo(window, all_assets.rect().center()), source)
    wait_for(lambda: not window._busy and window.model.rowCount() == 1)
    assert window.folders.all_assets.isChecked() and window.model.folder_id is None
    assert not window.model.trashed and not window.search.query().active
    assert window.folders.tree.items[target.id].text(1) == "0"


def test_cancelling_targeted_batch_preserves_already_filed_original(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = FolderService(library).create("光影")
    first = picture(tmp_path / "1.png", "red")
    second = picture(tmp_path / "2.png", "blue")
    open_library(window, library)
    entered, resume = Event(), Event()
    original = ImportService.import_file
    workers = []

    def pause(service: ImportService, path: Path, *, cancel: Event, folder_id: UUID) -> ImportResult:
        workers.append((get_ident(), folder_id))
        result = original(service, path, folder_id=folder_id, cancel=cancel)
        entered.set()
        assert resume.wait(10)
        return result

    monkeypatch.setattr(ImportService, "import_file", pause)
    drop_files(window, row_point(window, target.id), first, second)
    try:
        wait_for(entered.is_set)
        assert window.footer.cancel.isVisible()
        window.footer.cancel.click()
    finally:
        resume.set()
    wait_for(lambda: not window._busy and window.model.rowCount() == 1)
    assert len(workers) == 1 and workers[0][0] != get_ident() and workers[0][1] == target.id
    assert "已取消" in window.footer.message.text()
    assert window.model.folder_id == target.id and window.model.asset(0).image.name == first.name
    assert window.folders.tree.items[target.id].text(1) == "1"
    assert AssetService(library).list_assets().total == 1


def test_grid_ctrl_drag_adds_then_plain_drag_moves_multi_selection(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folders = FolderService(library)
    origin, light, color = [folders.create(name) for name in ("构图", "光影", "配色")]
    sources = [picture(tmp_path / f"{i}.png", f"#{i:06x}") for i in range(15)]
    imported = ImportService(library).import_paths(sources)
    folders.add_assets(origin.id, [result.operation.asset.id for result in imported.results])
    open_library(window, library)
    tree, grid = window.folders.tree, window.grid
    tree.setCurrentItem(tree.items[origin.id])
    wait_for(lambda: window.model.folder_id == origin.id and window.model.rowCount() == len(sources))
    grid.scrollToBottom()
    wait_for(lambda: grid.verticalScrollBar().value() > 0)
    for row, modifier in [(13, Qt.KeyboardModifier.NoModifier), (14, Qt.KeyboardModifier.ControlModifier)]:
        point = grid.visualRect(window.model.index(row)).center()
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, modifier, point)
    selected, offset = set(window._selected_ids()), grid.verticalScrollBar().value()
    assert len(selected) == 2

    class Enter(QDragEnterEvent):
        def source(self) -> QWidget:
            return grid

    class Drop(QDropEvent):
        def source(self) -> QWidget:
            return grid

    # Exercise the grid's drag generation and the receiver, substituting only the OS drag loop.
    def deliver(drag: QDrag, *actions: object) -> Qt.DropAction:
        args = (QPointF(row_point(window, target.id)), Qt.DropAction.CopyAction, drag.mimeData(),
                Qt.MouseButton.LeftButton, modifier)
        window.dragEnterEvent(Enter(*args))
        event = Drop(*args)
        window.dropEvent(event)
        assert event.isAccepted()
        return event.dropAction()

    monkeypatch.setattr(QDrag, "exec", deliver)
    modifier = Qt.KeyboardModifier.ControlModifier
    for target in (light, light, color):
        grid.startDrag(Qt.DropAction.CopyAction)
        wait_for(lambda: grid._preparing is None and not window._busy and tree.items[target.id].text(1) == "2")
        assert window.model.folder_id == origin.id and set(window._selected_ids()) == selected
        assert grid.verticalScrollBar().value() == offset
        assert {asset.id for asset in AssetService(library).list_assets(folder_id=target.id).items} == selected
    assert tree.items[origin.id].text(1) == str(len(sources))
    modifier = Qt.KeyboardModifier.NoModifier
    grid.startDrag(Qt.DropAction.CopyAction)
    wait_for(lambda: not window._busy and window.model.rowCount() == len(sources) - 2)
    assert tree.items[origin.id].text(1) == str(len(sources) - 2)
    assert tree.items[color.id].text(1) == tree.items[light.id].text(1) == "2"
    assert AssetService(library).list_assets().total == len(sources)


def test_stale_tree_item_rejects_import_into_a_same_named_replacement(
    window: MainWindow, library: Library, tmp_path: Path,
) -> None:
    folders = FolderService(library)
    original = folders.create("光影")
    open_library(window, library)
    folders.delete(original.id)
    replacement = folders.create(original.name)
    drop_files(window, row_point(window, original.id), picture(tmp_path / "画稿.png", "khaki"))
    wait_for(lambda: not window._busy)
    assert "失败 1" in window.footer.message.text() and "文件夹" in window._details
    assert AssetService(library).list_assets().total == 0
    assert AssetService(library).list_assets(folder_id=replacement.id).total == 0


@pytest.mark.parametrize("reopen", [False, True])
def test_removed_destination_requires_explicit_reassignment_without_source_file(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reopen: bool,
) -> None:
    folders = FolderService(library)
    original = folders.create("光影")
    source = picture(tmp_path / "画稿.png", "orange")
    publish = imports.publish_original

    def remove_target(current: Library, operation: ImportOperation) -> None:
        publish(current, operation)
        folders.delete(original.id)
        folders.create(original.name)

    monkeypatch.setattr(imports, "publish_original", remove_target)
    open_library(window, library)
    drop_files(window, row_point(window, original.id), source)
    wait_for(lambda: not window._busy and window.footer.detail.isVisible())
    source.rename(tmp_path / "移动后的画稿.png")
    if reopen:
        open_library(window, library)
    replacement, = folders.list_folders()
    assert replacement.id != original.id and replacement.asset_count == 0
    assert "已入库，未加入目标文件夹" in window._details
    asset, = AssetService(library).list_assets().items
    opened = []

    def choose() -> None:
        picker = QApplication.activeModalWidget()
        if isinstance(picker, FolderPicker) and replacement.id in picker.tree.items:
            picker.tree.setCurrentItem(picker.tree.items[replacement.id])
            opened.append(replacement.id)
            picker.confirm.click()
        elif picker:
            picker.close()

    def details_action(text: str) -> None:
        dialog = QApplication.activeModalWidget()
        button = next((b for b in dialog.findChildren(QPushButton) if b.text() == text), None)
        details = dialog.findChild(QPlainTextEdit)
        if not button or not details or source.name not in details.toPlainText():
            dialog.close()
            return
        if text == "重试归类…":
            QTimer.singleShot(0, choose)
        button.click()

    # The outstanding asset may be absent from the current grid.
    window.search.text.setText("无匹配结果")
    wait_for(lambda: window.empty.isVisible() and window.model.query.active)
    QTimer.singleShot(0, lambda: details_action("查看待归类素材"))
    window.footer.detail.click()
    viewer = window.preview
    wait_for(lambda: viewer.isVisible() and viewer.actual.isEnabled())
    assert viewer.title.text() == source.name and not viewer.next.isEnabled()
    QTest.keyClick(viewer, Qt.Key.Key_Escape)
    assert not viewer.isVisible() and window.footer.detail.isVisible() and window.model.query.active
    QTimer.singleShot(0, lambda: details_action("重试归类…"))
    window.footer.detail.click()
    wait_for(lambda: not window._busy and window.model.folder_id == replacement.id
             and window.model.rowCount() == 1)
    assert opened == [replacement.id] and not window.model.query.active
    assert window.folders.tree.items[replacement.id].text(1) == "1"
    unresolved = []
    reopened = LibraryService().open(library.root, on_recovery=unresolved.append)
    assert not unresolved
    assert AssetService(reopened).list_assets(folder_id=replacement.id).items == (asset,)
    assert AssetService(reopened).list_assets().total == 1


def test_can_create_a_retry_target_when_last_folder_disappeared(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folders = FolderService(library)
    original = folders.create("原文件夹")
    publish = imports.publish_original

    def remove_last(current: Library, operation: ImportOperation) -> None:
        publish(current, operation)
        folders.delete(original.id)

    monkeypatch.setattr(imports, "publish_original", remove_last)
    open_library(window, library)
    source = picture(tmp_path / "人物.png", "purple")
    drop_files(window, row_point(window, original.id), source)
    wait_for(lambda: not window._busy and window.footer.detail.isVisible())
    assert not window.folders.folders
    source.unlink()

    def retry() -> None:
        dialog = QApplication.activeModalWidget()
        button = next(b for b in dialog.findChildren(QPushButton) if "重试归类" in b.text())
        button.click()

    for name, accepted in (("", False), ("人物参考", True)):
        monkeypatch.setattr(QInputDialog, "getText", lambda *args: (name, accepted))
        QTimer.singleShot(0, retry)
        window.footer.detail.click()
        if not accepted:
            assert not folders.list_folders() and window.footer.detail.isVisible()
    wait_for(lambda: not window._busy and window.model.folder_id and window.model.rowCount() == 1)
    target, = folders.list_folders()
    assert target.name == "人物参考" and target.id == window.model.folder_id and target.asset_count == 1
    assert not AssetService(library).unassigned_imports()


def test_context_menu_moves_copies_filters_and_respects_folder_delete(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folders = FolderService(library)
    first, second = folders.create("原图"), folders.create("练习")
    sources = [picture(tmp_path / f"{i}.png", color) for i, color in enumerate(("red", "blue", "grey"))]
    imports = ImportService(library).import_paths(sources, folder_id=first.id)
    ids = [r.operation.asset.id for r in imports.results]
    folders.add_assets(second.id, ids)
    open_library(window, library)
    tree = window.folders.tree
    tree.setCurrentItem(tree.items[first.id])
    wait_for(lambda: window.model.folder_id == first.id and window.model.rowCount() == 3)
    grid, menu = window.grid, window.asset_menu

    def popup(row: int) -> None:
        point = grid.visualRect(window.model.index(row)).center()
        viewport = grid.viewport()
        QTest.mouseClick(viewport, Qt.MouseButton.RightButton, pos=point)
        event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point, viewport.mapToGlobal(point))
        QApplication.sendEvent(viewport, event)
        wait_for(lambda: menu.isVisible() and menu.search.hasFocus())

    grid.selectAll()
    popup(1)
    assert len(window._selected_ids()) == 3 and not menu.rename.isEnabled()
    assert menu.remove.isVisible() and menu.trash.isVisible() and not menu.purge.isVisible()
    menu.hide()
    grid.clearSelection()
    grid.setCurrentIndex(window.model.index(0))
    popup(1)
    selected = window.model.asset(1)
    assert window._selected_ids() == (selected.id,)
    menu.search.setText("重命名")
    assert menu.rename.isVisible() and not menu.trash.isVisible()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("新名字.png", True))
    QTest.keyClick(menu.search, Qt.Key.Key_Return)
    wait_for(lambda: not window._busy and window.model.rowCount() == 3
             and window.model.asset(1).image.name == "新名字.png")
    popup(1)
    menu.hide()
    grid.setFocus()
    wait_for(grid.hasFocus)
    assert window._selected_ids() == (selected.id,) and window.folders.remove.isEnabled()
    QTest.keyClick(grid, Qt.Key.Key_Delete)
    assert window._busy
    wait_for(lambda: not window._busy and window.model.rowCount() == 2)
    assert folders.memberships(selected.id) == (second.id,)
    assert AssetService(library).list_assets(trashed=True).total == 0
    popup(0)
    menu.hide()
    menu.duplicate.trigger()
    wait_for(lambda: not window._busy and window.model.rowCount() == 3)
    assert "副本" in window.model.asset(0).image.name
    assert AssetService(library).list_assets().total == 4
    window.folders.show_all()
    wait_for(lambda: window.model.rowCount() == 4)
    popup(0)
    assert not menu.remove.isVisible()
    menu.hide()
    menu.trash.trigger()
    wait_for(lambda: not window._busy and window.model.rowCount() == 3)
    window.folders.show_trash()
    wait_for(lambda: window.model.rowCount() == 1)
    popup(0)
    assert menu.restore.isVisible() and menu.purge.isVisible() and not menu.trash.isVisible()
    menu.hide()
    menu.restore.trigger()
    wait_for(lambda: not window._busy and window.empty.isVisible())
    assert AssetService(library).list_assets().total == 4


def test_duplicate_dialog_move_then_keep_both_and_cancel(
    window: MainWindow, library: Library, tmp_path: Path,
) -> None:
    folders = FolderService(library)
    first, second = folders.create("构图"), folders.create("海风")
    source = picture(tmp_path / "画.png", "teal")
    other = picture(tmp_path / "新图.png", "ivory")
    original = ImportService(library).import_file(source, folder_id=first.id).operation.asset
    open_library(window, library)
    window.import_paths([source], folder_id=second.id)
    wait_for(lambda: window.import_dialog is not None)
    assert window.import_dialog.keep_links.isVisible()
    window.import_dialog.confirm.click()
    wait_for(lambda: not window._busy and window.model.folder_id == second.id and window.model.rowCount() == 1)
    assert folders.memberships(original.id) == (second.id,)
    window.import_paths([source], folder_id=first.id)
    wait_for(lambda: window.import_dialog is not None)
    window.import_dialog.both.click()
    window.import_dialog.confirm.click()
    wait_for(lambda: not window._busy and window.model.folder_id == first.id and window.model.rowCount() == 1)
    assert window.model.asset(0).id != original.id
    window.import_paths([source, other])
    wait_for(lambda: window.import_dialog is not None)
    window.import_dialog.reject()
    wait_for(lambda: not window._busy and window.model.rowCount() == 1)
    assert window.model.folder_id == first.id and AssetService(library).list_assets().total == 2
    assert "已取消" in window.footer.message.text()


def test_close_window_during_duplicate_prompt(
    window: MainWindow, library: Library, tmp_path: Path,
) -> None:
    source = picture(tmp_path / "画.png", "red")
    ImportService(library).import_file(source)
    open_library(window, library)
    window.import_paths([source])
    wait_for(lambda: window.import_dialog is not None)
    window.close()
    wait_for(lambda: not window.isVisible())
    assert not window.tasks.pool.activeThreadCount()
    assert AssetService(library).list_assets().total == 1


def drop_web(window: MainWindow, target: UUID, mime: QMimeData) -> None:
    args = (QPointF(row_point(window, target)), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier)
    enter, drop = QDragEnterEvent(*args), QDropEvent(*args)
    QApplication.sendEvent(window, enter)
    assert enter.isAccepted()
    QApplication.sendEvent(window, drop)
    assert drop.isAccepted() and drop.dropAction() == Qt.DropAction.CopyAction


@pytest.mark.parametrize("mode", ["encoded", "pixels", "file", "html"])
def test_browser_drop_keeps_post_image_and_caption(
    window: MainWindow, library: Library, tmp_path: Path, mode: str,
) -> None:
    import base64

    from PySide6.QtGui import QImage

    folder = FolderService(library).create("画师作品")
    post = "https://x.com/iris_artist/status/123/photo/1"
    direct = "https://pbs.twimg.com/media/image?format=png&name=large"
    source = picture(tmp_path / "原图.png", "orchid")
    data = source.read_bytes()
    open_library(window, library)
    mime = QMimeData()
    if mode == "encoded":
        mime.setUrls([QUrl(direct)])
        mime.setData("image/png", data)
    elif mode == "pixels":
        mime.setImageData(QImage.fromData(data))
    elif mode == "file":
        mime.setUrls([QUrl.fromLocalFile(str(source))])
    else:
        direct = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
    mime.setHtml(f'<a href="{post}"><img src="{direct}" alt="海岸 &amp; 风"></a>')
    drop_web(window, folder.id, mime)
    wait_for(lambda: not window._busy and window.model.folder_id == folder.id and window.model.rowCount() == 1)
    asset = window.model.asset(0)
    assert "已保存来源" in window.footer.message.text()
    assert (asset.image.width, asset.image.height) == (36, 32)
    if mode != "pixels":
        assert (library.root / asset.image.relative_path).read_bytes() == data
    info = MetadataService(library).summary(asset.id)
    assert info.source_url == post and "海岸 & 风" in info.note
    if mode != "html":
        assert direct in info.note
    else:
        assert "base64" not in info.note
    assert source.read_bytes() == data


def test_browser_link_only_preserves_folder_and_requires_a_local_image(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from PySide6.QtWidgets import QFileDialog

    from iris.ui.browser_drop import BrowserLinkDialog

    folder = FolderService(library).create("画师作品")
    source = picture(tmp_path / "夜景.png", "navy")
    open_library(window, library)
    page = "https://www.pixiv.net/artworks/1234"
    direct = "https://i.pximg.net/img-original/test.png"
    mime = QMimeData()
    mime.setUrls([QUrl(direct)])
    mime.setData('application/x-qt-windows-mime;value="HTML Format"', f"Version:1.0\r\nSourceURL:{page}\r\n".encode())
    mime.setHtml(f'<img src="{direct}">')
    drop_web(window, folder.id, mime)
    dialog = window.findChild(BrowserLinkDialog)
    assert dialog and dialog.isVisible() and dialog.source.text() == page
    dialog.reject()
    wait_for(lambda: window.findChild(BrowserLinkDialog) is None)
    assert AssetService(library).list_assets().total == 0
    drop_web(window, folder.id, mime)
    dialog = window.findChild(BrowserLinkDialog)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(source), ""))
    dialog.source.setText("file:///C:/unsafe.png")
    dialog.choose.click()
    assert dialog.error.isVisible() and not window._busy
    dialog.source.setText(page)
    dialog.choose.click()
    wait_for(lambda: not window._busy and window.model.folder_id == folder.id and window.model.rowCount() == 1)
    info = MetadataService(library).summary(window.model.asset(0).id)
    assert info.source_url == page and direct in info.note
