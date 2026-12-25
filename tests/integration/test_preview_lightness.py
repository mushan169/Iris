"""Exercise whole-image lightness in the main viewer using the EXIF sleeve fixture."""

from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.domain.assets import InvalidImageError
from iris.services import ImageRegion, ImageService, ImportService, LibraryService, LightnessMode, LightnessResult
from iris.ui.main_window import MainWindow
from iris.ui.preview import Canvas
from test_preview_region import drag, wait_for, window


def render(canvas: Canvas) -> QImage:
    """Render the scene and composition guides without the floating controls."""
    image = QImage(canvas.viewport().size(), QImage.Format.Format_RGB32)
    with QPainter(image) as painter:
        canvas.render(painter)
    return image


def test_modes_and_guides_preserve_zoom_pan_and_original(window: MainWindow) -> None:
    view = window.preview
    canvas, panel = view.canvas, view.analysis
    view.region_button.click()
    window.resize(840, 520)
    QApplication.processEvents()
    canvas.zoom(3 * canvas.devicePixelRatioF())
    canvas.centerOn(245, 145)
    wait_for(view.map_view.isVisible)
    transform = canvas.viewportTransform()
    map_position = view.map_view.pos()
    item, = canvas.scene().items()
    original = item.pixmap().toImage()
    expected = ImageService(window.model.library).lightness(window.model.asset(0).id).stats
    assert original.pixelColor(250, 150).name() == "#ff0000"
    assert panel.isHidden() and view.analysis_button.isVisible()
    QTest.mouseClick(view.analysis_button, Qt.MouseButton.LeftButton)
    wait_for(lambda: not panel.image.isNull())
    bounds = QRect(panel.mapTo(canvas, panel.rect().topLeft()), panel.size())
    overview = QRect(view.map_view.mapTo(canvas, view.map_view.rect().topLeft()), view.map_view.size())
    assert panel.isVisible() and canvas.rect().contains(bounds) and not bounds.intersects(overview)
    assert window.width() == 840 and panel.modes["gray"].isChecked()
    for label, name, share in zip(panel.shares, "暗中亮", expected.areas, strict=True):
        assert label.isVisible() and name in label.text() and f"{share:.1%}" in label.text()
    assert [cell.text() for cell in panel.cells] == [f"{v:.0f}" for v in expected.grid]
    for mode, blue, red in (("gray", 76, 127), ("three", 0, 119), ("five", 59, 119)):
        if mode != "gray":
            panel.modes[mode].click()
            wait_for(lambda: not panel.image.isNull())
        image = item.pixmap().toImage()
        assert image.pixelColor(200, 100).getRgb() == (blue, blue, blue, 255)
        assert image.pixelColor(250, 150).getRgb() == (red, red, red, 255)
        assert image.pixelColor(10, 15).alpha() == 0
        assert panel.stats == expected and canvas.viewportTransform() == transform

    before = render(canvas)
    panel.grid_button.click()
    after = render(canvas)
    assert panel.grid and panel.stats == expected
    panel.fold.click()
    assert panel.matrix.isHidden() and panel.grid and render(canvas) == after
    panel.fold.click()
    assert panel.matrix.isVisible() and panel.stats == expected
    for x, y, changed in ((800 / 3, 100, True), (220, 520 / 3, True), (220, 100, False)):
        patch = QRect(0, 0, 9, 9)
        patch.moveCenter(canvas.mapFromScene(QPointF(x, y)))
        assert before.rect().contains(patch)
        assert (before.copy(patch) != after.copy(patch)) == changed
    canvas.centerOn(135, 115)
    QApplication.processEvents()
    assert transform != canvas.viewportTransform()
    assert panel.mapTo(canvas, panel.rect().topLeft()) == bounds.topLeft()
    transform = canvas.viewportTransform()
    panel.modes["original"].click()
    assert item.pixmap().toImage() == original and panel.stats == expected and panel.grid
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert view.isVisible() and panel.isHidden() and not view.analysis_button.isChecked()
    assert not panel.grid and panel.stats is None and panel.image.isNull()
    assert canvas.viewportTransform() == transform and canvas.scene().items() == [item]
    assert item.pixmap().toImage() == original and view.map_view.pos() == map_position
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert window.grid.isVisible()


def test_region_and_whole_image_tools_are_exclusive(window: MainWindow) -> None:
    view = window.preview
    drag(view, (240, 140), (300, 180))
    wait_for(lambda: bool(view.region_bar.palette))
    view.analysis_button.click()
    wait_for(lambda: view.analysis.stats is not None)
    assert not view.region_button.isChecked() and not view.region_bar.palette
    assert view._region is None and view.analysis.image.size() == view.canvas.sceneRect().size().toSize()
    view.region_button.click()
    assert view.region_bar.isVisible() and view.analysis.isHidden() and view.analysis.image.isNull()
    item, = view.canvas.scene().items()
    assert item.pixmap().toImage().pixelColor(250, 150).name() == "#ff0000"


