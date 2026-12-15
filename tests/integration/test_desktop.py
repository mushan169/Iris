"""Real Qt event-loop checks. No display server or personal library is needed."""

import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QMimeData, QPointF, QTimer, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPlainTextEdit

from iris.domain.assets import AssetPage
from iris.services import AssetService, ImageService, ImportResult, ImportService, LibraryService, Raster
from iris.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app() -> QApplication:
    application = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    application.setQuitOnLastWindowClosed(False)
    return application


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timeout = QTimer()
    timer.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    timer.start(10)
    timeout.start(10000)
    loop.exec()
    timer.stop()
    timeout.stop()
    assert ready()


@pytest.fixture
def window(app: QApplication) -> Iterator[MainWindow]:
    browser = MainWindow()
    browser.show()
    try:
        yield browser
    finally:
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


def test_desktop_create_drop_select_preview_and_sort(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "绘画.irislib"
    root.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **kw: str(root))
    window.empty.primary.click()
    wait_for(lambda: window.model.library is not None and window.stack.currentWidget() == window.empty)
    assert window.model.library.root == root
    files = [tmp_path / name for name in ("a.png", "b.png", "bad.jpg")]
    Image.new("RGB", (620, 300), "orange").save(files[0])
    Image.new("RGB", (300, 640), "blue").save(files[1])
    files[2].write_bytes(b"broken")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in [*files, files[0]]])
    args = (QPointF(200, 180), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier)
    move = QDragEnterEvent(args[0], Qt.DropAction.MoveAction, *args[2:])
    QApplication.sendEvent(window, move)
    assert not move.isAccepted()
    for event in (QDragEnterEvent(*args), QDropEvent(*args)):
        QApplication.sendEvent(window, event)
        assert event.isAccepted()
    model = window.model
    wait_for(lambda: len(model._cache) == 2)
    assert model.total == 2 and window.footer.detail.isVisible()
    assert "已导入 2" in window.footer.message.text() and "重复 1" in window.footer.message.text()
    details = []

    def read_error_list() -> None:
        dialog = QApplication.activeModalWidget()
        details.append(dialog.findChild(QPlainTextEdit).toPlainText())
        dialog.close()

    QTimer.singleShot(0, read_error_list)
    window.footer.detail.click()
    assert "bad.jpg" in details[0]
    assert model.asset(0).image.name == "b.png"

    grid = window.grid
    left = Qt.MouseButton.LeftButton
    first = grid.visualRect(model.index(0)).center()
    second = grid.visualRect(model.index(1)).center()
    QTest.mouseClick(grid.viewport(), left, pos=first)
    QTest.mouseClick(grid.viewport(), left, Qt.KeyboardModifier.ControlModifier, second)
    assert "已选 2" in window.footer.count.text()
    QTest.keyClick(grid, Qt.Key.Key_Escape)
    assert not grid.selectedIndexes()
    QTest.mouseClick(grid.viewport(), left, pos=first)
    QTest.mouseDClick(grid.viewport(), left, pos=first)
    viewer = window.preview
    wait_for(lambda: viewer.isVisible() and viewer.actual.isEnabled())
    assert viewer.canvas.sceneRect().height() == 640
    viewer.actual.click()
    assert viewer.canvas.pixel_scale() == pytest.approx(1)
    viewer.canvas.zoom(2)
    assert viewer.scale_label.text() == "200%"
    viewer.fit.click()
    assert viewer.canvas.fitting
    viewer.next.click()
    wait_for(lambda: viewer.actual.isEnabled() and viewer.row == 1)
    assert viewer.canvas.sceneRect().width() == 620
    QTest.keyClick(viewer, Qt.Key.Key_Escape)
    assert not viewer.isVisible() and not viewer.canvas.scene().items()

    window.header.sort.menu().actions()[2].trigger()
    wait_for(lambda: model.rowCount() == 2 and model.asset(0).image.name == "a.png")
    width = grid.gridSize().width()
    window.footer.zoom.setValue(340)
    window.footer.zoom.setValue(136)
    window.footer.zoom.setValue(340)
    wait_for(lambda: len(model._cache) == 2 and grid.gridSize().width() > width)
    assert model.size == "medium"
    assert max(model._cache[0].width(), model._cache[0].height()) == 512
    assert list((root / "thumbnails" / "medium").rglob("*.png"))


