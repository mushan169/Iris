"""Palette UI, interaction with search, and queued work in temporary libraries."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog

from iris.domain.assets import ImageInfo
from iris.domain.library import LibraryError
from iris.services import ColorFilter, ColorSwatch, ImportService, LibraryService, PaletteService
from iris.services import colors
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
def window(tmp_path: Path) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "色彩练习.irislib")
    for name, main in (("红", "#FF0000"), ("近红", "#FE0000"), ("透明", "#FF000000")):
        path = tmp_path / f"{name}.png"
        with Image.new("RGBA", (40, 32), main) as image:
            if name == "红":
                image.paste("#0000FF", (30, 0, 40, 32))
            image.save(path)
        assert ImportService(library).import_file(path).status == "imported"
    browser = MainWindow()
    browser.show()
    try:
        browser.open_library(library.root)
        wait_for(lambda: browser.model.rowCount() == 3)
        yield browser
    finally:
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


def select(window: MainWindow, name: str) -> None:
    model = window.model
    row = next(i for i in range(model.rowCount()) if model.asset(i).image.name == name + ".png")
    window.grid.setCurrentIndex(model.index(row))


def test_auto_extract_swatch_filter_threshold_and_trash(window: MainWindow) -> None:
    bar, model = window.search.colors, window.model
    select(window, "红")
    service = PaletteService(model.library)
    assert service.counts() == (0, 3)
    window.search.palette_button.click()
    wait_for(bar.swatches[0].isVisible)
    assert service.counts() == (1, 3)
    assert [b.text() for b in bar.swatches if b.isVisible()] == ["75%", "25%"]
    assert "#0000FF" in bar.swatches[1].toolTip()
    bar.tolerance.setValue(0)
    bar.swatches[0].click()
    wait_for(lambda: model.rowCount() == 1 and bar.index.isEnabled())
    assert model.query.color == ColorFilter("#FF0000", 0)
    bar.index.click()
    wait_for(lambda: not window._busy and model.rowCount() == 1)
    assert service.counts() == (3, 3)
    bar.tolerance.setValue(1)
    wait_for(lambda: model.rowCount() == 2)
    window.search.text.setText("近")
    wait_for(lambda: model.rowCount() == 1)
    assert model.asset(0).image.name == "近红.png"
    bar.clear.click()
    assert window.search.query().text == "近" and window.search.query().color is None
    window.search.clear.click()
    wait_for(lambda: model.rowCount() == 3)
    select(window, "透明")
    wait_for(lambda: "完全透明" in bar.hint.text())
    assert not any(b.isVisible() for b in bar.swatches)
    window.folders.trash.click()
    wait_for(lambda: model.trashed)
    assert not bar.isVisible() and not window.search.palette_button.isVisible()


def test_picker_index_during_empty_results_and_reset(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    window.resize(840, 520)
    bar, model = window.search.colors, window.model
    window.search.palette_button.click()
    wait_for(bar.index.isEnabled)
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor())
    window.search.picker.more.click()
    assert not window.search.picker.isVisible()
    assert not model.query.active
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#0000ff"))
    bar.pick.click()
    wait_for(lambda: window.stack.currentWidget() == window.empty)
    assert "色板" in window.empty.subtitle.text()
    bar.index.click()
    wait_for(lambda: not window._busy and model.rowCount() == 1)
    assert model.asset(0).image.name == "红.png"
    assert model.query.color == ColorFilter("#0000FF")
    bar.clear.click()
    wait_for(lambda: not model.query.active and model.rowCount() == 3)
    window.search.palette_button.click()
    wait_for(bar.pick.isEnabled)
    window.search.picker.more.click()
    wait_for(lambda: model.rowCount() == 1)
    window.search.focus_search()
    QTest.keyClick(window.search.text, Qt.Key.Key_Escape)
    wait_for(lambda: model.rowCount() == 3 and not bar.query())


def test_cancel_batch_during_deferred_keyword_query_and_resume(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    window.search.palette_button.click()
    bar = window.search.colors
    wait_for(bar.index.isEnabled)
    started, release = Event(), Event()
    worker_ids = []
    original = colors.extract_palette

    def pause(image: Image.Image) -> tuple[ColorSwatch, ...]:
        worker_ids.append(get_ident())
        started.set()
        assert release.wait(10)
        return original(image)

    monkeypatch.setattr(colors, "extract_palette", pause)
    window.search.text.setText("近")
    bar.index.click()
    try:
        wait_for(started.is_set)
        wait_for(lambda: not window.model._delay.isActive())
        assert window.footer.cancel.isVisible()
        window.footer.cancel.click()
    finally:
        release.set()
    wait_for(lambda: not window._busy and window.model.rowCount() == 1 and bar.index.isEnabled())
    assert window.model.asset(0).image.name == "近红.png"
    assert "已停止" in window.footer.message.text()
    service = PaletteService(window.model.library)
    assert service.counts() == (1, 3)
    bar.index.click()
    wait_for(lambda: not window._busy)
    assert service.counts() == (3, 3)
    assert len(worker_ids) == 3 and get_ident() not in worker_ids


def test_stale_inspection_cannot_publish_into_another_library(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    second = LibraryService().create(tmp_path / "新库")
    started, release = Event(), Event()
    original = PaletteService.extract

    def pause(service: PaletteService, key: UUID) -> tuple[ColorSwatch, ...]:
        started.set()
        assert release.wait(10)
        return original(service, key)

    monkeypatch.setattr(PaletteService, "extract", pause)
    bar = window.search.colors
    select(window, "红")
    window.search.palette_button.click()
    try:
        wait_for(started.is_set)
        assert not bar.pick.isEnabled() and not bar.index.isEnabled()
        window.open_library(second.root)
        wait_for(lambda: window.model.library == second)
        assert not bar.isVisible()
        window.search.palette_button.click()
    finally:
        release.set()
    wait_for(lambda: bar.status.text().endswith("0 / 0"))
    assert not any(b.isVisible() for b in bar.swatches)
    assert not bar.index.isEnabled() and bar.pick.isEnabled()
    assert PaletteService(second).counts() == (0, 0)


def test_batch_reports_bad_original_and_retries(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    bar = window.search.colors
    window.search.palette_button.click()
    wait_for(bar.index.isEnabled)
    source = colors.decode_verified

    def fail_one(path: Path, info: ImageInfo) -> Image.Image:
        if info.name == "红.png":
            raise LibraryError("不可读取")
        return source(path, info)

    with monkeypatch.context() as patch:
        patch.setattr(colors, "decode_verified", fail_one)
        bar.index.click()
        wait_for(lambda: not window._busy and bar.status.text().endswith("2 / 3"))
    assert window.footer.detail.isVisible() and "红.png" in window._details
    assert str(window.model.library.root) not in window._details
    bar.index.click()
    wait_for(lambda: not window._busy and bar.status.text().endswith("3 / 3"))
    assert not window.footer.detail.isVisible()
