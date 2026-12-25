"""Region placements in the standalone reference board and their live source state."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID, uuid4

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.domain.library import Library
from iris.services import Board, BoardService, ImageRegion, ImageService, ImportService, LibraryService, Raster
from iris.ui import boards
from iris.ui.board_canvas import BoardCanvas
from iris.ui.boards import BoardDialog

RED = ImageRegion(0, 0, 151, 80)
BLUE = ImageRegion(151, 0, 211, 80)


def wait_for(check: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll, timeout = QTimer(loop), QTimer(loop, singleShot=True)
    poll.timeout.connect(lambda: loop.quit() if check() else None)
    timeout.timeout.connect(loop.quit)
    poll.start(10)
    timeout.start(5000)
    loop.exec()
    poll.stop()
    timeout.stop()
    assert check()


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Library, UUID]:
    library = LibraryService().create(tmp_path / "局部.irislib")
    path = tmp_path / "衣袖.png"
    with Image.new("RGB", (211, 80), "red") as image:
        image.paste("blue", (151, 0, 211, 80))
        exif = Image.Exif()
        exif[274] = 6
        with image.transpose(Image.Transpose.ROTATE_90) as stored:
            stored.save(path, exif=exif)
    return library, ImportService(library).import_file(path).operation.asset.id


@contextmanager
def editor(library: Library, initial: tuple[UUID, ImageRegion] | None = None) -> Iterator[BoardDialog]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    dialog = BoardDialog(library, (initial[0],) if initial else (), initial_region=initial)
    dialog.resize(840, 520)
    dialog.show()
    try:
        wait_for(lambda: not dialog.busy and dialog.board is not None)
        yield dialog
    finally:
        dialog.menu.hide()
        dialog._dirty = False
        dialog.reject()
        wait_for(lambda: not dialog.isVisible())
        dialog.deleteLater()
        app.processEvents()


def review_action(dialog: BoardDialog) -> QAction:
    canvas = dialog.canvas
    canvas.customContextMenuRequested.emit(canvas.mapFromScene(canvas.ordered()[0].pos()))
    action = next(item for item in dialog.menu.actions() if item.text() == "回看原图选区")
    dialog.menu.hide()
    return action


def double_click(canvas: BoardCanvas, index: int) -> None:
    pos = canvas.mapFromScene(canvas.ordered()[index].pos())
    # mouseDClick sends a button-down event and leaves the global Qt mouse state pressed.
    QTest.mouseDClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert not QApplication.mouseButtons()


def test_region_draft_append_transform_review_and_reopen(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    service = BoardService(library)
    old = service.save(Board(uuid4(), "另一块板", 0, ()))
    with editor(library, (key, RED)) as dialog:
        canvas = dialog.canvas
        assert dialog.board.revision == 0 and dialog._dirty and dialog.new_assets() == {key}
        first, = canvas.ordered()
        assert first.item.region == RED and first.isSelected()
        assert service.list_boards()[0].id == old.id
        view = canvas.viewportTransform()
        assert dialog.place_region(key, BLUE)
        first, second = canvas.ordered()
        assert first.pos() != second.pos() and second.isSelected() and not first.isSelected()
        assert view == canvas.viewportTransform()
        wait_for(lambda: not first.loading and not second.loading)
        for piece, color in ((first, "#ff0000"), (second, "#0000ff")):
            assert canvas.viewport().rect().contains(canvas.mapFromScene(piece.pos()))
            assert piece.image.toImage().pixelColor(0, 0).name() == color
            assert "双击" in piece.toolTip()
        canvas.flip_selected(True)
        canvas.rotate_pieces(30)
        canvas.resize_pieces(1.2)
        dialog.save.click()
        wait_for(lambda: not dialog.busy)
        assert not dialog._dirty and not dialog.new_assets()
        saved = dialog.board
        assert saved.items == (first.snapshot(), second.snapshot())
        assert (first.stretch_x, first.rotation()) == (1, 0)
        assert (second.stretch_x, second.rotation()) == (-1, 30)
    with editor(library) as dialog:
        assert dialog.board == saved
        canvas = dialog.canvas
        wait_for(lambda: all(not p.loading for p in canvas.ordered()))
        reviewed = []
        dialog.region_requested.connect(reviewed.append)
        review_action(dialog).trigger()
        double_click(canvas, 1)
        assert reviewed == list(saved.items)
        assert not dialog._dirty and service.get(old.id) == old


def test_live_placeholders_keep_crop_geometry_and_ignore_old_actions(sample: tuple[Library, UUID]) -> None:
    library, key = sample
    with editor(library, (key, RED)) as dialog:
        canvas = dialog.canvas
        piece, = canvas.ordered()
        wait_for(lambda: not piece.loading)
        piece.set_stretch(-1.2, 0.5)
        rect = piece.image_rect()
        assert rect.width() / rect.height() == pytest.approx(151 * 1.2 / (80 * 0.5))
        reviewed = []
        dialog.region_requested.connect(reviewed.append)
        stale = review_action(dialog)
        canvas.update_assets((key,), "trashed")
        stale.trigger()
        assert not reviewed and not review_action(dialog).isEnabled()
        assert piece.image_rect() == rect and piece.item.region == RED
        canvas.update_assets((key,), "active")
        wait_for(lambda: not piece.loading)
        assert piece.image_rect() == rect and piece.image.toImage().pixelColor(0, 0).name() == "#ff0000"
        assert review_action(dialog).isEnabled()
        canvas.update_assets((key,), "missing")
        assert not review_action(dialog).isEnabled()
        double_click(canvas, 0)
        assert not reviewed and piece.item.asset_id is None and piece.item.region == RED
        canvas.load((piece.snapshot(),))
        assert canvas.ordered()[0].image_rect() == rect


def test_region_worker_and_failed_additions_do_not_replace_the_layout(
    sample: tuple[Library, UUID], monkeypatch: pytest.MonkeyPatch,
) -> None:
    library, key = sample
    started, release = Event(), Event()
    owner = get_ident()

    def delayed(self: ImageService, asset_id: UUID, region: ImageRegion, size: str) -> Raster:
        assert get_ident() != owner and (asset_id, region, size) == (key, RED, "medium")
        started.set()
        assert release.wait(5)
        return Raster(1, 1, bytes.fromhex("ff0000ff"))

    monkeypatch.setattr(ImageService, "region_thumbnail", delayed)
    with editor(library, (key, RED)) as dialog:
        canvas = dialog.canvas
        piece, = canvas.ordered()
        try:
            wait_for(started.is_set)
            dialog.set_browser_busy(True)
            assert not dialog.place_region(key, BLUE)
            dialog.set_browser_busy(False)
            monkeypatch.setattr(boards, "MAX_BOARD_ITEMS", 1)
            assert not dialog.place_region(key, BLUE)
            assert dialog.error.isVisible() and "最多" in dialog.error.text()
            assert canvas.ordered() == [piece]
            canvas.update_assets((key,), "missing")
        finally:
            release.set()
        assert canvas.tasks.pool.waitForDone(5000)
        QApplication.processEvents()
        assert piece.image.isNull() and piece.item.region == RED and piece.item.asset_id is None
