"""Drive the artist directory from the asset menu through the actual modal dialogs."""

import json
from pathlib import Path
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from iris.services.artists import Artist, ArtistService
from iris.ui.artist_import import ArtistImportDialog
from iris.ui.artist_matching import ArtistMatchingDialog
from iris.ui.artists import ArtistDialog
from iris.ui.main_window import MainWindow
from test_artist_matching import new_work
from test_desktop import app, wait_for


def _click_card(dialog: ArtistDialog, row: int) -> None:
    cards = dialog.names
    cards.scrollToItem(cards.item(row))
    wait_for(lambda: cards.visualItemRect(cards.item(row)).isValid())
    QTest.mouseClick(cards.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     cards.visualItemRect(cards.item(row)).center())
    wait_for(lambda: dialog.pages.currentWidget() is dialog.detail)


def test_asset_menu_to_folder_review_matching_and_cover(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = MainWindow()
    browser.show()
    browser.open_library(tmp_path / "art.irislib", create=True)
    wait_for(lambda: browser.model.library is not None and not browser._busy)
    library = browser.model.library
    uid = new_work(library, 12, "https://x.com/river/status/159")
    browser.refresh()
    wait_for(lambda: browser.model.rowCount() == 1)
    browser.grid.setCurrentIndex(browser.model.index(0))
    folder = tmp_path / "作者资料"
    folder.mkdir()
    data = {"format": "iris.following-review", "version": 1, "accounts": [
        {"handle": "River", "name_suggestion": "海风", "x_id": "923", "category": "绘画",
         "works": [{"url": "https://x.com/River/status/159"}]},
        {"handle": "April", "name_suggestion": "四月", "category": "绘画"},
    ]}
    (folder / "画师资料.json").write_text(json.dumps(data), encoding="utf8")
    browser.asset_menu.artists.trigger()
    dialog = browser.artist_dialog
    assert dialog
    try:
        wait_for(lambda: dialog.isVisible() and not dialog.busy)
        assert dialog.empty.isVisible()
        dialog.start.click()
        preview = dialog._child
        assert isinstance(preview, ArtistImportDialog)
        preview.open_folder(folder)
        wait_for(lambda: not preview.busy)
        preview.select_visible.click()
        preview.apply.click()
        wait_for(lambda: dialog._child is None and not dialog.busy)
        assert dialog.names.count() == 2 and "2 位" in dialog.status.text()
        dialog.match.click()
        matching = dialog._child
        assert isinstance(matching, ArtistMatchingDialog)
        wait_for(lambda: not matching.busy)
        assert matching.scope.currentData() == (uid,)
        matching.toggle.click()
        matching.apply.click()
        wait_for(lambda: dialog._child is None and not dialog.busy)
        assert "1 张" in dialog.status.text()
        dialog.scope.setCurrentIndex(1)
        assert not dialog.names.item(0).isHidden() and dialog.names.item(1).isHidden()
        _click_card(dialog, 0)
        wait_for(lambda: dialog.works.model.total == 1 and not dialog.art._requests)
        assert dialog.works.ids == (uid,)
        assert dialog.art.images(dialog._draft())[1] is not None
        assert dialog.links[0].text() == "X"
        dialog.tabs.setCurrentIndex(0)
        dialog.name.setText("海风 · 春")
        dialog.save.click()
        wait_for(lambda: not dialog.busy)
        first = browser.artist_service.load(library)[0]
        assert first.asset_ids == (uid,) and first.x_id == "923"
        assert first.work_urls == ("https://x.com/River/status/159",)
        dialog.back.click()
        assert dialog.gallery.isVisible() and dialog.scope.currentIndex() == 1
        dialog.scope.setCurrentIndex(0)
        dialog.order.setCurrentIndex(1)
        assert dialog.names.item(0).text() == "四月"
        dialog.search.setText("@river")
        assert dialog.names.item(0).isHidden() and not dialog.names.item(1).isHidden()
        dialog.search.setText("unavailable")
        assert dialog.empty.isVisible()
        dialog.start.click()
        assert dialog.names.isVisible() and not dialog.search.text()
    finally:
        if dialog._child:
            dialog._child.reject()
        dialog.reject()
        wait_for(lambda: browser.artist_dialog is None)
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


def test_avatar_change_fallback_and_discard(app: QApplication, tmp_path: Path, monkeypatch) -> None:
    from PySide6.QtGui import QColor, QImage
    from iris.services import LibraryService

    service = ArtistService(tmp_path / "local" / "artists.json")
    library = LibraryService().create(tmp_path / "lib.irislib")
    artist = Artist(uuid4(), "画师", ("https://www.pixiv.net/users/156",))
    service.save(library, artist, new=True)
    source = tmp_path / "手选头像.png"
    image = QImage(56, 46, QImage.Format.Format_RGB32)
    image.fill(QColor("#8F8AEE"))
    assert image.save(str(source))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(source), ""))
    message = QMessageBox.StandardButton
    monkeypatch.setattr(QMessageBox, "question", lambda *_: message.Yes)
    parent = MainWindow()
    dialog = ArtistDialog(parent, service, library, ())
    closed = []
    dialog.finished.connect(closed.append)
    dialog.resize(744, 510)
    dialog.show()
    try:
        wait_for(lambda: not dialog.busy)
        _click_card(dialog, 0)
        dialog.portrait.click()
        wait_for(lambda: not dialog.busy and dialog.save.isEnabled())
        assert not service.snapshot(library)[0].avatar
        dialog.save.click()
        wait_for(lambda: not dialog.busy)
        key = service.load(library)[0].avatar
        assert service.avatar_bytes(key) == source.read_bytes()
        dialog.tabs.setCurrentIndex(0)
        dialog.clear_image.click()
        assert not dialog._draft().avatar and dialog.save.isEnabled()
        dialog.back.click()
        assert dialog._draft().avatar == key
        _click_card(dialog, 0)
        dialog.clear_image.click()
        dialog.save.click()
        wait_for(lambda: not dialog.busy)
        assert service.load(library) == (artist,)
        assert source.is_file()
    finally:
        dialog.reject()
        wait_for(lambda: bool(closed))
        dialog.deleteLater()
        parent.deleteLater()
        app.processEvents()
