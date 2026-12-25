"""M7-07 studies belong to the selected placement and never become board content."""

from collections.abc import Iterator
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID, uuid4

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QAction, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.services import (
    Board, BoardItem, BoardService, ImageRegion, ImageService, ImportService, LibraryService,
    LightnessMode, LightnessResult,
)
from iris.ui.board_canvas import Piece
from iris.ui.boards import BoardDialog
from test_board_desktop import editor, loaded, save, wait_for


@pytest.fixture
def board(tmp_path: Path) -> Iterator[BoardDialog]:
    library = LibraryService().create(tmp_path / "明度.irislib")
    path = tmp_path / "蓝红.png"
    with Image.new("RGB", (180, 90), "#00ff00") as image:
        image.paste("blue", (90, 0, 135, 90))
        image.paste("red", (135, 0, 180, 90))
        image.save(path)
    key = ImportService(library).import_file(path).operation.asset.id
    whole = BoardItem(uuid4(), key, -240, 0, 1, 0, 0)
    detail = BoardItem(uuid4(), key, 160, 0, 1, 30, 1, stretch_x=-1.3, stretch_y=.7,
                       region=ImageRegion(90, 0, 180, 90))
    BoardService(library).save(Board(uuid4(), "两种视角", 0, (whole, detail)))
    with editor(library) as dialog:
        wait_for(lambda: loaded(dialog))
        yield dialog


def action(board: BoardDialog, piece: Piece) -> QAction:
    canvas = board.canvas
    canvas.customContextMenuRequested.emit(canvas.mapFromScene(piece.pos()))
    board.menu.hide()
    return next(item for item in board.menu.actions() if item.text().startswith("明度分析"))


