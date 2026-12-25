"""Follow an upright selection from the browser to the board and back to its original."""

from collections.abc import Iterator
from pathlib import Path
from threading import Event, get_ident
from unittest.mock import Mock
from uuid import UUID

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QRectF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.services import (
    AssetQuery, AssetService, ImageRegion, ImageService, LibraryService, Raster, RegionQuery, TrashService,
)
from iris.services.boards import BoardService
from iris.ui.boards import BoardDialog
from iris.ui.main_window import MainWindow
from test_board_desktop import loaded, save
from test_preview_region import drag, search, wait_for, window

SLEEVE = ImageRegion(240, 140, 300, 180)
BLUE = ImageRegion(320, 200, 380, 240)
LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def browser(window: MainWindow) -> Iterator[MainWindow]:
    """Reuse the EXIF-rotated sleeve from the selection and search tests."""
    try:
        yield window
    finally:
        if window.board_source is not None:
            window.board_source.reject()
            wait_for(lambda: window.board_source is None)
        if window.boards is not None:
            # Never leave an unsaved layout prompt waiting after a failed assertion.
            window.boards._dirty = False
            window.boards.reject()
            wait_for(lambda: window.boards is None)


def place(window: MainWindow, region: ImageRegion) -> BoardDialog:
    view = window.preview
    drag(view, (region.right, region.bottom), (region.left, region.top))
    wait_for(view.region_bar.board.isEnabled)
    assert view._region == region
    QTest.mouseClick(view.region_bar.board, LEFT)
    board = window.boards
    assert board is not None
    wait_for(lambda: board.board is not None and loaded(board))
    assert board._dirty and view._region == region and view.isVisible()
    assert not window.search.ai.isChecked()
    return board


def search_sleeve(browser: MainWindow) -> RegionQuery:
    request = RegionQuery(browser.model.asset(0).id, SLEEVE)
    drag(browser.preview, (SLEEVE.left, SLEEVE.top), (SLEEVE.right, SLEEVE.bottom))
    wait_for(browser.preview.region_bar.search.isEnabled)
    browser.preview.region_bar.search.click()
    wait_for(lambda: browser.model.ranked and browser.ai.region_board.isVisible())
    assert browser.ai.source == request and browser.ai.region_board.isEnabled()
    return request


def test_place_original_crop_despite_selected_search_hit(browser: MainWindow, search: Mock) -> None:
    request = search_sleeve(browser)
    browser.resize(840, 520)
    QApplication.processEvents()
    ai = browser.ai
    button = ai.region_board
    assert browser.width() == 840 and ai.rect().contains(button.geometry())
    assert button.width() >= button.sizeHint().width() and "衣袖.png" in button.toolTip()
    assert browser.grid.isVisible() and browser.model.rowCount() == 1
    browser.grid.setCurrentIndex(browser.model.index(0))
    assert ai.selected.id != request.asset_id
    QTest.mouseClick(button, LEFT)
    board = browser.boards
    wait_for(lambda: board.board is not None and loaded(board))
    sleeve, = board.canvas.ordered()
    assert sleeve.item.asset_id == request.asset_id and sleeve.item.region == SLEEVE
    assert sleeve.image.toImage().pixelColor(20, 15).name() == "#ff0000"
    assert ai.source == request and browser.model.ranked and search.call_count == 1
    ai.clear.click()
    wait_for(lambda: not browser.model.ranked and browser.model.total == 2)
    assert button.isHidden() and ai.source is None
    assert save(board).items == (sleeve.snapshot(),)


def test_place_crop_after_empty_search_into_open_board_then_switch_library(
    browser: MainWindow, search: Mock, tmp_path: Path,
) -> None:
    board = place(browser, BLUE)
    first, = board.canvas.ordered()
    before = first.snapshot()
    search.return_value = ()
    request = search_sleeve(browser)
    assert browser.empty.isVisible() and not browser.model.total
    QTest.mouseClick(browser.ai.region_board, LEFT)
    assert browser.boards is board
    wait_for(lambda: loaded(board))
    saved = save(board)
    assert saved.items[0] == before
    assert [item.region for item in saved.items] == [BLUE, SLEEVE]
    assert saved.items[1].asset_id == request.asset_id
    other = LibraryService().create(tmp_path / "新库")
    browser.open_library(other.root)
    wait_for(lambda: browser.model.library == other and not browser._busy)
    browser.search.ai.click()
    wait_for(browser.ai.isVisible)
    assert browser.ai.source is None and browser.ai.region_board.isHidden()
    assert browser.boards is None and not BoardService(other).list_boards()


