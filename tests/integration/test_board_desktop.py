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
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from iris.domain.library import Library, LibraryError
from iris.services import AssetService, ImageService, ImportService, LibraryService, Raster, TrashService
from iris.services.boards import MAX_BOARD_ITEMS, Board, BoardService
from iris.ui.boards import BoardDialog
from iris.ui.main_window import MainWindow
from iris.ui.style import STYLE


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
    parent = QWidget()
    parent.setStyleSheet(STYLE)
    dialog = BoardDialog(parent, library, selected)
    dialog.resize(840, 520)
    dialog.open()
    wait_for(lambda: not dialog.busy and dialog.board is not None)
    try:
        yield dialog
    finally:
        if dialog.isVisible():
            # Failed assertions should never leave a modal prompt waiting in CI.
            dialog._dirty = False
            dialog.reject()
            wait_for(lambda: not dialog.isVisible())
        parent.deleteLater()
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
        assert dialog is not None and window._busy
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
