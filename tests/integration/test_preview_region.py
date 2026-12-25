"""Exercise temporary palettes and offline region queries through the browser viewport."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident
from unittest.mock import Mock
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QPointF, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QGraphicsView

from iris.domain.assets import InvalidImageError
from iris.domain.library import LibraryError
from iris.services import (
    AssetQuery, ColorSwatch, EmbeddingProgress, FolderService, ImageRegion, ImportService,
    LibraryService, PaletteService, RegionQuery, SearchHit,
)
from iris.services.ai import AISession, AISettings
from iris.ui import preview_region
from iris.ui.main_window import MainWindow
from iris.ui.preview import Preview


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll, timeout = QTimer(), QTimer()
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    poll.start(10)
    timeout.start(10000)
    loop.exec()
    poll.stop()
    timeout.stop()
    assert ready()


@pytest.fixture
def window(tmp_path: Path) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "临时库")
    importer = ImportService(library)
    path = tmp_path / "背景.png"
    with Image.new("RGB", (400, 260), "white") as image:
        image.save(path)
    importer.import_file(path)
    path = tmp_path / "衣袖.png"
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGBA", (400, 260), "blue") as upright:
        upright.paste("red", (240, 140, 300, 180))
        upright.paste("#00000000", (0, 0, 60, 40))
        upright.paste("green", (60, 0, 100, 40))
        upright.paste("white", (100, 0, 140, 40))
        upright.paste("orange", (140, 0, 180, 40))
        with upright.transpose(Image.Transpose.ROTATE_90) as stored:
            stored.save(path, exif=exif)
    importer.import_file(path)
    browser = MainWindow()
    browser.show()
    try:
        browser.open_library(library.root)
        wait_for(lambda: browser.model.rowCount() == 2)
        browser.preview.show_row(0)
        wait_for(browser.preview.actual.isEnabled)
        assert browser.preview.title.text() == "衣袖.png"
        browser.preview.region_button.click()
        wait_for(browser.preview.region_bar.isVisible)
        yield browser
    finally:
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


def drag(view: Preview, start: tuple[int, int], end: tuple[int, int]) -> None:
    canvas = view.canvas
    viewport = canvas.viewport()
    a, b = (canvas.mapFromScene(QPointF(*xy)) for xy in (start, end))
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=a)
    QTest.mouseMove(viewport, b)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=b)


def test_oriented_zoom_pan_move_resize_and_exit(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    view = window.preview
    canvas, bar = view.canvas, view.region_bar
    assert canvas.sceneRect().getCoords() == (0, 0, 400, 260)
    canvas.zoom(3 * canvas.devicePixelRatioF())
    canvas.centerOn(275, 165)
    wait_for(view.map_view.isVisible)
    assert canvas.horizontalScrollBar().value() > 0
    drag(view, (300, 180), (240, 140))
    wait_for(lambda: len(bar.palette) == 1)
    assert view._region == ImageRegion(240, 140, 300, 180)
    assert bar.palette[0].hex == "#FF0000" and "60 × 40" in bar.status.text()
    assert len(canvas.scene().items()) == 1 and view.map_view.isVisible()
    wait_for(lambda: bool(window.search.colors.palette))
    assert window.search.colors.palette[0].hex == "#0000FF"
    clipboard = Mock()
    with monkeypatch.context() as patch:
        patch.setattr(preview_region, "QApplication", clipboard)
        bar.swatches[0].click()
        clipboard.clipboard().setText.assert_called_once_with("#FF0000")
    canvas.fit()
    QApplication.processEvents()
    assert view._region == ImageRegion(240, 140, 300, 180)
    drag(view, (300, 180), (320, 180))
    wait_for(lambda: len(bar.palette) == 2)
    assert [(c.hex, c.weight) for c in bar.palette] == [("#FF0000", .75), ("#0000FF", .25)]
    drag(view, (260, 160), (360, 220))
    wait_for(lambda: len(bar.palette) == 1)
    assert view._region == ImageRegion(320, 200, 400, 240)
    assert bar.palette[0].hex == "#0000FF"
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert view.isVisible() and not bar.isVisible() and not bar.palette
    assert canvas.dragMode() == QGraphicsView.DragMode.ScrollHandDrag
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert window.grid.isVisible() and window.grid.currentIndex().row() == 0


def test_transparent_empty_outside_and_five_colors_at_minimum_size(window: MainWindow) -> None:
    window.resize(840, 520)
    QApplication.processEvents()
    view, bar = window.preview, window.preview.region_bar
    drag(view, (20, 10), (20, 35))
    assert view._region is None and not bar.reset.isEnabled()
    assert not bar.search.isEnabled()
    drag(view, (60, 40), (-10, -10))
    wait_for(lambda: "没有可见像素" in bar.status.text())
    assert view._region == ImageRegion(0, 0, 60, 40) and not bar.palette
    assert not bar.search.isEnabled() and not window.search.ai.isChecked()
    bar.reset.click()
    assert view._region is None and not bar.reset.isEnabled()
    drag(view, (-5, -5), (410, 265))
    wait_for(lambda: len(bar.palette) == 5)
    assert view._region == ImageRegion(0, 0, 400, 260)
    assert window.width() == 840 and bar.rect().contains(bar.reset.geometry())
    assert bar.search.isEnabled() and bar.rect().contains(bar.search.geometry())
    assert view.zoom.isVisible()
    assert view.back.parentWidget().rect().contains(view.inspector.geometry())
    for chip in bar.swatches:
        assert chip.isVisible() and chip.width() >= chip.sizeHint().width()
    view.back.click()
    assert window.grid.isVisible() and not bar.palette


def test_error_clears_previous_colors_and_reselect_retries(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    view, bar = window.preview, window.preview.region_bar
    drag(view, (240, 140), (300, 180))
    wait_for(lambda: len(bar.palette) == 1)
    with monkeypatch.context() as patch:
        patch.setattr(PaletteService, "extract_region", Mock(side_effect=InvalidImageError("无法读取原图")))
        drag(view, (180, 40), (200, 60))
        wait_for(lambda: "无法读取原图" in bar.status.text())
        assert not bar.search.isEnabled() and not bar.palette
        assert all(chip.isHidden() for chip in bar.swatches)
    bar.reset.click()
    drag(view, (180, 40), (200, 60))
    wait_for(lambda: len(bar.palette) == 1)
    assert bar.palette[0].hex == "#0000FF"


@pytest.mark.parametrize("change", ["reset", "escape", "next", "switch", "redraw"])
def test_late_result_is_never_reused(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    view, bar = window.preview, window.preview.region_bar
    started, resume, second = Event(), Event(), Event()
    gui = get_ident()
    read = PaletteService.extract_region

    def block(service: PaletteService, asset_id: UUID, region: ImageRegion) -> tuple[ColorSwatch, ...]:
        assert get_ident() != gui
        if started.is_set():
            second.set()
            return ()
        started.set()
        assert resume.wait(10)
        return read(service, asset_id, region)

    monkeypatch.setattr(PaletteService, "extract_region", block)
    displayed = Mock(wraps=bar.display)
    monkeypatch.setattr(bar, "display", displayed)
    try:
        drag(view, (240, 140), (300, 180))
        wait_for(started.is_set)
        if change == "reset":
            bar.reset.click()
        elif change == "escape":
            QTest.keyClick(view, Qt.Key.Key_Escape)
        elif change == "next":
            view.next.click()
        elif change == "switch":
            other = LibraryService().create(tmp_path / "另一个库")
            window.open_library(other.root)
            wait_for(lambda: window.model.library == other)
        else:
            bar.reset.click()
            drag(view, (240, 140), (300, 180))
        assert not bar.palette
    finally:
        resume.set()
    wait_for(lambda: not view.tasks.pool.activeThreadCount())
    QApplication.processEvents()
    assert not bar.palette and not any(len(c.args) > 1 and c.args[1] for c in displayed.call_args_list)
    if change == "redraw":
        assert second.is_set() and "没有可见像素" in bar.status.text()
    else:
        assert view._region is None
    if change == "next":
        assert view.actual.isEnabled() and view.title.text() == "背景.png" and not bar.isVisible()


@pytest.fixture
def search(window: MainWindow, monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Only the model session is simulated. Result hydration still uses the real library."""
    status = Mock(return_value=EmbeddingProgress(completed=2))
    run = Mock(return_value=(SearchHit(window.model.asset(1).id, .82),))
    monkeypatch.setattr(AISession, "status", status)
    monkeypatch.setattr(AISession, "search", run)
    return run