def test_same_original_two_regions_save_reopen_and_trace_outside_filter(browser: MainWindow) -> None:
    library = browser.model.library
    source = browser.model.asset(0)
    original = library.root / source.image.relative_path
    before = original.read_bytes()
    canvas = browser.preview.canvas
    canvas.zoom(3 * canvas.devicePixelRatioF())
    canvas.centerOn(275, 165)
    board = place(browser, SLEEVE)
    sleeve, = board.canvas.ordered()
    assert board.board.revision == 0 and not BoardService(library).list_boards()
    assert sleeve.item.asset_id == source.id and sleeve.item.region == SLEEVE
    assert sleeve.image.toImage().pixelColor(20, 15).name() == "#ff0000"
    sleeve.setPos(-160, 0)
    sleeve.setRotation(15)
    sleeve.set_stretch(-1.2, .8)
    snapshot = sleeve.snapshot()
    canvas.fit()
    assert place(browser, BLUE) is board
    first, second = board.canvas.ordered()
    assert first.snapshot() == snapshot
    second.setPos(160, 0)
    saved = save(board)
    assert [item.region for item in saved.items] == [SLEEVE, BLUE]
    assert saved.items[0].id != saved.items[1].id
    assert all(item.asset_id == source.id for item in saved.items)
    board.reject()
    wait_for(lambda: browser.boards is None)

    browser.preview.back.click()
    browser.search.text.setText("背景")
    wait_for(lambda: browser.model.rowCount() == 1 and browser.model.query == AssetQuery(text="背景"))
    assert browser.model.asset(0).id != source.id
    browser.grid.clearSelection()
    browser.folders.boards.click()
    reopened = browser.boards
    wait_for(lambda: loaded(reopened) and reopened.board == saved)
    layout = reopened.canvas.viewportTransform()
    for piece, region, color in zip(
        reopened.canvas.ordered(), (SLEEVE, BLUE), ("#ff0000", "#0000ff"), strict=True,
    ):
        assert piece.image.toImage().pixelColor(20, 15).name() == color
        pos = reopened.canvas.mapFromScene(piece.pos())
        QTest.mouseDClick(reopened.canvas.viewport(), LEFT, pos=pos)
        QTest.mouseRelease(reopened.canvas.viewport(), LEFT, pos=pos)
        wait_for(lambda: browser.board_source is not None and browser.board_source.focus_region.isEnabled())
        dialog = browser.board_source
        view = dialog.preview
        assert view.canvas.sceneRect() == QRectF(0, 0, 400, 260)
        assert not view.region_bar.isVisible() and not view.region_button.isVisible()
        box = QRectF(region.left, region.top, region.right - region.left, region.bottom - region.top)
        assert view.canvas._box == box
        view.fit.click()
        scale = view.canvas.pixel_scale()
        dialog.focus_region.click()
        assert view.canvas.pixel_scale() > scale
        assert view.canvas.viewport().rect().contains(view.canvas.mapFromScene(box.center()))
        assert view.canvas._box == box
        view.back.click()
        wait_for(lambda: browser.board_source is None)
        assert browser.grid.isVisible() and browser.model.query == AssetQuery(text="背景")
        assert not browser.grid.selectedIndexes() and browser.model.total == 1
        assert not reopened._dirty and reopened.canvas.viewportTransform() == layout
        assert tuple(p.snapshot() for p in reopened.canvas.ordered()) == saved.items
    assert AssetService(library).list_assets().total == 2 and original.read_bytes() == before


def test_narrow_toolbar_only_adds_valid_visible_selection_to_open_board(browser: MainWindow) -> None:
    browser.folders.boards.click()
    board = browser.boards
    wait_for(lambda: loaded(board) and board.board is not None)
    whole, = board.canvas.ordered()
    assert whole.item.region is None
    browser.resize(840, 520)
    QApplication.processEvents()
    view, bar = browser.preview, browser.preview.region_bar
    assert not bar.board.isEnabled()
    drag(view, (60, 40), (-10, -10))
    wait_for(lambda: "没有可见像素" in bar.status.text())
    assert not bar.board.isEnabled()
    bar.reset.click()
    drag(view, (-5, -5), (410, 265))
    wait_for(lambda: len(bar.palette) == 5)
    assert browser.width() == 840 and bar.board.isVisible() and bar.board.isEnabled()
    for control in (bar.board, bar.search, bar.reset, *bar.swatches):
        assert bar.rect().contains(control.geometry()) and control.width() >= control.sizeHint().width()
    QTest.mouseClick(bar.board, LEFT)
    wait_for(lambda: loaded(board))
    assert browser.boards is board and board.canvas.ordered()[0] is whole
    assert [item.region for item in save(board).items] == [None, ImageRegion(0, 0, 400, 260)]
    bar.reset.click()
    assert not bar.board.isEnabled()