def render(piece: Piece) -> QImage:
    """Render one scene unit per pixel, independent of the screen and floating tools."""
    image = QImage(400, 400, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    source = QRectF(image.rect())
    source.moveCenter(piece.pos())
    with QPainter(image) as painter:
        piece.scene().render(painter, QRectF(image.rect()), source)
    return image


def test_rotated_detail_grid_modes_and_exit_preserve_view(board: BoardDialog) -> None:
    canvas, panel = board.canvas, board.analysis
    whole, detail = canvas.ordered()
    original = board.board
    view = canvas.viewportTransform()
    detail.setSelected(True)
    baseline, neighbour = render(detail), render(whole)
    action(board, detail).trigger()
    wait_for(lambda: panel.stats is not None)
    stats = panel.stats
    assert stats.areas == (.5, .5, 0) and stats.grid[0] < stats.grid[2]
    assert panel.modes["gray"].isChecked()

    def at(x: float, y: float) -> QPoint:
        # Local fractions about the centre before the horizontal flip and rotation.
        rect = detail.image_rect()
        offset = detail.mapToScene(-x * rect.width(), y * rect.height()) - detail.pos()
        return (QPointF(200, 200) + offset).toPoint()

    for mode, gray in (("gray", 76), ("three", 0), ("five", 59)):
        if mode != "gray":
            panel.modes[mode].click()
        wait_for(lambda: not panel.image.isNull() and panel.image.toImage().pixelColor(0, 0).red() == gray)
        assert render(detail).pixelColor(at(-.25, 0)).getRgb() == (gray, gray, gray, 255)
        assert panel.stats == stats
    board.bar.opacity.setValue(48)
    assert board.windowOpacity() == pytest.approx(.48, abs=.01)
    assert panel.stats == stats

    if panel.grid:
        panel.grid_button.click()
    plain = render(detail)
    panel.grid_button.click()
    overlay = render(detail)
    for x, y in ((-1 / 6, .25), (1 / 6, .25), (.25, -1 / 6), (.25, 1 / 6)):
        p = at(x, y)
        box = p.x() - 3, p.y() - 3, 7, 7
        assert overlay.copy(*box) != plain.copy(*box)
    assert render(whole) == neighbour and panel.stats == stats
    panel.modes["original"].click()
    panel.grid_button.click()
    assert render(detail) == baseline
    panel.close_button.click()
    assert panel.isHidden() and not detail.grid and detail.lightness.isNull()
    assert detail.isSelected() and canvas.viewportTransform() == view
    assert not board._dirty and board.service.get(original.id) == original
    assert tuple(p.snapshot() for p in canvas.ordered()) == original.items


def test_whole_in_narrow_window_and_saving_edits_during_analysis(board: BoardDialog) -> None:
    canvas, panel = board.canvas, board.analysis
    whole, detail = canvas.ordered()
    whole.setSelected(True)
    canvas.setFocus()
    QTest.keyClick(canvas, Qt.Key.Key_L)
    wait_for(lambda: panel.stats is not None)
    assert panel.stats.areas == (.25, .25, .5)
    # The controls must stay fixed even when the viewport scrolls under them.
    original = panel.geometry()
    canvas.centerOn(whole.pos())
    assert panel.geometry() == original
    for tools, width, height in ((True, 820, 460), (False, 320, 220)):
        board._set_panels(tools)
        board.resize(width, height)
        canvas.fit()
        QApplication.processEvents()
        assert canvas.rect().contains(panel.geometry())
        assert abs(panel.geometry().center().x() - canvas.rect().center().x()) <= 1
        assert panel.geometry().center().y() > canvas.rect().center().y()
    for button in (*panel.modes.values(), panel.grid_button, panel.fold, panel.close_button):
        assert button.isVisible() and panel.rect().contains(button.rect().translated(button.mapTo(panel, QPoint())))
    panel.fold.click()
    assert not panel.matrix.isVisible() and panel.modes["gray"].isVisible()
    canvas.rotate_pieces(15)
    canvas.flip_selected(False)
    whole.setPos(-200, 10)
    before = whole.snapshot()
    assert save(board).items == (before, detail.snapshot())
    assert panel.isVisible() and not whole.lightness.isNull()
    canvas.setFocus()
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert board.isVisible() and panel.isHidden() and whole.lightness.isNull()
    assert not board._dirty and whole.snapshot() == before


def test_switch_placement_of_same_source_clears_grid_and_analysis(board: BoardDialog) -> None:
    whole, detail = board.canvas.ordered()
    panel = board.analysis
    action(board, detail).trigger()
    wait_for(lambda: panel.stats is not None)
    panel.grid_button.click()
    assert detail.grid
    next_action = action(board, whole)
    assert panel.isHidden() and panel.stats is None and not next_action.isChecked()
    assert not detail.grid and detail.lightness.isNull()
    next_action.trigger()
    wait_for(lambda: panel.stats is not None)
    assert panel.stats.areas == (.25, .25, .5) and not whole.grid
    board.canvas.scene().clearSelection()
    assert panel.isHidden() and whole.lightness.isNull() and not board._dirty


@pytest.mark.parametrize("change", ["multi", "remove", "trash", "new", "close"])
def test_cancel_inflight_and_ignore_late_result(
    board: BoardDialog, change: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, release = Event(), Event()
    owner = get_ident()
    real = ImageService.lightness
    tokens: list[Event] = []

    def delayed(
        service: ImageService, key: UUID, mode: LightnessMode = "gray", *,
        region: ImageRegion | None = None, cancel: Event | None = None,
    ) -> LightnessResult:
        assert get_ident() != owner and cancel is not None
        result = real(service, key, mode, region=region)
        tokens.append(cancel)
        started.set()
        assert release.wait(5)
        return result  # Simulate a result already completed at cancellation.

    monkeypatch.setattr(ImageService, "lightness", delayed)
    panel = board.analysis
    whole, detail = board.canvas.ordered()
    action(board, detail).trigger()
    try:
        wait_for(started.is_set)
        if change == "multi":
            whole.setSelected(True)
            assert not action(board, whole).isEnabled()
        elif change == "remove":
            board.remove.click()
        elif change == "trash":
            board.canvas.update_assets((detail.item.asset_id,), "trashed")
            assert not action(board, detail).isEnabled()
        elif change == "new":
            board.new.click()
        else:
            board.bar.close_button.click()
            assert board.isVisible() and not board.isEnabled()
        assert tokens[0].is_set() and panel.isHidden()
    finally:
        release.set()
    assert panel.tasks.pool.waitForDone(5000)
    QApplication.processEvents()
    assert panel.stats is None and panel.image.isNull()
    if change == "close":
        wait_for(lambda: not board.isVisible())
    else:
        assert all(p.lightness.isNull() and not p.grid for p in board.canvas.ordered())
