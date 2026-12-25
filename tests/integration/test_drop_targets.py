"""R20 pointer feedback, hover navigation and private in-process Qt drags."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDrag, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from iris.domain.library import LibraryError
from iris.services import AssetService, FolderService, ImportService, LibraryService
from iris.services.drag_files import DragFiles
from iris.ui.grid import ASSET_MIME
from iris.ui.main_window import MainWindow


def wait_for(check: Callable[[], bool]) -> None:
    loop = QEventLoop()
    timer, timeout = QTimer(), QTimer()
    timer.timeout.connect(lambda: loop.quit() if check() else None)
    timeout.timeout.connect(loop.quit)
    timer.start(10)
    timeout.start(5000)
    loop.exec()
    timer.stop()
    timeout.stop()
    assert check()


@pytest.fixture
def window(tmp_path: Path) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "测试库")
    folders = FolderService(library)
    group = folders.create("00 光影")
    folders.create("明暗", group.id)
    for number in range(15):
        folders.create(f"场景 {number:02}")
    for color in ("purple", "teal"):
        src = tmp_path / f"{color}.png"
        with Image.new("RGB", (32, 24), color) as image:
            image.save(src)
        assert ImportService(library).import_file(src).status == "imported"
    w = MainWindow()
    w.resize(840, 520)
    w.show()
    try:
        w.open_library(library.root)
        wait_for(lambda: w.model.rowCount() == 2 and w.grid.isVisible())
        yield w
    finally:
        w.close()
        wait_for(lambda: not w.isVisible())
        w.deleteLater()
        app.processEvents()


def center(window: MainWindow, widget: QWidget) -> QPointF:
    return QPointF(widget.mapTo(window, widget.rect().center()))


def first_row(window: MainWindow) -> QPointF:
    tree = window.folders.tree
    rect = tree.visualItemRect(tree.topLevelItem(0))
    return QPointF(tree.viewport().mapTo(window, rect.center()))


def args(point: QPointF, mime: QMimeData) -> tuple:
    return point, Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


def external(tmp_path: Path) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "purple.png"))])
    return mime


def test_hover_expands_then_scrolls_without_switching_folder(window: MainWindow, tmp_path: Path) -> None:
    tree = window.folders.tree
    parent = tree.topLevelItem(0)
    parent.setExpanded(False)
    mime = external(tmp_path)
    enter = QDragEnterEvent(*args(first_row(window), mime))
    QApplication.sendEvent(window, enter)
    drops = window.drops
    assert enter.isAccepted() and enter.dropAction() == Qt.DropAction.CopyAction
    assert drops.hint.text() == "导入到 00 光影" and drops.outline.isVisible()
    assert drops.outline.geometry().contains(first_row(window).toPoint())
    wait_for(parent.isExpanded)
    assert window.folders.folder_id is None and window.model.rowCount() == 2
    edge = tree.viewport().rect().bottomLeft() + QPoint(45, -3)
    move = QDragMoveEvent(*args(QPointF(tree.viewport().mapTo(window, edge)), mime))
    QApplication.sendEvent(window, move)
    scroll = tree.verticalScrollBar()
    wait_for(lambda: scroll.value() > 0)
    QApplication.sendEvent(window, QDragLeaveEvent())
    assert not drops.hint.isVisible() and not drops.outline.isVisible()
    assert not drops._expand.isActive() and not drops._scroll.isActive()
    assert window.folders.folder_id is None and not window._busy


def test_crossing_blocked_area_can_resume_hover_and_leave(window: MainWindow, tmp_path: Path) -> None:
    mime = external(tmp_path)
    enter = QDragEnterEvent(*args(center(window, window.folders.trash), mime))
    QApplication.sendEvent(window, enter)
    assert enter.dropAction() == Qt.DropAction.IgnoreAction
    assert "不能放置" in window.drops.hint.text()
    for widget in (window.folders.smart, window.folders.smart_new, window.folders.boards):
        event = QDragMoveEvent(*args(center(window, widget), mime))
        QApplication.sendEvent(window, event)
        assert not event.isAccepted() and not window.drops.outline.isVisible()
    valid = QDragMoveEvent(*args(first_row(window), mime))
    QApplication.sendEvent(window, valid)
    assert valid.isAccepted() and window.drops.outline.isVisible()
    assert "导入到 00 光影" == window.drops.hint.text()
    forbidden = QDropEvent(*args(center(window, window.folders.boards), mime))
    QApplication.sendEvent(window, forbidden)
    assert not forbidden.isAccepted() and not window._busy and not window.drops.hint.isVisible()


def test_unsafe_or_forged_payload_is_never_imported(window: MainWindow, tmp_path: Path) -> None:
    remote = external(tmp_path)
    remote.setUrls([*remote.urls(), QUrl("https://example.invalid/a.png")])
    network = QMimeData()
    network.setUrls([QUrl("file://example.invalid/share/a.png")])
    unc = QMimeData()
    unc.setUrls([QUrl("file:////example.invalid/share/a.png")])
    forged = external(tmp_path)
    forged.setData(ASSET_MIME, b"untrusted")
    for mime in (remote, network, unc, forged):
        enter = QDragEnterEvent(*args(first_row(window), mime))
        window.dragEnterEvent(enter)
        assert not enter.isAccepted()
        drop = QDropEvent(*args(first_row(window), mime))
        window.dropEvent(drop)
        assert not drop.isAccepted() and not window._busy
    assert not window.drops.hint.isVisible()


def test_disabling_folder_before_release_blocks_drop(window: MainWindow, tmp_path: Path) -> None:
    mime = external(tmp_path)
    target = args(first_row(window), mime)
    window.dragEnterEvent(QDragEnterEvent(*target))
    assert window.drops.outline.isVisible()
    window.folders.tree.topLevelItem(0).setDisabled(True)
    drop = QDropEvent(*target)
    window.dropEvent(drop)
    assert not drop.isAccepted() and not window._busy and not window.drops.hint.isVisible()


def test_internal_drop_requires_source_grid_and_cancel_cleans_feedback(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    grid = window.grid
    grid.setCurrentIndex(window.model.index(0))
    seen = []

    class Enter(QDragEnterEvent):
        def source(self) -> QWidget:
            return grid

    def cancel(drag: QDrag, actions: Qt.DropAction) -> Qt.DropAction:
        target = args(first_row(window), drag.mimeData())
        external_event = QDragEnterEvent(*target)
        window.dragEnterEvent(external_event)
        seen.append(external_event.isAccepted())
        window.dragEnterEvent(Enter(*target))
        seen.append(window.drops.outline.isVisible())
        return Qt.DropAction.IgnoreAction

    monkeypatch.setattr(QDrag, "exec", cancel)
    grid.startDrag(Qt.DropAction.CopyAction)
    wait_for(lambda: bool(seen))
    assert seen == [False, True]
    assert not window.drops.hint.isVisible() and not window.drops.outline.isVisible()
    assert grid.active_drag is None and not window._busy


def test_real_grid_gesture_keeps_multiple_items_and_expires_token(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    grid = window.grid
    left = Qt.MouseButton.LeftButton
    first, second = (grid.visualRect(window.model.index(i)).center() for i in range(2))
    QTest.mouseClick(grid.viewport(), left, pos=first)
    QTest.mouseClick(grid.viewport(), left, Qt.KeyboardModifier.ControlModifier, pos=second)
    ids = window._selected_ids()
    assert len(ids) == 2
    captured = []
    delivered = []
    monkeypatch.setattr(window, "move_assets", lambda folder, keys: delivered.append((folder, keys)))

    class Enter(QDragEnterEvent):
        def source(self) -> QWidget:
            return grid

    class Drop(QDropEvent):
        def source(self) -> QWidget:
            return grid

    def run(drag: QDrag, actions: Qt.DropAction) -> Qt.DropAction:
        mime = drag.mimeData()
        copies = [Path(url.toLocalFile()) for url in mime.urls()]
        assert {p.name for p in copies} == {"purple.png", "teal.png"}
        for path in copies:
            assert not path.is_relative_to(window.model.library.root)
            assert path.read_bytes() == (window.model.library.root.parent / path.name).read_bytes()
        target = args(first_row(window), mime)
        window.dragEnterEvent(Enter(*target))
        label = window.drops.hint.text()
        drop = Drop(*target)
        window.dropEvent(drop)
        captured.append((actions, label, mime.formats(), bytes(mime.data(ASSET_MIME)), drop.isAccepted()))
        return drop.dropAction()

    monkeypatch.setattr(QDrag, "exec", run)
    QTest.mousePress(grid.viewport(), left, pos=first)
    QTest.mouseMove(grid.viewport(), first + QPoint(35, 20))
    wait_for(lambda: bool(captured))
    QTest.mouseRelease(grid.viewport(), left, pos=first + QPoint(35, 20))
    (actions, label, formats, token, accepted), = captured
    assert accepted and actions == Qt.DropAction.CopyAction and label == "移动到 00 光影"
    assert set(formats) == {ASSET_MIME, "text/uri-list"} and len(token) == 16
    assert window._selected_ids() == ids and grid.active_drag is None
    assert delivered == [(window.folders.folders[0].id, ids)]
    expired = QMimeData()
    expired.setData(ASSET_MIME, token)
    enter = Enter(*args(first_row(window), expired))
    window.dragEnterEvent(enter)
    assert not enter.isAccepted() and not window.drops.hint.isVisible()


def test_model_reset_cancels_drag_without_retargeting(window: MainWindow, tmp_path: Path) -> None:
    mime = external(tmp_path)
    point = first_row(window)
    window.dragEnterEvent(QDragEnterEvent(*args(point, mime)))
    assert window.drops.outline.isVisible()
    window.reload()
    assert not window.drops.outline.isVisible()
    stale = QDropEvent(*args(point, mime))
    window.dropEvent(stale)
    assert not stale.isAccepted() and not window._busy


def test_export_copies_keep_library_intact_and_disambiguate_names(window: MainWindow) -> None:
    library = window.model.library
    ids = tuple(window.model.asset(i).id for i in range(2))
    service = AssetService(library)
    for uid in ids:
        service.rename(uid, "日落.png")
    originals = service.original_paths(ids)
    files = DragFiles.prepare(library, ids)
    with files.directory:
        assert [p.name for p in files.paths] == ["日落.png", "日落 (2).png"]
        files.paths[0].write_bytes(b"external edit")
        assert service.original_paths(ids) == originals
    assert not any(p.exists() for p in files.paths)
    originals[1].write_bytes(b"corrupt")
    with pytest.raises(LibraryError, match="原图内容"):
        DragFiles.prepare(library, ids)
