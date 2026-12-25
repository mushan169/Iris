"""Follow a website into the current library without opening a browser or changing the main view."""

from pathlib import Path
from threading import Event, get_ident
from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest

from iris.services import LibraryService, MetadataPatch, MetadataService
from iris.services.resource_links import Link
from iris.services.resource_sources import SourceService
from iris.services.resources import Resource, catalog
from iris.ui.main_window import MainWindow
from iris.ui.resource_page import ResourcePage
from test_desktop import app, metadata_window, wait_for, window
from test_resource_navigation import enter


def test_source_preview_returns_to_filtered_directory_and_unsaved_draft(
    monkeypatch: pytest.MonkeyPatch, metadata_window: MainWindow,
) -> None:
    browser = metadata_window
    browser.resize(840, 520)
    opened = Mock(return_value=True)
    monkeypatch.setattr(QDesktopServices, "openUrl", opened)
    monkeypatch.setattr(ResourcePage, "LIMIT", 6)
    original, linked = browser.model.asset(0), browser.model.asset(1)
    metadata = MetadataService(browser.model.library)
    metadata.update((linked.id,), MetadataPatch(source_url="https://www.example.org/work/1"))
    editor = browser.metadata
    monkeypatch.setattr(editor, "can_discard", lambda: True)
    browser.folders.edit_info.click()
    wait_for(editor.isVisible)
    editor.source.input.setText("https://example.org/draft")
    draft = editor.changes()
    page = enter(browser)
    # This fixture has an in-memory directory. Use multiple pages on the same host.
    for i in range(12):
        page.service.save(Link(Resource(f"速写 {i}", f"https://example.org/{i}", "练习", "人物")))
    page.reload.click()
    wait_for(lambda: not page.busy)
    page.tabs.button(3).click()
    tree = page.sidebar.categories
    tree.setCurrentItem(tree.topLevelItem(tree.topLevelItemCount() - 1))
    page.search.setText("速写")
    page.next.click()
    bar = page.grid.verticalScrollBar()
    wait_for(lambda: bar.maximum() > 0 and page.grid.cards[-1].sources.isEnabled())
    bar.setValue(bar.maximum())
    scroll = bar.value()
    card = page.grid.cards[-1]
    assert all(item.sources.text() == "1 张" for item in page.grid.cards)
    assert card.rect().contains(card.sources.geometry())
    assert not card.sources.geometry().intersects(card.open.geometry())
    QTest.mouseClick(card.sources, Qt.MouseButton.LeftButton)
    gallery = browser.source_gallery
    wait_for(lambda: gallery.grid.isVisible() and gallery.model.rowCount() == 1)
    assert gallery.model.asset(0).id == linked.id and gallery.model.total == 1
    assert not browser.grid.isVisible() and not editor.isVisible()
    grid = gallery.grid
    point = grid.visualRect(gallery.model.index(0)).center()
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=point)
    wait_for(lambda: gallery.preview.isVisible() and gallery.preview.actual.isEnabled())
    QTest.keyClick(gallery.preview, Qt.Key.Key_Escape)
    wait_for(grid.isVisible)
    QTest.keyClick(grid, Qt.Key.Key_Escape)
    wait_for(page.isVisible)
    assert page.tabs.checkedId() == 3 and page.sidebar.selected == "练习"
    assert page.search.text() == "速写" and page.page_label.text() == "2 / 2"
    assert bar.value() == scroll and page.grid.cards[-1].link == card.link
    assert not page.directory.recent
    opened.assert_not_called()
    page.back.click()
    wait_for(editor.isVisible)
    assert editor.changes() == draft and browser._selected_ids() == (original.id,)
    assert not metadata.read((original.id,)).source_url
    editor.cancel.click()