def test_unsaved_region_protects_source_then_follows_trash_and_restore(browser: MainWindow) -> None:
    board = place(browser, SLEEVE)
    browser.preview.back.click()
    panel = browser.folders
    panel.move_to_trash.click()
    assert not browser._busy and "先保存参考板" in browser.footer.message.text()
    saved = save(board)
    piece, = board.canvas.ordered()
    panel.move_to_trash.click()
    wait_for(lambda: not browser._busy and browser.model.total == 1 and piece.item.status == "trashed")
    assert piece.item.region == SLEEVE and piece.image.isNull()
    board.canvas.request_region(piece.item.id)
    assert browser.board_source is None
    panel.trash.click()
    wait_for(lambda: browser.model.trashed and browser.model.rowCount() == 1)
    browser.grid.setCurrentIndex(browser.model.index(0))
    panel.restore.click()
    wait_for(lambda: not browser._busy and piece.item.status == "active" and not piece.loading)
    assert piece.snapshot() == saved.items[0] and not board._dirty
    assert piece.image.toImage().pixelColor(20, 15).name() == "#ff0000"


def test_source_hidden_since_board_loaded_does_not_reveal_cached_pixels(browser: MainWindow) -> None:
    board = place(browser, SLEEVE)
    saved = save(board)
    piece, = board.canvas.ordered()
    # Simulate the same library being edited outside this window.
    TrashService(browser.model.library).move_to_trash([piece.item.asset_id])
    board.canvas.request_region(piece.item.id)
    viewer = browser.board_source
    wait_for(lambda: "不可用" in viewer.message.text())
    assert not viewer.preview.isVisible() and not viewer.focus_region.isEnabled()
    assert not viewer.preview.canvas.scene().items()
    QTest.keyClick(viewer, Qt.Key.Key_Escape)
    wait_for(lambda: browser.board_source is None)
    assert board.board == saved and not board._dirty


@pytest.mark.parametrize("action", ["back", "switch", "close_then_switch"])
def test_dismiss_source_during_worker_decode(
    browser: MainWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, action: str,
) -> None:
    board = place(browser, SLEEVE)
    assert place(browser, BLUE) is board
    first, second = board.canvas.ordered()
    library = browser.model.library
    if action != "back":
        saved = save(board)
        other = LibraryService().create(tmp_path / "新库")
    started, release, finished = Event(), Event(), Event()
    gui = get_ident()
    read = ImageService.preview

    def slow(self: ImageService, asset_id: UUID) -> Raster:
        assert get_ident() != gui
        started.set()
        assert release.wait(10)
        image = read(self, asset_id)
        finished.set()
        return image

    monkeypatch.setattr(ImageService, "preview", slow)
    try:
        board.region_requested.emit(first.item)
        wait_for(started.is_set)
        dialog = browser.board_source
        if action in ("back", "close_then_switch"):
            dialog.preview.back.click()
        if action == "close_then_switch":
            board.reject()
            # Qt must retain the hidden parent while its child still owns an active pool.
            assert browser.boards is board and not board.isVisible()
        if action != "back":
            browser.open_library(other.root)
        assert not dialog.isVisible() and browser.model.library == library
    finally:
        release.set()
    wait_for(lambda: finished.is_set() and browser.board_source is None)
    if action != "back":
        wait_for(lambda: browser.model.library == other and not browser._busy)
        assert browser.boards is None and browser.board_source is None
        assert browser.preview._region is None and not browser.preview.isVisible()
        assert not browser.model.rowCount() and not BoardService(other).list_boards()
        assert BoardService(library).get(saved.id) == saved
        return
    assert browser.preview._region == BLUE and browser.preview.region_bar.board.isEnabled()
    assert browser.boards is board and board._dirty
    board.region_requested.emit(second.item)
    wait_for(lambda: browser.board_source is not None and browser.board_source.focus_region.isEnabled())
    assert browser.board_source.preview.canvas._box == QRectF(320, 200, 60, 40)
