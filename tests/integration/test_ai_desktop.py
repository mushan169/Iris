"""Exercise AI controls and queued Qt signals without model weights or optional runtimes."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident, local
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from iris.domain.library import Library, LibraryError
from iris.services import (
    AssetQuery, AssetService, EmbeddingProgress, FolderService, ImportService, LibraryService,
    PaletteResult, PaletteService, SearchHit, TrashService,
)
from iris.services.ai import AISession, AISettings, DeviceUnavailableError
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


class FakeSession:
    def __init__(self) -> None:
        self.workers: list[int] = []
        self.queries: list[tuple[AISettings, str | UUID | Path, AssetQuery, UUID | None]] = []
        self.progress = EmbeddingProgress(completed=3)
        self.error: LibraryError | None = None
        self.started, self.release = Event(), Event()
        self.release.set()

    def status(self, library: Library, settings: AISettings) -> EmbeddingProgress:
        self.workers.append(get_ident())
        if self.error:
            raise self.error
        return self.progress

    def search(
        self, library: Library, settings: AISettings, source: str | UUID | Path, *,
        query: AssetQuery, folder_id: UUID | None, top_k: int,
    ) -> tuple[SearchHit, ...]:
        self.workers.append(get_ident())
        self.queries.append((settings, source, query, folder_id))
        page = AssetService(library).list_assets(order="name", query=query, folder_id=folder_id)
        self.started.set()
        assert self.release.wait(10)
        if self.error:
            raise self.error
        return tuple(
            SearchHit(asset.id, 0.9 - i * 0.1)
            for i, asset in enumerate(page.items) if asset.id != source
        )[:top_k]


@pytest.fixture(scope="module")
def app() -> QApplication:
    instance = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    instance.setQuitOnLastWindowClosed(False)
    return instance


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    fake = FakeSession()
    monkeypatch.setattr(AISession, "status", fake.status)
    monkeypatch.setattr(AISession, "search", fake.search)
    return fake


@pytest.fixture
def window(app: QApplication, session: FakeSession, tmp_path: Path) -> Iterator[MainWindow]:
    library = LibraryService().create(tmp_path / "练习.irislib")
    for i, name in enumerate(("光影1", "光影2", "配色")):
        source = tmp_path / f"{name}.png"
        Image.new("RGB", (30 + i, 22), "orange").save(source)
        assert ImportService(library).import_file(source).status == "imported"
    service = FolderService(library)
    folder = service.create("场景")
    assets = AssetService(library).list_assets(order="name").items
    service.add_assets(folder.id, [assets[1].id, assets[2].id])
    browser = MainWindow()
    browser.show()
    try:
        browser.open_library(library.root)
        wait_for(lambda: browser.model.rowCount() == 3)
        yield browser
    finally:
        session.release.set()
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


def start_search(window: MainWindow) -> None:
    window.search.ai.click()
    window.ai.text.setText("暖色的傍晚")
    wait_for(window.ai.submit.isEnabled)
    QTest.keyClick(window.ai.text, Qt.Key.Key_Return)


def test_search_failure_during_palette_batch_restores_grid(
    window: MainWindow, session: FakeSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    window.search.palette_button.click()
    wait_for(window.search.colors.index.isEnabled)
    session.release.clear()
    start_search(window)
    wait_for(session.started.is_set)
    release = Event()
    original = PaletteService.index_pending

    def pause(service: PaletteService, *, cancel: Event) -> Iterator[PaletteResult]:
        assert release.wait(10)
        yield from original(service, cancel=cancel)

    monkeypatch.setattr(PaletteService, "index_pending", pause)
    window.search.colors.index.click()
    try:
        assert window._busy
        session.error = LibraryError("测试检索失败")
        session.release.set()
        wait_for(lambda: window.ai.source is None)
    finally:
        release.set()
    wait_for(lambda: not window._busy and window.model.rowCount() == 3)
    assert window.stack.currentWidget() is window.grid and not window.model.ranked


def test_ranked_grid_filters_preview_and_trash(window: MainWindow, session: FakeSession) -> None:
    model, ai = window.model, window.ai
    window.resize(840, 520)
    assert not session.workers
    start_search(window)
    wait_for(lambda: model.ranked and model.rowCount() == 3)
    assert session.queries[-1][1:] == ("暖色的傍晚", AssetQuery(), None)
    assert [model.asset(i).image.name for i in range(3)] == ["光影1.png", "光影2.png", "配色.png"]
    assert [model.index(i).data(model.SCORE_ROLE) for i in range(3)] == pytest.approx([0.9, 0.8, 0.7])
    assert "0.9000" in model.index(0).data(Qt.ItemDataRole.ToolTipRole)
    assert not model.canFetchMore()
    window.search.text.setText("光影")
    wait_for(lambda: model.ranked and model.rowCount() == 2)
    folder, = window.folders.folders
    window.folders.tree.setCurrentItem(window.folders.tree.items[folder.id])
    wait_for(lambda: model.ranked and model.rowCount() == 1)
    assert session.queries[-1][1:] == ("暖色的傍晚", AssetQuery(text="光影"), folder.id)
    assert model.asset(0).image.name == "光影2.png"
    window.preview.show_row(0)
    wait_for(window.preview.actual.isEnabled)
    window.preview.reject()
    ai.clear.click()
    wait_for(lambda: not model.ranked and model.rowCount() == 1)
    assert model.folder_id == folder.id and model.query.text == "光影"
    assert model.index(0).data(model.SCORE_ROLE) is None
    window.folders.trash.click()
    wait_for(lambda: model.trashed)
    assert not ai.isVisible()
    assert not window.search.ai.isEnabled() or not window.search.ai.isVisible()
    assert get_ident() not in session.workers


def test_hit_trashed_before_render_does_not_shift_scores(window: MainWindow, session: FakeSession) -> None:
    model = window.model
    first, _, _ = AssetService(model.library).list_assets(order="name").items
    session.release.clear()
    start_search(window)
    wait_for(session.started.is_set)
    TrashService(model.library).move_to_trash([first.id])
    session.release.set()
    wait_for(lambda: model.ranked and model.rowCount() == 2)
    assert model.asset(0).image.name == "光影2.png"
    assert model.index(0).data(model.SCORE_ROLE) == pytest.approx(0.8)


def test_image_inputs_and_model_selection(
    window: MainWindow, session: FakeSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ai, model = window.ai, window.model
    window.search.ai.click()
    wait_for(ai.file.isEnabled)
    ai.model.setCurrentIndex(ai.model.findData("clip"))
    wait_for(ai.file.isEnabled)
    window.grid.selectAll()
    assert not ai.similar.isEnabled()
    window.grid.clearSelection()
    window.grid.setCurrentIndex(model.index(1))
    reference = model.asset(1).id
    wait_for(ai.similar.isEnabled)
    ai.similar.click()
    wait_for(lambda: model.ranked and model.rowCount() == 2)
    assert session.queries[-1][0].model == "clip" and session.queries[-1][1] == reference
    assert reference not in [model.asset(i).id for i in range(2)]
    source = tmp_path / "库外参考.png"
    Image.new("RGB", (30, 20), "red").save(source)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(source), ""))
    ai.file.click()
    wait_for(lambda: model.ranked and model.rowCount() == 3)
    assert session.queries[-1][1] == source
    assert AssetService(model.library).list_assets().total == 3


def test_missing_model_preserves_keyword_search(window: MainWindow, session: FakeSession) -> None:
    session.error = LibraryError("缺少本地模型，请使用关键词搜索。")
    window.search.ai.click()
    wait_for(lambda: "缺少本地模型" in window.ai.status.text())
    window.ai.text.setText("测试")
    assert not window.ai.submit.isEnabled() and not window.ai.index.isEnabled()
    window.search.text.setText("配色")
    wait_for(lambda: window.model.rowCount() == 1)
    assert window.model.asset(0).image.name == "配色.png"
    assert not window.model.ranked and not session.queries


def test_switch_model_during_status_check_discards_old_coverage(
    window: MainWindow, session: FakeSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ai = window.ai
    session.release.clear()

    def status(self: AISession, library: Library, settings: AISettings) -> EmbeddingProgress:
        if settings.model == "chinese":
            session.started.set()
            assert session.release.wait(10)
            return EmbeddingProgress(completed=3)
        return EmbeddingProgress(unindexed=3)

    monkeypatch.setattr(AISession, "status", status)
    window.search.ai.click()
    wait_for(session.started.is_set)
    ai.text.setText("测试")
    assert not ai.submit.isEnabled() and not ai.index.isEnabled()
    ai.model.setCurrentIndex(ai.model.findData("clip"))
    session.release.set()
    wait_for(ai.tasks.idle)
    QApplication.processEvents()
    assert ai.index.isEnabled() and not ai.submit.isEnabled()
    assert "0 / 3" in ai.status.text()


def test_oom_offers_explicit_cpu_search(window: MainWindow, session: FakeSession) -> None:
    ai = window.ai
    window.search.ai.click()
    ai.text.setText("光影")
    wait_for(ai.submit.isEnabled)
    session.error = DeviceUnavailableError("显存不足")
    ai.submit.click()
    wait_for(ai.cpu.isVisible)
    assert not window.model.ranked and "显存不足" in ai.status.text()
    session.error = None
    ai.cpu.click()
    wait_for(lambda: ai.device.currentData() == "cpu" and ai.submit.isEnabled())
    ai.submit.click()
    wait_for(lambda: window.model.ranked and window.model.rowCount() == 3)
    assert session.queries[-1][0].device == "cpu"


def test_index_progress_and_retry(
    window: MainWindow, session: FakeSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ai = window.ai
    session.progress = EmbeddingProgress(unindexed=3)
    session.release.clear()
    attempts = []
    # Re-enter the same Python worker after the first call returns. Merely
    # serializing separate Qt callbacks did not preserve the CUDA session.
    worker = local()

    def index(
        self: AISession, library: Library, settings: AISettings, *, retry: bool,
        cancel: Event, on_progress: Callable[[EmbeddingProgress], None],
    ) -> EmbeddingProgress:
        attempts.append((retry, get_ident()))
        if retry:
            assert worker.initialized
        else:
            worker.initialized = True
        on_progress(EmbeddingProgress(completed=1, running=1, unindexed=1))
        assert session.release.wait(10)
        session.progress = EmbeddingProgress(completed=3) if retry else EmbeddingProgress(completed=2, failed=1)
        return session.progress

    monkeypatch.setattr(AISession, "index", index)
    window.search.ai.click()
    wait_for(ai.index.isEnabled)
    ai.text.setText("光影")
    window.grid.setCurrentIndex(window.model.index(0))
    assert "请先更新索引" in ai.status.text()
    assert not ai.submit.isEnabled() and not ai.similar.isEnabled() and not ai.file.isEnabled()
    QTest.keyClick(ai.text, Qt.Key.Key_Return)
    assert not session.queries
    ai.index.click()
    wait_for(lambda: ai.cancel.isVisible() and ai.bar.value() == 1)
    assert ai.bar.maximum() == 3 and ai.bar.isVisible() and "1 / 3" in ai.status.text()
    assert not ai.index.isEnabled()
    session.release.set()
    wait_for(lambda: ai.retry.isEnabled() and "失败" in ai.status.text())
    ai.retry.click()
    wait_for(lambda: len(attempts) == 2 and not ai.cancel.isVisible() and "3" in ai.status.text())
    assert [retry for retry, _ in attempts] == [False, True]
    assert attempts[0][1] == attempts[1][1]
    assert all(worker != get_ident() for _, worker in attempts)
    assert not ai.retry.isEnabled()
    assert ai.submit.isEnabled() and ai.similar.isEnabled() and ai.file.isEnabled()


@pytest.mark.parametrize("switch", [False, True])
def test_cancel_or_switch_discards_late_search(
    window: MainWindow, session: FakeSession, tmp_path: Path, switch: bool,
) -> None:
    session.release.clear()
    start_search(window)
    wait_for(session.started.is_set)
    if switch:
        window.open_library(tmp_path / "新库", create=True)
        wait_for(lambda: window.model.library.root == tmp_path / "新库")
    else:
        window.ai.cancel.click()
    session.release.set()
    wait_for(window.ai.tasks.idle)
    QApplication.processEvents()
    assert not window.model.ranked
    wait_for(lambda: window.model.rowCount() == (0 if switch else 3))


@pytest.mark.parametrize("action", ["cancel", "close", "switch"])
def test_index_stop_request(
    window: MainWindow, session: FakeSession, monkeypatch: pytest.MonkeyPatch, action: str, tmp_path: Path,
) -> None:
    session.progress = EmbeddingProgress(unindexed=3)
    session.release.clear()
    cancelled = Event()

    def index(
        self: AISession, library: Library, settings: AISettings, *, retry: bool,
        cancel: Event, on_progress: Callable[[EmbeddingProgress], None],
    ) -> EmbeddingProgress:
        session.started.set()
        if cancel.wait(10):
            cancelled.set()
        assert session.release.wait(10)
        return session.progress

    monkeypatch.setattr(AISession, "index", index)
    window.search.ai.click()
    wait_for(window.ai.index.isEnabled)
    window.ai.index.click()
    wait_for(session.started.is_set)
    if action == "close":
        window.close()
    elif action == "switch":
        window.open_library(tmp_path / "新库", create=True)
    else:
        window.ai.cancel.click()
    wait_for(cancelled.is_set)
    assert window.isVisible()
    session.release.set()
    if action == "close":
        wait_for(lambda: not window.isVisible())
    elif action == "switch":
        wait_for(lambda: window.model.library.root == tmp_path / "新库")
        assert window.model.rowCount() == 0
    else:
        wait_for(window.ai.index.isEnabled)
        assert window.model.rowCount() == 3