def test_switch_rejects_late_images_and_failed_open_preserves_active_library(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = LibraryService().create(tmp_path / "first")
    second = LibraryService().create(tmp_path / "second")
    for lib, color in [(first, "blue"), (second, "red")]:
        path = tmp_path / f"{color}.png"
        Image.new("RGB", (32, 32), color).save(path)
        ImportService(lib).import_file(path)
    started, release = Event(), Event()
    thumbnail = ImageService.thumbnail
    workers = []

    def delayed(service: ImageService, *args: object) -> Raster:
        workers.append(get_ident())
        if service._library == first:
            started.set()
            assert release.wait(10)
        return thumbnail(service, *args)

    monkeypatch.setattr(ImageService, "thumbnail", delayed)
    window.open_library(first.root)
    try:
        wait_for(started.is_set)
        window.open_library(second.root)
        wait_for(lambda: window.model.library == second and 0 in window.model._cache)
    finally:
        release.set()
    wait_for(lambda: window.model.tasks.pool.activeThreadCount() == 0)
    window.open_library(tmp_path / "missing")
    wait_for(lambda: not window._busy)
    assert window.model.library == second and window.footer.message.text()
    assert window.model._cache[0].toImage().pixelColor(0, 0).name() == "#ff0000"
    assert get_ident() not in workers


def test_scroll_loads_next_page_and_reports_missing_original(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = LibraryService().create(tmp_path / "library")
    source = tmp_path / "source"
    source.mkdir()
    for i in range(24):
        Image.new("RGB", (40 + i, 50)).save(source / f"{i:02d}.png")
    report = ImportService(library).import_paths(source)
    assert len(report.results) == 24
    original = AssetService.list_assets

    def page(service: AssetService, **options: object) -> AssetPage:
        return original(service, limit=20, **options)

    monkeypatch.setattr(AssetService, "list_assets", page)
    window.resize(840, 520)
    window.open_library(library.root)
    model = window.model
    wait_for(lambda: model.rowCount() == 20 and bool(model._cache))
    assert model.total == 24 and model.canFetchMore()
    assert 19 not in model._cache
    window.grid.scrollToBottom()
    wait_for(lambda: model.rowCount() == 24)
    assert not model.canFetchMore()
    target = library.root / model.asset(23).image.relative_path
    target.rename(tmp_path / "missing.png")
    window.grid.setCurrentIndex(model.index(23))
    QTest.keyClick(window.grid, Qt.Key.Key_Space)
    wait_for(lambda: "无法读取" in window.preview.message.text())
    assert not window.preview.actual.isEnabled()
    assert not window.preview.canvas.scene().items()


def test_desktop_cancel_keeps_first_file_and_skips_the_rest(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = LibraryService().create(tmp_path / "work")
    window.open_library(library.root)
    wait_for(lambda: window.model.library and window.stack.currentWidget() == window.empty)
    for i in range(3):
        Image.new("RGB", (30 + i, 30)).save(tmp_path / f"{i}.png")
    started, resume = Event(), Event()
    original = ImportService.import_file

    def pause(service: ImportService, path: Path, *, cancel: Event) -> ImportResult:
        result = original(service, path, cancel=cancel)
        started.set()
        assert resume.wait(10)
        return result

    monkeypatch.setattr(ImportService, "import_file", pause)
    window.import_paths([tmp_path])
    try:
        wait_for(started.is_set)
        assert window.footer.cancel.isVisible() and not window.header.isEnabled()
        window.footer.cancel.click()
    finally:
        resume.set()
    wait_for(lambda: not window._busy and window.model.total == 1)
    assert "已取消" in window.footer.message.text()
    assert window.model.asset(0).image.name == "0.png"
    assert not AssetService(library).pending_imports()


def test_window_closes_during_background_work() -> None:
    script = """
from time import sleep
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from iris.ui.main_window import MainWindow

app = QApplication(["Iris", "-platform", "offscreen"])
window = MainWindow()
window.show()
window.tasks.start("probe", lambda: sleep(0.25))
QTimer.singleShot(10, window.close)
QTimer.singleShot(4000, lambda: app.exit(2))
raise SystemExit(app.exec())
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2] / "src",
        timeout=15, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