def test_region_search_keeps_folder_filters_and_repeats_on_grid_edits(
    window: MainWindow, search: Mock,
) -> None:
    view, model, ai = window.preview, window.model, window.ai
    source, match = model.asset(0).id, model.asset(1).id
    view.back.click()
    folders = FolderService(model.library)
    folder = folders.create("光影")
    folders.add_assets(folder.id, [source, match])
    window.refresh()
    wait_for(lambda: folder.id in window.folders.tree.items and model.rowCount() == 2)
    window.folders.tree.setCurrentItem(window.folders.tree.items[folder.id])
    window.search.text.setText(".png")
    wait_for(lambda: model.folder_id == folder.id and model.query.text == ".png" and model.rowCount() == 2)
    window.search.ai.click()
    ai.model.setCurrentIndex(ai.model.findData("clip"))
    ai.device.setCurrentIndex(ai.device.findData("cpu"))
    ai.limit.setCurrentIndex(ai.limit.findData(50))
    wait_for(ai.file.isEnabled)
    view.show_row(0)
    wait_for(view.actual.isEnabled)
    view.region_button.click()
    wait_for(view.region_bar.isVisible)
    drag(view, (300, 180), (240, 140))
    wait_for(view.region_bar.search.isEnabled)
    view.region_bar.search.click()
    wait_for(lambda: model.ranked and model.rowCount() == 1)
    request = RegionQuery(source, ImageRegion(240, 140, 300, 180))
    assert search.call_args.args == (model.library, AISettings("clip", "cpu"), request)
    assert search.call_args.kwargs["query"] == AssetQuery(text=".png")
    assert search.call_args.kwargs["folder_id"] == folder.id
    assert search.call_args.kwargs["top_k"] == 50
    assert ai.source == request and ai.isVisible() and window.grid.isVisible()
    assert "局部搜图" in ai.text.placeholderText() and "衣袖.png" in ai.text.placeholderText()
    assert model.asset(0).id == match and model.index(0).data(model.SCORE_ROLE) == .82
    window.search.text.setText("背景")
    wait_for(lambda: search.call_count == 2 and model.rowCount() == 1)
    assert search.call_args.args[-1] == request
    assert search.call_args.kwargs["query"] == AssetQuery(text="背景")
    ai.clear.click()
    wait_for(lambda: not model.ranked and model.rowCount() == 1)
    assert ai.source is None and model.folder_id == folder.id and model.query.text == "背景"


