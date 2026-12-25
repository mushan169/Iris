"""Topic shortcuts reuse the user's directory and leave live tool editors intact."""

from threading import Event
from unittest.mock import Mock

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.services.resource_links import Directory, Link, LinkService, ResourceTopic
from iris.services.resources import Resource
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow
from iris.ui.resource_page import ResourcePage
from test_board_desktop import loaded, save
from test_palette_manager_desktop import close_manager, library, manage, session, submit, wait_for, window
from test_resource_navigation import enter


def tool_page(window: MainWindow, topic: ResourceTopic) -> ResourcePage:
    dialog = window.tool_resources
    assert dialog is not None and dialog.isVisible() and dialog.isModal()
    page = dialog.page
    wait_for(lambda: not page.busy)
    assert page.topic == topic and page.title.text().startswith(topic)
    assert page.grid.cards and not page.sidebar.isVisible() and not page.add.isVisible()
    assert not any(card.sources.isVisible() for card in page.grid.cards)
    dialog.resize(528, 400)
    QApplication.processEvents()
    assert page.grid.columns == 1 and page.back.width() >= page.back.sizeHint().width()
    assert all(page.rect().contains(tab.geometry()) for tab in page.tabs.buttons())
    return page


def test_palette_topic_shared_favorites_and_draft(
    window: MainWindow, session: DesktopSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = Mock(return_value=True)
    monkeypatch.setattr(QDesktopServices, "openUrl", opened)
    url = "https://example.org/sea"
    directory = LinkService(session.path.with_name("resources.json"))
    directory.save(Link(Resource("海岸", url, "风景", "日落"), tags=("配色",)))
    manager = manage(window)
    manager.resize(820, 520)
    manager.new_palette.click()
    submit(manager, "写生")
    manager.add.click()
    manager.editor.name.setText("薄雾")
    manager.editor.value.setText("#aabbcc")
    key = manager.catalog.current.id
    QApplication.processEvents()
    assert manager.width() == 820 and manager.resources.isVisible()
    assert manager.resources.width() >= manager.resources.sizeHint().width()
    QTest.mouseClick(manager.resources, Qt.MouseButton.LeftButton)
    page = tool_page(window, ResourceTopic.COLORS)
    names = [card.link.resource.name for card in page.grid.cards]
    assert names.index("海岸") < names.index("CSP 色板")
    assert "中国色" in names and "CSP 姿势" not in names
    page.search.setText("海岸")
    QTest.keyClick(page.search, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert page.search.selectedText() == "海岸"
    card, = page.grid.cards
    card.star.click()
    wait_for(lambda: not page.busy)
    opened.assert_not_called()
    page.grid.cards[0].open.click()
    wait_for(lambda: not page.busy)
    opened.assert_called_once_with(QUrl(url))
    QTest.keyClick(page.search, Qt.Key.Key_Escape)
    wait_for(lambda: window.tool_resources is None)
    assert window.palette_manager is manager and manager.catalog.current.id == manager.target_id == key
    assert manager.editor.mode == "add" and manager.editor.name.text() == "薄雾"
    assert manager.editor.value.text() == "#aabbcc" and manager.grid.count() == 0
    submit(manager)
    assert manager.catalog.swatches[0].hex == "#AABBCC"
    close_manager(window)
    primary = enter(window)
    assert primary.directory.find(url).favorite and primary.directory.recent == (url,)
    assert not primary.search.text() and len(primary.grid.cards) > len(names)


@pytest.mark.parametrize(("topic", "first", "missing"), [
    (ResourceTopic.POSES, "PoseMy.Art", "FilmGrab"),
    (ResourceTopic.LIGHT, "FilmGrab", "PoseMy.Art"),
])
def test_board_shortcuts_preserve_layout_and_open_main_directory(
    window: MainWindow, topic: ResourceTopic, first: str, missing: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened = Mock()
    monkeypatch.setattr(QDesktopServices, "openUrl", opened)
    window.folders.boards.click()
    board = window.boards
    monkeypatch.setattr(board, "_discard", lambda: True)
    wait_for(lambda: board.board is not None and loaded(board))
    piece, = board.canvas.ordered()
    piece.setSelected(True)
    board.left.click()
    board.name.setText("构图草稿")
    board.canvas.scale(1.35, 1.35)
    before, view = piece.snapshot(), board.canvas.viewportTransform()
    assert board._dirty and not board.board.revision
    primary = enter(window)
    primary.search.setText(first)
    board.menu_button.click()
    action = next(action for action in board.menu.actions() if action.text() == topic)
    board.menu.hide()
    action.trigger()
    page = tool_page(window, topic)
    names = [card.link.resource.name for card in page.grid.cards]
    assert first in names and missing not in names
    assert not page.search.text()
    page.search.setText(first)
    page.grid.cards[0].star.click()
    wait_for(lambda: not page.busy)
    page.back.click()
    wait_for(lambda: window.tool_resources is None and not primary.busy)
    assert primary.isVisible() and primary.search.text() == first and primary.grid.cards[0].link.favorite
    assert board.name.text() == "构图草稿" and board._dirty and not board.board.revision
    assert piece.isSelected() and piece.snapshot() == before and board.canvas.viewportTransform() == view
    assert not primary.directory.recent
    opened.assert_not_called()
    assert save(board).items == (before,)


@pytest.mark.parametrize("fail", [False, True])
def test_return_waits_for_submitted_favorite(
    window: MainWindow, session: DesktopSession, monkeypatch: pytest.MonkeyPatch, fail: bool,
) -> None:
    manager = manage(window)
    manager.resources.click()
    page = tool_page(window, ResourceTopic.COLORS)
    waiting, resume = Event(), Event()
    original = page.service.favorite

    def delayed(url: str) -> Directory:
        waiting.set()
        assert resume.wait(6)
        if fail:
            raise OSError
        return original(url)

    monkeypatch.setattr(page.service, "favorite", delayed)
    card = page.grid.cards[0]
    url = card.link.resource.url
    try:
        card.star.click()
        wait_for(waiting.is_set)
        page.back.click()
        assert window.tool_resources is not None and page.busy
    finally:
        resume.set()
    if fail:
        wait_for(lambda: not page.busy and page.isEnabled())
        assert page.isVisible() and page.status.text() and not page.directory.find(url).favorite
        monkeypatch.setattr(page.service, "favorite", original)
        page.grid.cards[0].star.click()
        wait_for(lambda: not page.busy)
        page.back.click()
    wait_for(lambda: window.tool_resources is None)
    directory = LinkService(session.path.with_name("resources.json")).load()
    assert directory.find(url).favorite