def test_failed_read_can_retry_and_empty_image_has_no_data(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    library = LibraryService().create(tmp_path / "透明库")
    source = tmp_path / "透明.png"
    with Image.new("RGBA", (120, 91), (252, 12, 0, 0)) as image:
        image.save(source)
    ImportService(library).import_file(source)
    window.open_library(library.root)
    wait_for(lambda: window.model.library == library and window.model.rowCount() == 1)
    view, panel = window.preview, window.preview.analysis
    view.show_row(0)
    wait_for(view.actual.isEnabled)

    def fail(*args: object, **kwargs: object) -> LightnessResult:
        raise InvalidImageError("无法读取原图")

    with monkeypatch.context() as patch:
        patch.setattr(ImageService, "lightness", fail)
        view.analysis_button.click()
        wait_for(lambda: "无法读取原图" in panel.status.text())
        assert panel.status.isVisible() and panel.stats is None and panel.image.isNull()
    panel.modes["gray"].click()
    wait_for(lambda: panel.stats is not None)
    assert panel.stats.areas is None and panel.stats.grid == (None,) * 9
    assert panel.status.isVisible() and "无可见像素" in panel.status.text()
    assert not panel.distribution.isVisible() and all(cell.text() == "—" for cell in panel.cells)
    panel.close_button.click()
    assert not view.analysis_button.isChecked() and panel.isHidden() and view.isVisible()


def test_compare_original_while_waiting_keeps_pixels_and_reuses_result(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    preview = window.preview
    panel = preview.analysis
    item, = preview.canvas.scene().items()
    original = item.pixmap().cacheKey()
    release = Event()
    calls: list[LightnessMode] = []
    analyze = ImageService.lightness

    def delayed(
        service: ImageService, key: UUID, mode: LightnessMode, *,
        region: ImageRegion | None = None, cancel: Event | None = None,
    ) -> LightnessResult:
        calls.append(mode)
        assert release.wait(5)
        return analyze(service, key, mode, region=region, cancel=cancel)

    monkeypatch.setattr(ImageService, "lightness", delayed)
    try:
        preview.analysis_button.click()
        panel.fold.click()
        assert panel.modes["gray"].text().endswith("…")
        panel.modes["original"].click()
    finally:
        release.set()
    wait_for(lambda: panel.stats is not None)
    assert panel.image.isNull() and item.pixmap().cacheKey() == original
    panel.modes["gray"].click()
    assert not panel.image.isNull() and item.pixmap().cacheKey() != original
    assert calls == ["gray"]


@pytest.mark.parametrize("change", ["next", "switch", "close", "restart", "mode"])
def test_late_result_or_error_cannot_replace_a_new_view(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    view, panel = window.preview, window.preview.analysis
    first, release = Event(), Event()
    second, finish = Event(), Event()
    gui = get_ident()
    stops: list[Event] = []
    read = ImageService.lightness

    def block(
        service: ImageService, asset_id: UUID, mode: LightnessMode = "gray", *,
        region: ImageRegion | None = None, cancel: Event | None = None,
    ) -> LightnessResult:
        assert get_ident() != gui and region is None and cancel is not None
        if not first.is_set():
            stops.append(cancel)
            first.set()
            assert release.wait(10)
            if change == "restart":
                raise InvalidImageError("过期错误")
        else:
            second.set()
            assert finish.wait(10)
        # Simulate a non-interruptible decode finishing after cancellation.
        return read(service, asset_id, mode)

    monkeypatch.setattr(ImageService, "lightness", block)
    try:
        view.analysis_button.click()
        wait_for(first.is_set)
        assert panel.status.isVisible() and not stops[0].is_set()
        if change == "next":
            view.next.click()
            wait_for(lambda: view.row == 1 and view.actual.isEnabled())
        elif change == "switch":
            other = LibraryService().create(tmp_path / "另一个库")
            window.open_library(other.root)
            wait_for(lambda: window.model.library == other)
        elif change == "close":
            window.close()
            assert window.isVisible()
        elif change == "mode":
            panel.modes["three"].click()
            panel.modes["five"].click()
        else:
            panel.close_button.click()
            view.analysis_button.click()
        assert stops[0].is_set()
        if change in ("restart", "mode"):
            release.set()
            wait_for(second.is_set)
            QApplication.processEvents()
            assert panel.image.isNull() and panel.stats is None and "过期错误" not in panel.status.text()
    finally:
        release.set()
        finish.set()
    wait_for(lambda: not panel.tasks.pool.activeThreadCount())
    QApplication.processEvents()
    if change in ("restart", "mode"):
        assert panel.isVisible() and panel.stats is not None and "过期错误" not in panel.status.text()
        assert panel.image.toImage().pixelColor(200, 100).red() == (59 if change == "mode" else 76)
        return
    assert panel.isHidden() and panel.stats is None and panel.image.isNull()
    if change == "next":
        item, = view.canvas.scene().items()
        assert view.title.text() == "背景.png" and item.pixmap().toImage().pixelColor(250, 150).name() == "#ffffff"
    elif change == "close":
        wait_for(lambda: not window.isVisible())
    else:
        assert not view.isVisible()