def test_region_from_existing_ai_results_preserves_previous_search_until_success(
    window: MainWindow, search: Mock,
) -> None:
    view, ai, model = window.preview, window.ai, window.model
    view.back.click()
    window.search.ai.click()
    ai.text.setText("衣袖")
    wait_for(ai.submit.isEnabled)
    ai.submit.click()
    wait_for(lambda: model.ranked and model.rowCount() == 1)
    previous = model.asset(0)
    view.show_row(0)
    wait_for(view.actual.isEnabled)
    view.region_button.click()
    wait_for(view.region_bar.isVisible)
    drag(view, (50, 50), (150, 150))
    wait_for(view.region_bar.search.isEnabled)
    search.side_effect = LibraryError("局部编码失败")
    view.region_bar.search.click()
    wait_for(lambda: "局部编码失败" in view.region_bar.search_notice.text())
    assert ai.source == ai.text.text() == "衣袖"
    assert view.isVisible() and model.asset(0) == previous
    search.side_effect = None
    search.return_value = ()
    view.region_bar.search.click()
    wait_for(lambda: window.empty.isVisible() and model.ranked)
    assert isinstance(ai.source, RegionQuery) and ai.source.asset_id == previous.id
    assert not ai.text.text() and "已索引" in window.empty.title.text()
    window.empty.primary.click()
    wait_for(lambda: not model.ranked and model.rowCount() == 2)
    assert ai.source is None


