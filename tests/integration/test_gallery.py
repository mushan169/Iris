"""Aspect-aware thumbnail rows and real Qt geometry, using synthetic images."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.services import ImportService, LibraryService
from iris.ui.asset_model import AssetModel
from iris.ui.gallery_layout import CAPTION, GAP, gallery_sizes
from iris.ui.grid import AssetGrid
from iris.ui.style import STYLE


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll, timeout = QTimer(), QTimer()
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    poll.start(10)
    timeout.start(8000)
    loop.exec()
    poll.stop()
    timeout.stop()
    assert ready()


@pytest.fixture
def gallery(tmp_path: Path) -> Iterator[AssetGrid]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "展览.irislib")
    importer = ImportService(library)
    assets = []
    for i, size in enumerate(((200, 100), (100, 200), (120, 120), (160, 120), (80, 120), (150, 100))):
        path = tmp_path / f"习作第 {i + 1} 张.png"
        with Image.new("RGB", size, (175, 53 + i, 143)) as image:
            image.save(path)
        assets.append(importer.import_file(path).operation.asset)
    model = AssetModel()
    grid = AssetGrid(model)
    grid.setStyleSheet(STYLE)
    grid.resize(626, 485)
    model.load(library, ranking=tuple((asset, 1 - i / 100) for i, asset in enumerate(assets * 15)))
    grid.show()
    try:
        wait_for(lambda: 2 in model._cache)
        yield grid
    finally:
        grid.close()
        model.tasks.pool.waitForDone(5000)
        grid.deleteLater()
        model.deleteLater()
        app.processEvents()


def test_gallery_justifies_rows_without_enlarging_a_lone_last_image() -> None:
    sizes = gallery_sizes([(2000, 1000), (500, 1000), (500, 500), (500, 900)], 600, 160)
    wide, tall, square, last = sizes
    assert wide.width() > square.width() > tall.width()
    assert wide.height() == square.height() == tall.height()
    assert sum(item.width() for item in sizes[:3]) == 600
    assert last.height() == 160 + CAPTION + GAP
    assert last.width() == round(160 * 5 / 9) + GAP
    for cell, ratio in zip(sizes[:3], (2, 0.5, 1)):
        assert cell.width() - GAP == pytest.approx((cell.height() - GAP - CAPTION) * ratio, abs=2)


@pytest.mark.parametrize("width", [254, 539, 875, 1712])
def test_rows_fit_even_with_panoramas_and_long_strips(width: int) -> None:
    dimensions = [(1, 900), (2400, 1), (1, 1), (11, 30), (36, 19), (4, 5)] * 8
    sizes = gallery_sizes(dimensions, width, 188)
    assert len(sizes) == len(dimensions)
    used = 0
    for cell in sizes:
        assert GAP < cell.width() <= width and CAPTION + GAP < cell.height() <= 330
        if used == width:
            used = 0
        used += cell.width()
        assert used <= width


def test_visible_tiles_keep_ratio_hit_targets_and_keyboard_selection(gallery: AssetGrid) -> None:
    grid, model = gallery, gallery.model()
    first = [grid.visualRect(model.index(i)) for i in range(3)]
    assert first[0].top() == first[2].top()
    assert first[0].width() > first[2].width() > first[1].width()
    assert first[2].right() == grid.viewport().width() - 2
    assert model.index(1).data(AssetModel.SCORE_ROLE) == pytest.approx(0.99)
    assert model.rowCount() - 1 not in model._cache
    assert not grid.horizontalScrollBar().maximum()
    for i, box in enumerate(first):
        assert grid.indexAt(box.center()) == model.index(i)
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=first[1].center())
    QTest.keyClick(grid, Qt.Key.Key_Right)
    assert grid.currentIndex().row() == 2
    QTest.keyClick(grid, Qt.Key.Key_Down)
    assert grid.visualRect(grid.currentIndex()).top() > first[0].top()
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=first[0].center())
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                     first[2].center())
    assert {i.row() for i in grid.selectedIndexes()} == {0, 2}


def test_zoom_and_resize_preserve_browsing_position(gallery: AssetGrid) -> None:
    grid, model = gallery, gallery.model()
    selected = model.index(52)
    grid.setCurrentIndex(selected)
    grid.scrollTo(selected, grid.ScrollHint.PositionAtCenter)
    original = grid.visualRect(selected)
    grid.set_width(136)
    wait_for(lambda: grid.visualRect(selected).height() < original.height())
    assert grid.visualRect(selected).top() == original.top()
    grid.resize(850, grid.height())
    QApplication.processEvents()
    assert grid.visualRect(selected).top() == original.top()
    assert grid.selectedIndexes() == [selected]
    grid.clearSelection()
    row = grid.indexAt(QPoint(1, 1))
    grid.set_width(290)
    QApplication.processEvents()
    assert grid.viewport().rect().intersects(grid.visualRect(row))


def test_exif_quarter_turn_adjusts_layout_and_does_not_leak_across_loads(
    gallery: AssetGrid, tmp_path: Path,
) -> None:
    model = gallery.model()
    library = model.library
    path = tmp_path / "竖拍.jpg"
    with Image.new("RGB", (360, 180), "teal") as image:
        exif = Image.Exif()
        exif[274] = 6
        image.save(path, exif=exif)
    turned = ImportService(library).import_file(path).operation.asset
    plain = model.asset(0)
    model.load(library, ranking=((turned, 0.8), (plain, 0.6)))
    wait_for(lambda: model.display_size(0) == (180, 360))
    assert gallery.visualRect(model.index(0)).width() < gallery.visualRect(model.index(1)).width()
    gallery.set_width(310)
    assert model.display_size(0) == (180, 360)
    model.load(library, ranking=((plain, 0.9),))
    assert model.display_size(0) == (200, 100)
    wait_for(lambda: 0 in model._cache)
    assert gallery.visualRect(model.index(0)).width() > gallery.visualRect(model.index(0)).height()
