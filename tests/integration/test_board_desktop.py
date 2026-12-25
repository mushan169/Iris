"""Exercise the drawing canvas in temporary libraries with a real Qt event loop."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QDrag, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget

from iris.domain.library import Library, LibraryError
from iris.services import (
    AssetService, FolderService, ImageService, ImportService, LibraryService, Raster, TrashService,
)
from iris.services.boards import MAX_BOARD_ITEMS, Board, BoardService
from iris.ui.boards import BoardDialog
from iris.ui.grid import ASSET_MIME
from iris.ui.main_window import MainWindow


def wait_for(check: Callable[[], bool]) -> None:
    loop = QEventLoop()
    timer, timeout = QTimer(), QTimer()
    timer.timeout.connect(lambda: loop.quit() if check() else None)
    timeout.timeout.connect(loop.quit)
    timer.start(10)
    timeout.start(10000)
    loop.exec()
    timeout.stop()
    timer.stop()
    assert check()


@pytest.fixture
def library(tmp_path: Path) -> Library:
    lib = LibraryService().create(tmp_path / "参考.irislib")
    for i, colour in enumerate(("red", "teal", "purple")):
        source = tmp_path / f"案例 {i}.png"
        with Image.new("RGB", (24 + 20 * i, 44), colour) as image:
            image.save(source)
        assert ImportService(lib).import_file(source).status == "imported"
    return lib


@pytest.fixture
def ids(library: Library) -> tuple[UUID, ...]:
    return tuple(asset.id for asset in AssetService(library).list_assets().items)


@contextmanager
def editor(library: Library, selected: tuple[UUID, ...] = ()) -> Iterator[BoardDialog]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    dialog = BoardDialog(library, selected)
    dialog.resize(840, 520)
    dialog.show()
    wait_for(lambda: not dialog.busy and dialog.board is not None)
    try:
        yield dialog
    finally:
        if dialog.isVisible():
            # Failed assertions should never leave a modal prompt waiting in CI.
            dialog._dirty = False
            dialog.reject()
            wait_for(lambda: not dialog.isVisible())
        dialog.deleteLater()
        app.processEvents()


def loaded(dialog: BoardDialog) -> bool:
    return not dialog.busy and not any(piece.loading for piece in dialog.canvas.pieces.values())


def save(dialog: BoardDialog) -> Board:
    assert dialog.save.isEnabled()
    dialog.save.click()
    wait_for(lambda: not dialog.busy)
    assert not dialog.error.isVisible() and not dialog.save.isEnabled()
    assert dialog.board and dialog.board.revision > 0
    return dialog.board


def test_drag_transform_reopen_rename_and_append(library: Library, ids: tuple[UUID, ...]) -> None:
    originals = {p: p.read_bytes() for p in (library.root / "assets").rglob("*.png")}
    assert len(originals) == 3
    with editor(library, ids) as dialog:
        wait_for(lambda: loaded(dialog))
        canvas = dialog.canvas
        piece = canvas.ordered()[0]
        assert all(not item.image.isNull() for item in canvas.ordered())
        assert not dialog.remove.isEnabled() and not dialog.delete.isEnabled()
        assert dialog.width() == 840 and dialog.height() == 520
        before = piece.pos()
        pos = canvas.mapFromScene(before)
        end = pos + QPoint(64, 40)
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        QTest.mouseMove(canvas.viewport(), end, 20)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
        assert piece.pos() != before and piece.isSelected()
        dialog.front.click()
        dialog.larger.click()
        dialog.left.click()
        assert piece.scale() > 1 and piece.rotation() == -15 and piece.zValue() == 2
        dialog.name.setText("海岸写生")
        dialog.fit.click()
        QTest.keyClick(dialog, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
        wait_for(lambda: not dialog.busy and dialog.board.revision == 1)
        original = BoardService(library).get(dialog.board.id)
        assert original.items[-1] == piece.snapshot()

    with editor(library) as dialog:
        assert not dialog.add.isVisible() and dialog.name.text() == "海岸写生"
        assert tuple(piece.snapshot() for piece in dialog.canvas.ordered()) == original.items
        dialog.canvas.ordered()[-1].setSelected(True)
        dialog.back.click()
        dialog.right.click()
        dialog.smaller.click()
        dialog.name.setText("光影")
        saved = save(dialog)
        assert saved.items[0].id == original.items[-1].id
        assert saved.items[0].scale == 1 and saved.items[0].rotation == 0
        assert saved.revision == 2 and saved.name == "光影"

    with editor(library, ids[:1]) as dialog:
        assert len(dialog.canvas.pieces) == 1 and dialog.board.revision == 0
        dialog.boards.setCurrentRow(0)
        wait_for(lambda: not dialog.busy and dialog.board.id == saved.id)
        dialog.add.click()
        assert len(dialog.canvas.pieces) == 4
        assert len(save(dialog).items) == 4
        dialog.canvas.ordered()[0].setSelected(True)
        dialog.remove.click()
        assert "共 3 张" in dialog.count.text()
        assert len(save(dialog).items) == 3
    assert originals == {p: p.read_bytes() for p in originals}


def test_placeholders_round_trip_and_recovery(library: Library, ids: tuple[UUID, ...]) -> None:
    with editor(library, ids) as dialog:
        original = save(dialog)
    trash = TrashService(library)
    trash.move_to_trash(ids[:2])
    trash.delete_permanently(ids[:1], confirmed=True)
    with editor(library) as dialog:
        wait_for(lambda: loaded(dialog))
        deleted, trashed, live = dialog.canvas.ordered()
        assert "永久删除" in deleted.message and "回收站" in trashed.message
        assert not live.image.isNull() and "占位 2" in dialog.count.text()
        assert trashed.snapshot().id == original.items[1].id
        deleted.setPos(-100, 250)
        saved = save(dialog)
        assert saved.items[0].asset_id is None
        trash.restore(ids[1:2])
        dialog.reload.click()
        wait_for(lambda: loaded(dialog))
        deleted, restored, live = dialog.canvas.ordered()
        assert deleted.snapshot() == saved.items[0] and not restored.image.isNull()
        assert restored.snapshot() == original.items[1]
        deleted.setSelected(True)
        dialog.remove.click()
        assert len(save(dialog).items) == 2
    assert AssetService(library).list_assets().total == 2


def test_cancel_discard_and_delete_do_not_delete_assets(
    library: Library, ids: tuple[UUID, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    execute = QMessageBox.exec
    actions = iter((False, False, True, False, True))
    prompts = []

    def respond(box: QMessageBox) -> int:
        button = box.defaultButton()
        assert button.text() == "取消" and box.escapeButton() == button
        prompts.append(box.text())
        if next(actions):
            button = next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole)
        QTimer.singleShot(0, button.click)
        return execute(box)

    monkeypatch.setattr(QMessageBox, "exec", respond)
    with editor(library, ids) as dialog:
        saved = save(dialog)
        dialog.new.click()
        dialog.name.setText("新画布")
        dialog.reject()
        assert dialog.isVisible() and dialog.name.text() == "新画布"
        dialog.boards.setCurrentRow(0)
        assert dialog.boards.currentRow() == -1 and dialog.board.revision == 0
        dialog.boards.setCurrentRow(0)
        wait_for(lambda: dialog.board == saved)
        dialog.delete.click()
        assert BoardService(library).get(saved.id) == saved
        dialog.delete.click()
        wait_for(lambda: not dialog.busy and dialog.boards.count() == 0)
        assert not BoardService(library).list_boards()
        assert len(prompts) == 5
    assert AssetService(library).list_assets().total == 3


def test_failed_save_preserves_edits_and_reloads_after_conflict(
    library: Library, ids: tuple[UUID, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    with editor(library, ids) as dialog:
        saved = save(dialog)
        dialog.new.click()
        dialog.name.setText(saved.name)
        dialog.canvas.ordered()[0].setPos(100, 200)
        dialog.save.click()
        wait_for(dialog.error.isVisible)
        assert "同名" in dialog.error.text() and dialog.save.isEnabled()
        dialog.name.setText("重试")
        copy = save(dialog)
        assert copy.items[0].x == 100
        external = BoardService(library).save(replace(copy, name="另一窗口"))
        dialog.name.setText("覆盖")
        dialog.save.click()
        wait_for(dialog.error.isVisible)
        assert dialog.name.text() == "覆盖" and dialog.save.isEnabled()
        assert BoardService(library).get(copy.id) == external
        monkeypatch.setattr(dialog, "_discard", lambda: True)
        dialog.reload.click()
        wait_for(lambda: not dialog.busy and dialog.board == external)
        assert dialog.name.text() == external.name


def test_wait_for_inflight_save_on_close(
    library: Library, ids: tuple[UUID, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, release = Event(), Event()
    original = BoardService.save

    def paused(self: BoardService, board: Board) -> Board:
        assert get_ident() != owner
        started.set()
        assert release.wait(10)
        return original(self, board)

    owner = get_ident()
    monkeypatch.setattr(BoardService, "save", paused)
    with editor(library, ids) as dialog:
        dialog.name.setText("画布")
        dialog.save.click()
        wait_for(started.is_set)
        try:
            dialog.reject()
            assert dialog.isVisible() and not dialog.save.isEnabled() and not dialog.canvas.isEnabled()
        finally:
            release.set()
        wait_for(lambda: not dialog.isVisible())
    assert BoardService(library).list_boards()[0].name == "画布"


def test_late_and_failed_thumbnails_leave_the_right_layout(
    library: Library, ids: tuple[UUID, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, release = Event(), Event()
    original = ImageService.thumbnail
    owner = get_ident()

    def paused(self: ImageService, key: UUID, size: str) -> Raster:
        assert get_ident() != owner
        if key == ids[0]:
            started.set()
            assert release.wait(10)
        if key == ids[1]:
            raise LibraryError("模拟读取失败")
        return original(self, key, size)

    with editor(library, ids[1:]) as dialog:
        saved = save(dialog)
    monkeypatch.setattr(ImageService, "thumbnail", paused)
    with editor(library, ids[:1]) as dialog:
        wait_for(started.is_set)
        try:
            dialog.boards.setCurrentRow(0)
            wait_for(lambda: loaded(dialog) and dialog.board == saved)
        finally:
            release.set()
        wait_for(lambda: not dialog.canvas.tasks.pool.activeThreadCount())
        failed, live = dialog.canvas.ordered()
        assert "无法读取" in failed.message and not live.image.isNull()
        assert tuple(p.snapshot() for p in (failed, live)) == saved.items


def test_over_limit_selection_is_not_partially_added(library: Library, ids: tuple[UUID, ...]) -> None:
    with editor(library, ids[:1] * (MAX_BOARD_ITEMS + 1)) as dialog:
        assert dialog.error.isVisible() and str(MAX_BOARD_ITEMS) in dialog.error.text()
        assert not dialog.canvas.pieces and not BoardService(library).list_boards()


def test_main_window_selection_and_escaped_board_name(library: Library) -> None:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow()
    window.show()
    try:
        window.open_library(library.root)
        wait_for(lambda: window.model.rowCount() == 3)
        window.grid.selectAll()
        window.folders.boards.click()
        dialog = window.boards
        assert dialog is not None and not window._busy and not dialog.isModal()
        wait_for(lambda: loaded(dialog))
        title = "<img src='sample'>" + "日落" * 200
        dialog.name.setText(title)
        saved = save(dialog)
        assert saved.name == title and len(saved.items) == 3
        tooltip = dialog.boards.item(0).toolTip()
        assert "<img" not in tooltip and "&lt;img" in tooltip and "…" in tooltip
        dialog.reject()
        wait_for(lambda: not window._busy and window.boards is None)
        assert len(window.grid.selectedIndexes()) == 3
        window.folders.trash.click()
        wait_for(lambda: window.model.trashed)
        assert not window.folders.boards.isVisible()
    finally:
        if window.boards is not None:
            window.boards._dirty = False
            window.boards.reject()
            wait_for(lambda: window.boards is None)
        window.close()
        wait_for(lambda: not window.isVisible())
        window.deleteLater()
        app.processEvents()


def test_canvas_first_layout_keyboard_and_context_menu(library: Library, ids: tuple[UUID, ...]) -> None:
    with editor(library, ids) as dialog:
        wait_for(lambda: loaded(dialog))
        canvas = dialog.canvas
        assert not dialog.header.isVisible() and not dialog.sidebar.isVisible()
        assert not dialog.tools.isVisible() and not dialog.bar.isVisible()
        assert canvas.size() == dialog.size()
        piece = canvas.ordered()[0]
        dialog.canvas.customContextMenuRequested.emit(canvas.mapFromScene(piece.pos()))
        wait_for(dialog.menu.isVisible)
        assert piece.isSelected()
        action = next(item for item in dialog.menu.actions() if "右转" in item.text())
        dialog.menu.hide()
        action.trigger()
        assert piece.rotation() == 15
        assert dialog.menu_button.isEnabled()
        canvas.setFocus()
        wait_for(canvas.hasFocus)
        QTest.keyClick(canvas, Qt.Key.Key_Tab)
        wait_for(dialog.header.isVisible)
        assert dialog.sidebar.isVisible() and dialog.tools.isVisible()
        QTest.keyClick(canvas, Qt.Key.Key_Tab)
        wait_for(dialog.header.isHidden)
        dialog.resize(440, 300)
        assert canvas.size() == dialog.size() and dialog.width() == 440
        QTest.keyClick(canvas, Qt.Key.Key_F11)
        wait_for(dialog.isFullScreen)
        QTest.keyClick(canvas, Qt.Key.Key_F11)
        wait_for(lambda: not dialog.isFullScreen())
        dialog._pin()
        assert dialog.isVisible() and dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        dialog._pin()
        assert not dialog.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        assert save(dialog).items[0].rotation == 15


@pytest.fixture
def browser(library: Library) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow()
    window.show()
    window.open_library(library.root)
    wait_for(lambda: window.model.rowCount() == 3)
    window.folders.boards.click()
    wait_for(lambda: window.boards.board is not None and loaded(window.boards))
    try:
        yield window
    finally:
        if window.import_dialog:
            window.import_dialog.reject()
        if not window._closing:
            wait_for(lambda: not window._busy)
            if window.boards:
                window.boards._dirty = False
            window.close()
        wait_for(lambda: window.boards is None and not window.isVisible())
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("pinned", [False, True])
def test_board_stays_independent_when_browser_is_minimized_or_hidden(
    browser: MainWindow, ids: tuple[UUID, ...], pinned: bool,
) -> None:
    board = browser.boards
    if pinned:
        board.bar.pin.click()
    assert board.bar.pin.isChecked() == pinned
    # Windows hides owned windows on minimize even when Qt still reports them visible.
    assert board.windowHandle().transientParent() is None
    board.place(ids[:1], QPointF(42, 17))
    wait_for(lambda: loaded(board))
    view = board.canvas.viewportTransform()
    browser.showMinimized()
    wait_for(browser.isMinimized)
    assert board.isVisible() and not board.isMinimized()
    board.canvas.ordered()[0].setPos(62, 32)
    saved = save(board)
    assert (saved.items[0].x, saved.items[0].y) == (62, 32)
    assert browser.isMinimized()
    browser.showNormal()
    browser.hide()
    QApplication.processEvents()
    assert board.isVisible() and not board.isMinimized()
    browser.show()
    QApplication.processEvents()
    assert browser.boards is board and board.canvas.viewportTransform() == view
    assert board.bar.pin.isChecked() == pinned
    board.showMinimized()
    wait_for(board.isMinimized)
    assert browser.isVisible() and not browser.isMinimized()
    browser.folders.boards.click()
    wait_for(lambda: not board.isMinimized())
    assert browser.boards is board and board.board == saved


def test_browser_close_respects_independent_board_edits(
    browser: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    board = browser.boards
    board.name.setText("光影习作")
    monkeypatch.setattr(board, "_confirm", lambda *args: False)
    assert not browser.close()
    assert browser.isVisible() and board.isVisible() and board._dirty
    save(board)
    browser.close()
    wait_for(lambda: browser.boards is None and not browser.isVisible())


def send_drop(
    dialog: BoardDialog, mime: QMimeData, point: QPoint, source: QWidget | None = None,
) -> bool:
    class Enter(QDragEnterEvent):
        def source(self) -> QWidget | None:
            return source

    class Move(QDragMoveEvent):
        def source(self) -> QWidget | None:
            return source

    class Drop(QDropEvent):
        def source(self) -> QWidget | None:
            return source

    viewport = dialog.canvas.viewport()
    args = (QPointF(point), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier)
    for event_type in (Enter, Move, Drop):
        event = event_type(*args)
        QApplication.sendEvent(viewport, event)
        if not event.isAccepted() or event.dropAction() == Qt.DropAction.IgnoreAction:
            QApplication.sendEvent(viewport, QDragLeaveEvent())
            return False
        assert event.dropAction() == Qt.DropAction.CopyAction
    return True


def files(*paths: Path) -> QMimeData:
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    return data


def test_open_empty_then_drag_from_grid_without_moving_assets(
    library: Library, browser: MainWindow, ids: tuple[UUID, ...], monkeypatch: pytest.MonkeyPatch,
) -> None:
    board = browser.boards
    grid = browser.grid
    canvas = board.canvas
    assert not canvas.pieces and not board.isModal() and grid.isEnabled()
    browser.folders.boards.click()
    assert browser.boards is board
    folder = FolderService(library).create("构图")
    FolderService(library).add_assets(folder.id, ids[:1])
    point = canvas.viewport().rect().center() + QPoint(-35, 40)
    center = canvas.mapToScene(point)
    zoom = canvas.transform()
    delivered = []

    def dispatch(drag: QDrag, *args: object) -> Qt.DropAction:
        delivered.append(send_drop(board, drag.mimeData(), point, grid))
        return Qt.DropAction.CopyAction

    monkeypatch.setattr(QDrag, "exec", dispatch)
    grid.setCurrentIndex(browser.model.index(0))
    assert board.selected == ids[:1]
    grid.startDrag(Qt.DropAction.CopyAction)
    wait_for(lambda: bool(delivered))
    assert delivered == [True]
    wait_for(lambda: loaded(board))
    first, = canvas.ordered()
    assert first.pos() == center and first.isSelected() and board._dirty
    assert first.item.asset_id == ids[0] and canvas.transform() == zoom
    grid.selectAll()
    grid.startDrag(Qt.DropAction.CopyAction)
    wait_for(lambda: len(delivered) == 2 and loaded(board))
    assert delivered == [True, True] and len(canvas.pieces) == 4
    assert len(canvas.scene().selectedItems()) == 3
    assert FolderService(library).memberships(ids[0]) == (folder.id,)
    assert AssetService(library).list_assets().total == 3
    saved = save(board)
    board.reject()
    wait_for(lambda: browser.boards is None)
    grid.clearSelection()
    browser.folders.boards.click()
    wait_for(lambda: loaded(browser.boards) and browser.boards.board == saved)
    assert browser.boards.canvas.ordered()[0].pos() == center


def test_file_drop_imports_at_cursor_duplicates_and_restore(
    library: Library, browser: MainWindow, tmp_path: Path,
) -> None:
    board = browser.boards
    canvas = board.canvas
    point = canvas.viewport().rect().center() + QPoint(40, -30)
    center = canvas.mapToScene(point)
    source = tmp_path / "参考图.png"
    with Image.new("RGB", (37, 71), "khaki") as image:
        image.save(source)
    original = source.read_bytes()
    assert send_drop(board, files(source), point)
    assert board.importing and not board.canvas.isEnabled()
    wait_for(lambda: loaded(board) and not browser._busy and browser.model.total == 4)
    piece, = canvas.ordered()
    assert piece.pos() == center and not piece.image.isNull()
    saved = save(board)
    assert send_drop(board, files(source), point)
    wait_for(lambda: browser.import_dialog is not None)
    assert browser.import_dialog.parent() is board
    browser.import_dialog.confirm.click()
    wait_for(lambda: loaded(board) and not browser._busy)
    assert len(canvas.pieces) == 2
    assert all(p.item.asset_id == saved.items[0].asset_id for p in canvas.ordered())
    assert AssetService(library).list_assets().total == 4
    browser.grid.setCurrentIndex(browser.model.index(0))
    assert browser._selected_ids() == (piece.item.asset_id,)
    browser._trash_action("move")
    assert not browser._busy and "先保存参考板" in browser.footer.message.text()
    save(board)
    browser._trash_action("move")
    wait_for(lambda: not browser._busy and browser.model.total == 3)
    assert all(p.item.status == "trashed" for p in canvas.ordered())
    assert send_drop(board, files(source), point)
    wait_for(lambda: browser.import_dialog is not None)
    assert browser.import_dialog.conflict.existing.deleted_at
    browser.import_dialog.confirm.click()
    wait_for(lambda: loaded(board) and not browser._busy and browser.model.total == 4)
    assert all(not p.image.isNull() for p in canvas.ordered())
    assert len(save(board).items) == 3
    assert source.read_bytes() == original


def test_reject_forged_remote_and_oversized_drops(
    browser: MainWindow, library: Library, tmp_path: Path,
) -> None:
    board = browser.boards
    point = board.canvas.viewport().rect().center()
    source = tmp_path / "案例 0.png"
    forged = files(source)
    forged.setData(ASSET_MIME, b"invalid")
    assert not send_drop(board, forged, point)
    assert not send_drop(board, forged, point, browser.grid)
    assert not send_drop(board, files(source), point, browser.grid)
    remote = files(source)
    remote.setUrls([*remote.urls(), QUrl("https://example.invalid/image.png")])
    assert not send_drop(board, remote, point)
    assert not send_drop(board, files(*[source] * (MAX_BOARD_ITEMS + 1)), point)
    assert not board.busy and not board.canvas.pieces
    assert send_drop(board, files(tmp_path), point)
    wait_for(lambda: not browser._busy)
    assert board.error.isVisible() and not board.canvas.pieces
    assert AssetService(library).list_assets().total == 3


def test_cancel_file_drop_and_library_switch_protect_unsaved_work(
    browser: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    board = browser.boards
    point = board.canvas.viewport().rect().center()
    fresh = tmp_path / "新图.png"
    with Image.new("RGB", (55, 33), "navy") as image:
        image.save(fresh)
    assert send_drop(board, files(fresh, tmp_path / "案例 1.png"), point)
    wait_for(lambda: browser.import_dialog is not None)
    board.cancel_import.click()
    wait_for(lambda: loaded(board) and not browser._busy and browser.model.total == 4)
    assert browser.import_dialog is None and len(board.canvas.pieces) == 1
    assert board._dirty and not board.cancel_import.isVisible()
    other = LibraryService().create(tmp_path / "新库")
    monkeypatch.setattr(board, "_confirm", lambda *args: False)
    browser.open_library(other.root)
    assert browser.model.library == library and browser.boards is board and board._dirty
    save(board)
    browser.open_library(other.root)
    wait_for(lambda: browser.model.library == other and not browser._busy)
    assert browser.boards is None and len(BoardService(library).list_boards()) == 1


def test_context_transforms_round_trip(browser: MainWindow, library: Library) -> None:
    board = browser.boards
    browser.grid.setCurrentIndex(browser.model.index(0))
    browser.asset_menu.board.trigger()
    wait_for(lambda: loaded(board))
    piece, = board.canvas.ordered()

    def trigger(name: str) -> None:
        board.canvas.customContextMenuRequested.emit(board.canvas.mapFromScene(piece.pos()))
        action = next(a for a in board.menu.actions() if a.text() == name)
        board.menu.hide()
        action.trigger()

    trigger("水平翻转")
    trigger("垂直翻转")
    trigger("右转 15°")
    assert piece.stretch_x == piece.stretch_y == -1 and piece.rotation() == 15
    saved = save(board)
    assert BoardService(library).get(saved.id) == saved
    trigger("重置变形与旋转")
    assert piece.stretch_x == piece.stretch_y == 1 and piece.rotation() == 0
    assert board._dirty


def test_empty_board_browse_and_resize_keep_drop_point(
    browser: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    board = browser.boards
    canvas = board.canvas
    source = tmp_path / "本地图片.png"
    with Image.new("RGB", (133, 66), "pink") as image:
        image.save(source)
    choices = iter(([], [str(source)] * (MAX_BOARD_ITEMS + 1), [str(source)]))
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: (next(choices), ""))
    assert board.browse.isVisible()
    board.browse.click()
    assert not board.busy and not board._dirty
    board.browse.click()
    assert not board.busy and not board.canvas.pieces and "500" in board.error.text()
    QApplication.processEvents()
    point = canvas.viewport().rect().center()
    center = canvas.mapToScene(point)
    board.browse.click()
    wait_for(lambda: loaded(board) and not browser._busy and browser.model.total == 4)
    assert not board.browse.isVisible() and board._dirty
    piece, = canvas.ordered()
    assert piece.pos() == center
    before = canvas.mapFromScene(piece.pos())
    board.resize(420, 340)
    QApplication.processEvents()
    assert canvas.mapFromScene(piece.pos()) == before
    assert len(save(board).items) == 1
