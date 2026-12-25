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
    AssetQuery, AssetService, ColorFilter, ColorRange, EmbeddingProgress, FolderService,
    ImportService, LibraryService,
    MetadataPatch, MetadataService, PaletteResult, PaletteService, SearchHit, TagSuggestion,
    TrashService,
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
        self.tag_requests: list[tuple[AISettings, UUID, Event | None]] = []
        self.suggestions: tuple[TagSuggestion, ...] = (
            TagSuggestion("帆船", 0.42), TagSuggestion("日落", 0.31),
        )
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
        query: AssetQuery, folder_id: UUID | None, top_k: int, cancel: Event | None = None,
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

    def suggest_tags(
        self, library: Library, settings: AISettings, asset_id: UUID, *, cancel: Event | None = None,
    ) -> tuple[TagSuggestion, ...]:
        self.workers.append(get_ident())
        self.tag_requests.append((settings, asset_id, cancel))
        self.started.set()
        # Simulate an in-flight model call that still returns after cancellation.
        assert self.release.wait(10)
        if self.error:
            raise self.error
        return self.suggestions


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
    monkeypatch.setattr(AISession, "suggest_tags", fake.suggest_tags)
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


def test_ranked_parent_scope_follows_menu_switch(window: MainWindow, session: FakeSession) -> None:
    parent, = window.folders.folders
    service = FolderService(window.model.library)
    child = service.create("近景", parent.id)
    first = AssetService(window.model.library).list_assets(order="name").items[0]
    service.add_assets(child.id, [first.id])
    window.refresh()
    wait_for(lambda: not window._busy and window.model.rowCount() == 3)
    tree = window.folders.tree
    tree.setCurrentItem(tree.items[parent.id])
    wait_for(lambda: window.model.query.include_subfolders and window.model.rowCount() == 3)
    start_search(window)
    wait_for(lambda: window.model.ranked and window.model.rowCount() == 3)
    assert session.queries[-1][2:] == (AssetQuery(include_subfolders=True), parent.id)
    window.app_menu.include_subfolders.trigger()
    wait_for(lambda: window.model.ranked and window.model.rowCount() == 2)
    assert session.queries[-1][2:] == (AssetQuery(), parent.id)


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


def test_ranked_multicolor_shows_the_matched_swatches_and_keeps_scores(
    window: MainWindow, session: FakeSession, tmp_path: Path,
) -> None:
    model = window.model
    source = tmp_path / "冷暖.png"
    with Image.new("RGB", (100, 60), "#FF8800") as image:
        image.paste("#173A62", (0, 0, 80, 60))
        image.save(source)
    key = ImportService(model.library).import_file(source).operation.asset.id
    PaletteService(model.library).extract(key)
    window.search.palette_button.click()
    bar = window.search.colors
    ranges = (ColorRange(ColorFilter("#FF8800", 0)), ColorRange(ColorFilter("#173A62", 0)))
    bar.apply_ranges(ranges)
    wait_for(lambda: model.rowCount() == 1)
    start_search(window)
    wait_for(lambda: model.ranked and model.rowCount() == 1)
    assert session.queries[-1][2].color_ranges == ranges
    assert model.asset(0).id == key and model.index(0).data(model.SCORE_ROLE) == .9
    assert [c.weight for c in model.asset(0).matched_colors] == [.2, .8]
    assert "20.00%" in model.index(0).data(Qt.ItemDataRole.ToolTipRole)
    bar.clear.click()
    wait_for(lambda: model.ranked and model.rowCount() == 4)
    assert not session.queries[-1][2].active and not model.asset(0).matched_colors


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


def test_qwen_can_be_selected_for_text_search(window: MainWindow, session: FakeSession) -> None:
    window.search.ai.click()
    ai = window.ai
    assert ai.model.currentData() == "chinese"
    ai.model.setCurrentIndex(ai.model.findData("qwen"))
    assert "Qwen3-VL" in ai.model.currentText()
    ai.text.setText("月夜里的帆船")
    wait_for(ai.submit.isEnabled)
    ai.submit.click()
    wait_for(lambda: window.model.ranked and window.model.rowCount() == 3)
    assert session.queries[-1][0].model == "qwen"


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
    window.grid.setCurrentIndex(window.model.index(0))
    assert not window.ai.suggest.isEnabled()
    assert not window.ai.submit.isEnabled() and not window.ai.index.isEnabled()
    window.search.text.setText("配色")
    wait_for(lambda: window.model.rowCount() == 1)
    assert window.model.asset(0).image.name == "配色.png"
    assert not window.model.ranked and not session.queries