def test_source_refresh_and_library_switch_invalidate_cached_cards(
    metadata_window: MainWindow, tmp_path: Path,
) -> None:
    browser = metadata_window
    metadata = MetadataService(browser.model.library)
    ids = tuple(browser.model.asset(i).id for i in range(2))
    site = catalog()[0]
    metadata.update(ids, MetadataPatch(source_url=site.url))
    page = enter(browser)
    wait_for(lambda: page.grid.cards[0].sources.isEnabled())
    assert page.grid.cards[0].sources.text() == "2 张"
    page.grid.cards[0].sources.click()
    gallery = browser.source_gallery
    wait_for(lambda: gallery.grid.isVisible() and gallery.model.rowCount() == 2)
    metadata.update(ids[:1], MetadataPatch(source_url=""))
    QTest.keyClick(gallery.grid, Qt.Key.Key_F5)
    wait_for(lambda: gallery.model.rowCount() == gallery.model.total == 1)
    assert gallery.model.asset(0).id == ids[1]
    gallery.back.click()
    wait_for(lambda: page.isVisible() and page.grid.cards[0].sources.text() == "1 张")
    page.grid.cards[0].sources.click()
    wait_for(gallery.grid.isVisible)
    empty = LibraryService().create(tmp_path / "空库")
    browser.open_library(empty.root)
    wait_for(lambda: browser.model.library == empty and not browser._busy)
    assert not gallery.isVisible()
    page = enter(browser)
    page.search.setText(site.domain)
    wait_for(lambda: page.grid.cards[0].sources.text() == "0 张")
    assert not page.grid.cards[0].sources.isEnabled()


def test_failed_count_keeps_directory_available_and_retry_distinguishes_zero(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workers = []

    def fail(service: SourceService) -> dict[str, int]:
        workers.append(get_ident())
        raise OSError("private/path")

    with monkeypatch.context() as patch:
        patch.setattr(SourceService, "counts", fail)
        page = enter(metadata_window)
        wait_for(page.source_error.isVisible)
        assert workers and get_ident() not in workers
        assert "private/path" not in page.source_error.toolTip()
        page.search.setText(catalog()[0].domain)
        card = page.grid.cards[0]
        assert card.sources.text() == "—" and not card.sources.isEnabled()
        assert card.open.isEnabled() and card.star.isEnabled()
    QTest.keyClick(page.search, Qt.Key.Key_F5)
    wait_for(lambda: not page.busy and page.grid.cards[0].sources.text() == "0 张")
    assert not page.source_error.isVisible() and page.search.text() == catalog()[0].domain


def test_gallery_retry_handles_last_source_removed_after_directory_loaded(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = metadata_window
    metadata = MetadataService(browser.model.library)
    ids = (browser.model.asset(0).id,)
    metadata.update(ids, MetadataPatch(source_url=catalog()[0].url))
    page = enter(browser)
    wait_for(lambda: page.grid.cards[0].sources.isEnabled())
    with monkeypatch.context() as patch:
        patch.setattr(SourceService, "list_assets", Mock(side_effect=OSError("private/path")))
        page.grid.cards[0].sources.click()
        gallery = browser.source_gallery
        wait_for(lambda: gallery.message.isVisible() and gallery.refresh.isEnabled())
        assert "F5" in gallery.message.text() and "private/path" not in gallery.message.text()
    metadata.update(ids, MetadataPatch(source_url=""))
    gallery.refresh.click()
    wait_for(lambda: gallery.refresh.isEnabled() and "0 张" in gallery.total.text())
    assert gallery.message.isVisible() and not gallery.grid.isVisible()
    gallery.back.click()
    wait_for(lambda: page.isVisible() and page.grid.cards[0].sources.text() == "0 张")


def test_late_source_result_cannot_replace_another_library(
    metadata_window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = metadata_window
    first = browser.model.library
    second = LibraryService().create(tmp_path / "新库")
    started, release = Event(), Event()
    counts = SourceService.counts

    def delayed(service: SourceService) -> dict[str, int]:
        if service.library == first:
            started.set()
            assert release.wait(5)
            return {catalog()[0].domain: 12}
        return counts(service)

    monkeypatch.setattr(SourceService, "counts", delayed)
    try:
        page = enter(browser)
        wait_for(started.is_set)
        browser.open_library(second.root)
        wait_for(lambda: browser.model.library == second and not browser._busy)
        assert enter(browser) is page
        card = page.grid.cards[0]
        assert not card.sources.isEnabled()
        seen = []
        page.source_tasks.finished.connect(
            lambda *_: seen.append(card.sources.text()), Qt.ConnectionType.QueuedConnection,
        )
    finally:
        release.set()
    wait_for(lambda: len(seen) == 2 and card.sources.text() == "0 张")
    assert "12 张" not in seen and not card.sources.isEnabled()
