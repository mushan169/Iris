"""Exercise artist edits, local links and profile isolation with real Qt event delivery."""

from pathlib import Path
from threading import Event, get_ident
from unittest.mock import Mock
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from iris.domain.library import LibraryError
from iris.domain.saved_palettes import NewPalette
from iris.services import AssetService, LibraryService, TrashService
from iris.services.artists import Artist, ArtistService
from iris.services.saved_palettes import SavedPaletteService
from iris.ui.artists import ArtistDialog
from iris.ui.main_window import MainWindow
from test_desktop import app, metadata_window, wait_for, window
from test_resource_navigation import enter
from test_resource_page import desktop


@pytest.fixture(autouse=True)
def confirm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)


def show_artists(browser: MainWindow) -> ArtistDialog:
    page = browser.resources if browser.folders.resources.isChecked() else enter(browser)
    page.sidebar.artists.click()
    dialog = browser.artist_dialog
    assert dialog
    wait_for(lambda: dialog.isVisible() and not dialog.busy)
    return dialog


def save(dialog: ArtistDialog) -> None:
    assert dialog.save.isEnabled()
    dialog.save.click()
    wait_for(lambda: not dialog.busy)
    assert not dialog.save.isEnabled(), dialog.status.text()


def test_associate_selected_search_preview_palette_and_reopen(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = metadata_window
    browser.resize(840, 520)
    library = browser.model.library
    selected = browser._selected_ids()
    palettes = SavedPaletteService(library)
    palette = palettes.create_palette(NewPalette("秋色")).current
    palettes.add_color(palette, "#FDCE76")
    page = enter(browser)
    page.search.setText("手部")
    opened = Mock(return_value=True)
    monkeypatch.setattr(QDesktopServices, "openUrl", opened)
    dialog = show_artists(browser)
    dialog.resize(760, 480)
    dialog.name.setText("风铃")
    dialog.note.setPlainText("黄昏\n冷暖关系")
    dialog.urls.setPlainText("https://example.org/画师\nhttps://example.org/user/2")
    dialog.tabs.setCurrentIndex(1)
    works = dialog.works
    works.from_main.click()
    wait_for(lambda: works.model.total == 1)
    assert works.ids == selected
    works.pick.click()
    works.search.setText("光影0")
    wait_for(lambda: works.model.total == 1 and works.model.asset(0).image.name == "光影0.png")
    works.grid.setCurrentIndex(works.model.index(0))
    works.apply.click()
    wait_for(lambda: works.model.total == 2)
    assert len(works.ids) == 2
    works.grid.setCurrentIndex(works.model.index(1))
    QTest.keyClick(works.grid, Qt.Key.Key_Space)
    wait_for(lambda: dialog.preview.isVisible() and dialog.preview.actual.isEnabled())
    assert dialog.preview.row == 1 and not dialog.preview.region_button.isVisible()
    QTest.keyClick(dialog.preview, Qt.Key.Key_Escape)
    wait_for(works.grid.isVisible)
    dialog.tabs.setCurrentIndex(2)
    dialog.palettes.setCurrentRow(0)
    QTest.keyClick(dialog.palettes, Qt.Key.Key_Space)
    assert dialog.palettes.item(0).checkState() == Qt.CheckState.Checked
    dialog.find_palette.setText("不存在")
    assert dialog.palettes.item(0).isHidden()
    assert browser.artist_service.load(library) == ()
    dialog.search.setText("没有匹配")
    save(dialog)
    artist, = browser.artist_service.load(library)
    assert artist.asset_ids == works.ids and artist.palette_ids == (palette.id,)
    assert artist.note == "黄昏\n冷暖关系" and len(artist.urls) == 2
    dialog.reject()
    wait_for(lambda: browser.artist_dialog is None)
    dialog = show_artists(browser)
    assert dialog._draft() == artist
    assert not opened.called
    QTest.keyClick(dialog.urls, Qt.Key.Key_Down)
    dialog.open_url.click()
    opened.assert_called_once_with(QUrl(artist.urls[1]))
    assert not page.directory.recent
    dialog.tabs.setCurrentIndex(1)
    wait_for(lambda: dialog.works.model.total == 2)
    dialog.works.grid.setCurrentIndex(dialog.works.model.index(0))
    dialog.works.apply.click()
    dialog.palettes.item(0).setCheckState(Qt.CheckState.Unchecked)
    save(dialog)
    updated, = browser.artist_service.load(library)
    assert updated.asset_ids == artist.asset_ids[1:] and not updated.palette_ids
    dialog.remove.click()
    wait_for(lambda: not dialog.busy)
    assert not dialog.names.count() and not browser.artist_service.load(library)
    dialog.reject()
    wait_for(lambda: browser.artist_dialog is None)
    assert page.search.text() == "手部" and browser._selected_ids() == selected
    assert AssetService(library).list_assets().total == 2
    assert palettes.catalog().current.id == palette.id


def test_discard_prompt_and_invalid_links_leave_draft(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = metadata_window
    dialog = show_artists(browser)
    dialog.name.setText("山")
    dialog.urls.setPlainText("https://example.org/a")
    save(dialog)
    dialog.new.click()
    dialog.name.setText("山")
    opened = Mock(return_value=False)
    monkeypatch.setattr(QDesktopServices, "openUrl", opened)
    dialog.urls.setPlainText("https://user:pass@example.org/secret")
    dialog.open_url.click()
    dialog.save.click()
    wait_for(lambda: not dialog.busy)
    assert "HTTP" in dialog.status.text() and not opened.called
    assert dialog.names.count() == 1
    dialog.urls.setPlainText("https://example.org/b")
    dialog.open_url.click()
    assert "失败" in dialog.status.text() and opened.call_count == 1
    with monkeypatch.context() as patch:
        patch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
        dialog.names.setCurrentRow(0)
        dialog.reject()
        assert dialog.isVisible() and dialog.urls.toPlainText().endswith("/b")
    save(dialog)
    assert dialog.names.count() == 2
    assert dialog.names.item(0).text() != dialog.names.item(1).text()
    dialog.search.setText("/a")
    assert dialog.names.item(1).isHidden() and not dialog.names.item(0).isHidden()
    dialog.names.setCurrentRow(0)
    assert dialog.urls.toPlainText().endswith("/a")


def test_missing_works_and_palettes_require_explicit_unlink(metadata_window: MainWindow) -> None:
    browser = metadata_window
    library = browser.model.library
    palettes = SavedPaletteService(library)
    palette = palettes.create_palette(NewPalette("星光")).current
    artist = Artist(uuid4(), "月", asset_ids=browser._selected_ids(), palette_ids=(palette.id,))
    browser.artist_service.save(library, artist, new=True)
    trash = TrashService(library)
    trash.move_to_trash(artist.asset_ids)
    palettes.delete_palette(palette, confirmed=True)
    dialog = show_artists(browser)
    dialog.tabs.setCurrentIndex(1)
    wait_for(dialog.works.unavailable.isVisible)
    assert not dialog.works.model.total
    assert "不可用" in dialog.palettes.item(0).text()
    dialog.name.setText("月光")
    save(dialog)
    assert dialog._draft().asset_ids and dialog._draft().palette_ids
    trash.restore(artist.asset_ids)
    dialog.reload.click()
    wait_for(lambda: not dialog.busy and dialog.works.model.total == 1)
    assert dialog.works.model.asset(0).id == artist.asset_ids[0]
    trash.move_to_trash(artist.asset_ids)
    dialog.reload.click()
    wait_for(lambda: not dialog.busy and not dialog.works.unavailable.isHidden())
    dialog.works.unavailable.click()
    dialog.palettes.item(0).setCheckState(Qt.CheckState.Unchecked)
    save(dialog)
    assert not dialog._draft().asset_ids and not dialog._draft().palette_ids


def test_corrupt_profile_reload_and_cross_library_restart(app: QApplication, tmp_path: Path) -> None:
    path = tmp_path / "本机用户" / "artists.json"
    with desktop(tmp_path) as browser:
        first = browser.model.library
        target = SavedPaletteService(first).create_palette(NewPalette("月")).current
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"broken")
        dialog = show_artists(browser)
        assert not dialog.save.isEnabled() and not dialog.name.isEnabled() and dialog.status.text()
        assert path.read_bytes() == b"broken"
        path.unlink()
        dialog.reload.click()
        wait_for(lambda: not dialog.busy)
        dialog.name.setText("云")
        dialog.palettes.item(0).setCheckState(Qt.CheckState.Checked)
        save(dialog)
        dialog.reject()
        wait_for(lambda: browser.artist_dialog is None)
        other = LibraryService().create(tmp_path / "素材二")
        browser.open_library(other.root)
        wait_for(lambda: browser.model.library == other and not browser._busy)
        dialog = show_artists(browser)
        assert dialog.name.text() == "云" and not dialog._draft().palette_ids
        dialog.note.setPlainText("跨库备注")
        save(dialog)
    with desktop(tmp_path) as browser:
        browser.open_library(first.root)
        wait_for(lambda: browser.model.library == first and not browser._busy)
        restored = show_artists(browser)._draft()
        assert restored.note == "跨库备注" and restored.palette_ids == (target.id,)


def test_failed_write_keeps_draft_and_exit_waits_for_worker(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = metadata_window
    dialog = show_artists(browser)
    dialog.name.setText("云")
    started, release = Event(), Event()
    original = ArtistService.save
    calls = []

    def slow(*args, **kwargs):
        calls.append(get_ident())
        if len(calls) == 1:
            raise LibraryError("写入失败")
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(ArtistService, "save", slow)
    dialog.save.click()
    wait_for(lambda: not dialog.busy)
    assert dialog.status.text() == "写入失败" and dialog.name.text() == "云"
    dialog.save.click()
    try:
        wait_for(started.is_set)
        assert not browser.close() and browser.isVisible()
    finally:
        release.set()
    wait_for(lambda: not browser.isVisible())
    assert get_ident() not in calls
    assert browser.artist_service.load(browser.model.library)[0].name == "云"