def test_unindexed_tag_suggestions_require_one_asset_and_confirmation(
    window: MainWindow, session: FakeSession,
) -> None:
    session.progress = EmbeddingProgress(unindexed=3)
    ai, model = window.ai, window.model
    service = MetadataService(model.library)
    asset_id = model.asset(1).id
    before = service.read([asset_id])
    window.search.ai.click()
    wait_for(ai.index.isEnabled)
    assert not ai.suggest.isEnabled()
    window.grid.selectAll()
    assert not ai.suggest.isEnabled()
    window.grid.clearSelection()
    window.grid.setCurrentIndex(model.index(1))
    wait_for(ai.suggest.isEnabled)
    assert not ai.similar.isEnabled()
    ai.suggest.click()
    wait_for(lambda: window.tag_dialog is not None)
    dialog = window.tag_dialog
    assert dialog is not None and dialog.asset_id == session.tag_requests[-1][1] == asset_id
    assert get_ident() not in session.workers
    assert tuple(dialog.choices) == ("帆船", "日落")
    assert not any(choice.isChecked() for choice in dialog.choices.values())
    assert not dialog.save.isEnabled()
    dialog.choices["日落"].click()
    assert dialog.save.isEnabled()
    assert service.read([asset_id]) == before
    dialog.cancel.click()
    wait_for(lambda: window.tag_dialog is None and not window._busy)
    assert service.read([asset_id]) == before