@pytest.mark.parametrize("problem", ["missing", "unindexed", "encode"])
def test_region_search_failure_keeps_selection_and_colors(
    window: MainWindow, search: Mock, monkeypatch: pytest.MonkeyPatch, problem: str,
) -> None:
    view, bar = window.preview, window.preview.region_bar
    window.resize(840, 520)
    QApplication.processEvents()
    if problem == "missing":
        hint = "缺少本地模型，请检查 models 文件夹并使用已安装模型运行库的 AI 环境启动 Iris。"
        monkeypatch.setattr(AISession, "status", Mock(side_effect=LibraryError(hint)))
    elif problem == "unindexed":
        hint = "更新索引"
        monkeypatch.setattr(AISession, "status", Mock(return_value=EmbeddingProgress(unindexed=2)))
    else:
        hint = "编码失败"
        search.side_effect = LibraryError(hint)
    drag(view, (240, 140), (300, 180))
    wait_for(bar.search.isEnabled)
    assert not window.search.ai.isChecked()
    bar.search.click()
    wait_for(lambda: bar.search_notice.isVisible() and hint in bar.search_notice.text())
    notice = bar.search_notice
    assert notice.height() >= notice.heightForWidth(notice.width())
    assert notice.parentWidget().rect().contains(notice.geometry())
    assert search.call_count == (1 if problem == "encode" else 0)
    assert view.isVisible() and view._region == ImageRegion(240, 140, 300, 180)
    assert bar.palette[0].hex == "#FF0000" and bar.search.isEnabled()
    assert not window.model.ranked and window.ai.source is None
    bar.reset.click()
    assert not bar.search_notice.isVisible() and not bar.search.isEnabled()
    view.back.click()
    if problem == "encode":
        wait_for(window.ai.file.isEnabled)
    elif problem == "unindexed":
        assert window.ai.index.isEnabled()
    else:
        assert not window.ai.file.isEnabled()
    window.search.text.setText("背景")
    wait_for(lambda: window.model.rowCount() == 1)
    assert window.model.asset(0).image.name == "背景.png"


@pytest.mark.parametrize("change", ["cancel", "redraw", "escape", "next", "switch"])
def test_region_search_discards_late_hits(
    window: MainWindow, tmp_path: Path, search: Mock, change: str,
) -> None:
    view, bar, ai = window.preview, window.preview.region_bar, window.ai
    started, resume = Event(), Event()
    gui = get_ident()

    def block(*args: object, **kwargs: object) -> tuple[SearchHit, ...]:
        assert get_ident() != gui
        started.set()
        assert resume.wait(10)
        return search.return_value

    search.side_effect = block
    drag(view, (240, 140), (300, 180))
    wait_for(bar.search.isEnabled)
    try:
        bar.search.click()
        wait_for(started.is_set)
        stop = search.call_args.kwargs["cancel"]
        assert not stop.is_set() and view.isVisible() and bar.search.text() == "取消搜图"
        if change == "cancel":
            bar.search.click()
        elif change == "redraw":
            drag(view, (180, 40), (200, 60))
            wait_for(lambda: bool(bar.palette) and bar.palette[0].hex == "#0000FF")
        elif change == "escape":
            QTest.keyClick(view.canvas, Qt.Key.Key_Escape)
        elif change == "next":
            view.next.click()
            wait_for(lambda: view.row == 1 and view.actual.isEnabled())
        else:
            other = LibraryService().create(tmp_path / "切换目标")
            window.open_library(other.root)
            wait_for(lambda: window.model.library == other)
        assert stop.is_set()
    finally:
        resume.set()
    wait_for(ai.tasks.idle)
    QApplication.processEvents()
    assert not window.model.ranked and ai.source is None and not bar.search_notice.isVisible()
    if change == "cancel":
        assert bar.search.isEnabled() and bar.palette[0].hex == "#FF0000"
        search.side_effect = None
        bar.search.click()
        wait_for(lambda: window.model.ranked and window.model.rowCount() == 1)
        assert window.model.asset(0).image.name == "背景.png"
    elif change == "switch":
        assert not view.isVisible() and window.model.rowCount() == 0
    elif change == "next":
        assert view.isVisible() and view.title.text() == "背景.png"
    elif change == "escape":
        assert view.isVisible() and not bar.isVisible()
    else:
        assert view.isVisible() and bar.search.isEnabled() and bar.palette[0].hex == "#0000FF"
