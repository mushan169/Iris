"""Exercise the real desktop website directory using isolated profiles and a fake URL handler."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from iris.services import AssetService, LibraryService
from iris.services.resource_links import Directory, Link, LinkService
from iris.services.resources import Resource, catalog
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow
from iris.ui.resource_page import ResourcePage
from test_desktop import app, wait_for
from test_resource_navigation import enter


@contextmanager
def desktop(folder: Path) -> Iterator[MainWindow]:
    session = DesktopSession(folder / "本机用户" / "session.ini")
    browser = MainWindow(session=session)
    browser.resize(840, 520)
    browser.show()
    try:
        wait_for(lambda: not browser._busy)
        if browser.model.library is None:
            browser.open_library(LibraryService().create(folder / "素材一").root)
        wait_for(lambda: browser.folders.isVisible() and not browser._busy)
        yield browser
    finally:
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        QApplication.processEvents()


def ready(page: ResourcePage) -> None:
    wait_for(lambda: not page.busy)
    assert page.directory is not None, page.status.text()


def test_offline_filter_favorite_pin_and_recent_across_libraries(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[QUrl] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url) or len(opened) > 1)
    with desktop(tmp_path) as browser:
        page = enter(browser)
        first = browser.model.library
        page.search.setText("手部")
        assert page.grid.cards and not opened
        page.language.setCurrentIndex(page.language.findData("英语"))
        page.cost.setCurrentIndex(page.cost.findData("免费"))
        assert all(card.link.resource.cost == "免费" and card.link.resource.language == "英语"
                   for card in page.grid.cards)
        card = page.grid.cards[0]
        hand = card.link.resource
        QTest.mouseClick(card.star, Qt.MouseButton.LeftButton)
        ready(page)
        assert page.directory.find(hand.url).favorite and not opened
        page.grid.cards[0].menu.actions()[0].trigger()
        ready(page)
        page.reset.click()
        assert page.grid.cards[0].link.pinned and not opened
        page.search.setText(hand.domain.upper())
        assert page.grid.cards[0].link.resource.url == hand.url
        page.tabs.button(1).click()
        assert len(page.grid.cards) == 1
        QTest.mouseClick(page.grid.cards[0].open, Qt.MouseButton.LeftButton)
        assert "失败" in page.status.text() and not page.directory.recent
        assert page.directory.find(hand.url).favorite
        page.grid.cards[0].open.click()
        ready(page)
        assert opened == [QUrl(hand.url), QUrl(hand.url)]
        assert page.directory.recent == (hand.url,)
        second = LibraryService().create(tmp_path / "素材二")
        browser.open_library(second.root)
        wait_for(lambda: browser.model.library == second and not browser._busy)
        assert not page.isVisible()
        assert enter(browser) is page
        page.tabs.button(2).click()
        assert page.grid.cards[0].link.resource == hand
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
        page.clear_recent.click()
        ready(page)
        assert page.empty.isVisible() and not page.directory.recent
    with desktop(tmp_path) as restarted:
        page = enter(restarted)
        assert page.directory.find(hand.url).favorite and page.directory.find(hand.url).pinned
        assert not page.directory.recent and len(opened) == 2
        for library in (first, second):
            assert AssetService(library).list_assets().total == 0
            assert not (library.root / "resources.json").exists()


def test_edit_custom_website_duplicate_import_and_export(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = tmp_path / "我的收藏.json"
    source = tmp_path / "待导入.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(out), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(source), ""))
    custom = Link(Resource("网站" * 48, "https://example.org/brush", "练习资源", "线稿"),
                  ("素描练习",), "我的备注", custom=True)
    incoming = Link(Resource("色板", "https://example.org/palette", "练习资源", "配色"), custom=True)
    other = LinkService(None)
    other.save(Link(custom.resource, note="其他备注", custom=True))
    other.save(incoming)
    other.export_file(source)
    with desktop(tmp_path) as browser:
        page = enter(browser)
        page.add.click()
        editor = page.editor
        editor.name.setText(custom.resource.name)
        editor.url.setText(custom.resource.url)
        editor.category.setEditText(custom.resource.category)
        editor.purpose.setText(custom.resource.purpose)
        editor.tags.setText(custom.tags[0])
        editor.note.setPlainText(custom.note)
        editor.confirm.click()
        ready(page)
        assert page.tabs.checkedId() == 3
        page.search.setText("素描练习")
        assert len(page.grid.cards) == 1
        card = page.grid.cards[0]
        QApplication.processEvents()
        assert card.name.text().endswith("…")
        assert card.open.isVisible() and card.star.isVisible() and not card.star.geometry().intersects(
            card.open.geometry())
        assert card.rect().contains(card.star.geometry()) and card.rect().contains(card.open.geometry())
        page.sidebar.save_file.click()
        ready(page)
        exported = json.loads(out.read_text(encoding="utf-8"))
        assert len(exported["links"]) == 1 and "recent" not in exported
        profile = tmp_path / "本机用户" / "resources.json"
        before = profile.read_bytes()
        page.sidebar.load_file.click()
        ready(page)
        assert page.review.items.topLevelItemCount() == 2
        page.review.cancel.click()
        assert profile.read_bytes() == before
        page.sidebar.load_file.click()
        ready(page)
        assert page.review.items.topLevelItemCount() == 2
        page.review.confirm.click()
        ready(page)
        assert page.directory.find(custom.resource.url).note == "我的备注"
        page.tabs.button(3).click()
        assert [c.link for c in page.grid.cards] == [custom, incoming]
        assert not page.grid.cards[0].up.isEnabled() and page.grid.cards[1].up.isEnabled()
        page.grid.cards[1].up.trigger()
        ready(page)
        assert [c.link for c in page.grid.cards] == [incoming, custom]
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
        page.grid.cards[0].menu.actions()[-1].trigger()
        ready(page)
        assert [c.link for c in page.grid.cards] == [custom]


def test_directory_category_filters_and_paging(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ResourcePage, "LIMIT", 6)
    with desktop(tmp_path) as browser:
        page = enter(browser)
        assert page.pager.isVisible() and page.next.isEnabled()
        page.next.click()
        assert page.grid.cards[0].link.resource == catalog()[6]
        page.prev.click()
        assert page.grid.cards[0].link.resource == catalog()[0]
        categories = page.sidebar.categories
        categories.setCurrentItem(categories.topLevelItem(categories.topLevelItemCount() - 1))
        assert page.sidebar.selected == "CSP 素材"
        assert len(page.grid.cards) == 4 and not page.pager.isVisible()
        browser.resize(1410, 750)
        wait_for(lambda: page.grid.columns == 4)
        browser.resize(840, 520)
        wait_for(lambda: page.grid.columns == 2)
        assert all(card.width() >= 260 for card in page.grid.cards)
        page.search.setText("不存在的用途")
        assert page.empty.isVisible()
        page.reset.click()
        assert page.pager.isVisible() and len(page.grid.cards) == 6


def test_shutdown_waits_for_submitted_favorite(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, finish = Event(), Event()
    real_favorite = LinkService.favorite

    def slow(service: LinkService, url: str) -> Directory:
        started.set()
        assert finish.wait(6)
        return real_favorite(service, url)

    monkeypatch.setattr(LinkService, "favorite", slow)
    with desktop(tmp_path) as browser:
        page = enter(browser)
        card = page.grid.cards[0]
        url = card.link.resource.url
        card.star.click()
        try:
            wait_for(started.is_set)
            browser.close()
            assert browser.isVisible()
        finally:
            finish.set()
        wait_for(lambda: not browser.isVisible())
    assert LinkService(tmp_path / "本机用户" / "resources.json").load().find(url).favorite


def test_save_error_keeps_editor_draft(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with desktop(tmp_path) as browser:
        page = enter(browser)
        page.add.click()
        editor = page.editor
        editor.name.setText("光影练习")
        editor.url.setText("https://example.org/lighting")
        editor.category.setEditText("临摹")
        editor.note.setPlainText("日出时的投影")
        with monkeypatch.context() as patch:
            patch.setattr(page.service, "save", Mock(side_effect=OSError))
            editor.confirm.click()
            ready(page)
            assert editor.isEnabled() and editor.error.isVisible()
            assert editor.note.toPlainText() == "日出时的投影" and editor.name.text() == "光影练习"
        editor.confirm.click()
        ready(page)
        assert page.editor is None and page.grid.cards[0].link.note == "日出时的投影"


def test_invalid_profile_is_not_overwritten_and_refresh_stays_in_resources(
    app: QApplication, tmp_path: Path,
) -> None:
    with desktop(tmp_path) as browser:
        profile = tmp_path / "本机用户" / "resources.json"
        profile.write_bytes(b"invalid")
        browser.folders.resources.click()
        page = browser.resources
        wait_for(lambda: not page.busy)
        assert page.directory is None and not page.add.isEnabled() and page.status.text()
        assert profile.read_bytes() == b"invalid"
        exported = LinkService(None)
        exported.favorite(catalog()[0].url)
        fixed = tmp_path / "资料.json"
        exported.export_file(fixed)
        profile.write_bytes(fixed.read_bytes())
        QTest.keyClick(page.search, Qt.Key.Key_F5)
        ready(page)
        assert page.isVisible() and page.add.isEnabled()
        assert page.grid.cards[0].link.favorite and not browser._busy