def test_tag_save_retry_appends_only_confirmed_tags_and_refreshes_filters(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ai, model = window.ai, window.model
    selected = model.asset(0).id
    service = MetadataService(model.library)
    service.update([selected], MetadataPatch(add_tags=("手动",), rating=4, note="保留"))
    original = MetadataService.add_suggested_tags
    attempts: list[tuple[UUID, tuple[str, ...], bool, int]] = []

    def fail_once(
        self: MetadataService, asset_id: UUID, names: tuple[str, ...], *, confirmed: bool = False,
    ) -> int:
        attempts.append((asset_id, names, confirmed, get_ident()))
        if len(attempts) == 1:
            raise LibraryError("模拟写入失败")
        return original(self, asset_id, names, confirmed=confirmed)

    monkeypatch.setattr(MetadataService, "add_suggested_tags", fail_once)
    window.grid.setCurrentIndex(model.index(0))
    window.search.ai.click()
    wait_for(ai.suggest.isEnabled)
    ai.suggest.click()
    wait_for(lambda: window.tag_dialog is not None)
    dialog = window.tag_dialog
    assert dialog is not None
    dialog.choices["帆船"].click()
    dialog.save.click()
    wait_for(dialog.error.isVisible)
    assert "模拟写入失败" in dialog.error.text()
    assert dialog.choices["帆船"].isChecked() and dialog.save.isEnabled()
    assert service.read([selected]).tags == ("手动",)
    service.update([selected], MetadataPatch(add_tags=("其他窗口",)))
    dialog.save.click()
    tag = window.search.tag
    wait_for(lambda: window.tag_dialog is None and tag.findData("帆船") > 0)
    assert len(attempts) == 2
    for asset_id, names, confirmed, worker in attempts:
        assert (asset_id, names, confirmed) == (selected, ("帆船",), True)
        assert worker != get_ident()
    saved = service.read([selected])
    assert set(saved.tags) == {"手动", "其他窗口", "帆船"}
    assert (saved.rating, saved.note) == (4, "保留")
    tag.setCurrentIndex(tag.findData("帆船"))
    wait_for(lambda: model.rowCount() == 1)
    assert model.asset(0).id == selected


@pytest.mark.parametrize("action", ["cancel", "selection", "switch", "duplicates"])
def test_discard_late_tag_suggestions(
    window: MainWindow, session: FakeSession, tmp_path: Path, action: str,
) -> None:
    session.release.clear()
    ai, model = window.ai, window.model
    library = model.library
    window.grid.setCurrentIndex(model.index(0))
    window.search.ai.click()
    wait_for(ai.suggest.isEnabled)
    ai.suggest.click()
    wait_for(session.started.is_set)
    if action == "cancel":
        ai.cancel.click()
    elif action == "selection":
        window.grid.setCurrentIndex(model.index(1))
    elif action == "duplicates":
        window.header.duplicates.click()
        assert window.duplicates is not None
        assert "已取消标签建议" in ai.status.text()
        window.duplicates.reject()
    else:
        window.open_library(tmp_path / "新库", create=True)
        wait_for(lambda: model.library.root == tmp_path / "新库")
    stop = session.tag_requests[-1][2]
    assert stop is not None and stop.is_set()
    session.release.set()
    wait_for(ai.tasks.idle)
    QApplication.processEvents()
    assert window.tag_dialog is None and not MetadataService(library).list_tags()


def test_tag_oom_cpu_retry_with_no_new_tags(window: MainWindow, session: FakeSession) -> None:
    ai = window.ai
    window.grid.setCurrentIndex(window.model.index(0))
    window.search.ai.click()
    wait_for(ai.suggest.isEnabled)
    session.error = DeviceUnavailableError("显存不足")
    ai.suggest.click()
    wait_for(ai.cpu.isVisible)
    assert window.tag_dialog is None and "显存不足" in ai.status.text()
    session.error = None
    session.suggestions = ()
    ai.cpu.click()
    wait_for(ai.suggest.isEnabled)
    ai.suggest.click()
    wait_for(lambda: "没有新的可选标签" in ai.status.text())
    assert session.tag_requests[-1][0].device == "cpu"
    assert window.tag_dialog is None and not MetadataService(window.model.library).list_tags()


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
    assert ai.index.isEnabled() and ai.submit.isEnabled()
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
    assert "自动补齐" in ai.status.text()
    assert ai.submit.isEnabled() and not ai.similar.isEnabled() and not ai.file.isEnabled()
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


@pytest.mark.parametrize("completed", [0, 2])
def test_text_search_indexes_pending_once(
    window: MainWindow, session: FakeSession, monkeypatch: pytest.MonkeyPatch, completed: int,
) -> None:
    session.progress = EmbeddingProgress(completed=completed, unindexed=3 - completed)
    attempts = []

    def index(self, library, settings, *, retry, cancel, on_progress):
        attempts.append((retry, get_ident()))
        session.progress = EmbeddingProgress(completed=3)
        on_progress(session.progress)
        return session.progress

    monkeypatch.setattr(AISession, "index", index)
    start_search(window)
    wait_for(lambda: window.model.ranked and window.model.rowCount() == 3)
    assert session.queries[0][1] == "暖色的傍晚"
    window.ai.submit.click()
    wait_for(lambda: len(session.queries) == 2)
    assert attempts == [(False, session.workers[0])] and session.workers[0] != get_ident()


def test_cancel_automatic_index_does_not_search(
    window: MainWindow, session: FakeSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session.progress = EmbeddingProgress(unindexed=3)
    session.release.clear()

    def index(self: AISession, library: Library, settings: AISettings, *, retry: bool,
              cancel: Event, on_progress: Callable[[EmbeddingProgress], None]) -> EmbeddingProgress:
        session.progress = EmbeddingProgress(completed=1, unindexed=2)
        on_progress(session.progress)
        assert session.release.wait(10)
        assert cancel.is_set()
        return session.progress

    monkeypatch.setattr(AISession, "index", index)
    start_search(window)
    wait_for(lambda: window.ai.bar.isVisible() and window.ai.bar.value() == 1)
    window.ai.cancel.click()
    session.release.set()
    wait_for(lambda: window.ai.submit.isEnabled() and window.ai.tasks.idle())
    assert not session.queries and "1 / 3" in window.ai.status.text()
    assert not window.model.ranked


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
