"""Leave the asset browser in place while navigating the local website directory."""

from pathlib import Path

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.services import ImportService, LibraryService, MetadataService
from iris.ui.main_window import MainWindow
from iris.ui.resource_page import ResourcePage
from test_desktop import app, metadata_window, wait_for, window


def enter(browser: MainWindow) -> ResourcePage:
    control = browser.folders.resources
    assert control.isVisible() and control.isEnabled()
    QTest.mouseClick(control, Qt.MouseButton.LeftButton)
    page = browser.resources
    assert page is not None
    wait_for(lambda: page.isVisible() and not page.busy)
    assert page.directory is not None and control.isChecked()
    assert page.sidebar.isVisible() and not browser.folders.library_tools.isVisible()
    assert not any(widget.isVisible() for widget in (
        browser.search, browser.details, browser.grid, browser.metadata, browser.preview, browser.footer,
    ))
    return page


@pytest.mark.parametrize("width", [840, 1140])
def test_resource_search_preserves_grid_query_selection_and_scroll(
    window: MainWindow, tmp_path: Path, width: int,
) -> None:
    window.resize(width, 520)
    library = LibraryService().create(tmp_path / "练习")
    importer = ImportService(library)
    for i in range(18):
        source = tmp_path / (f"人物{i}.png" if i else "场景.png")
        Image.new("RGB", (70, 84), (i, 100, 211)).save(source)
        assert importer.import_file(source).status == "imported"
    window.open_library(library.root)
    model, grid = window.model, window.grid
    wait_for(lambda: grid.isVisible() and model.total == 18)
    window.search.text.setText("人物")
    wait_for(lambda: model.query.text == "人物" and model.rowCount() == 17)
    grid.setCurrentIndex(model.index(0))
    grid.selectionModel().select(model.index(1), grid.selectionModel().SelectionFlag.Select)
    selection = window._selected_ids()
    assert len(selection) == 2
    bar = grid.verticalScrollBar()
    wait_for(lambda: bar.maximum() > 0)
    bar.setValue(bar.maximum() * 2 // 3)
    scroll = bar.value()
    assert scroll > 0
    details = window.details.isVisible()
    assert details == (width >= 1040)
    page = enter(window)
    assert window.width() == width
    page.search.setText("手部")
    QTest.keyClick(page.search, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert page.search.selectedText() == "手部"
    assert window.search.text.text() == model.query.text == "人物"
    page.back.click()
    wait_for(grid.isVisible)
    assert window.details.isVisible() == details and window.footer.isVisible()
    assert window._selected_ids() == selection and bar.value() == scroll
    assert model.total == 17 and window.search.text.text() == "人物"
    assert not window.folders.resources.isChecked() and window.folders.all_assets.isChecked()
    assert window.folders.library_tools.isVisible() and not page.sidebar.isVisible()


def test_navigation_preserves_unsaved_metadata_until_explicit_save(
    metadata_window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    browser = metadata_window
    browser.resize(840, 520)
    editor = browser.metadata
    monkeypatch.setattr(editor, "can_discard", lambda: True)  # avoid modal prompts on test failure
    browser.folders.edit_info.click()
    wait_for(editor.isVisible)
    original = editor.data
    editor.note.input.setPlainText("手部结构\n补充练习")
    editor.author.input.setText("测试作者")
    editor.tags.entry.setText("手势")
    changes = editor.changes()
    page = enter(browser)
    assert not browser.folders.all_assets.isEnabled()
    page.search.setText("手部")
    QTest.keyClick(page.search, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(page.search, Qt.Key.Key_Escape)
    wait_for(editor.isVisible)
    assert editor.data == original and editor.changes() == changes
    assert editor.tags.entry.text() == "手势" and not browser.grid.isEnabled()
    service = MetadataService(browser.model.library)
    assert service.read(original.asset_ids) == original
    editor.save.click()
    wait_for(lambda: not browser._busy and not editor.isVisible())
    saved = service.read(original.asset_ids)
    assert saved.author == "测试作者" and saved.note == "手部结构\n补充练习"


def test_escape_returns_to_same_zoomed_preview_and_sidebar_toggle_restores_grid(
    metadata_window: MainWindow,
) -> None:
    browser = metadata_window
    preview = browser.preview
    QTest.keyClick(browser.grid, Qt.Key.Key_Space)
    wait_for(lambda: preview.isVisible() and preview.actual.isEnabled())
    preview.canvas.zoom(2)
    row, selection = preview.row, browser._selected_ids()
    page = enter(browser)
    QTest.keyClick(page.search, Qt.Key.Key_Escape)
    wait_for(preview.isVisible)
    assert preview.row == row and preview.canvas.pixel_scale() == pytest.approx(2)
    assert browser._selected_ids() == selection and not browser.footer.isVisible()
    assert browser.details.isVisible() and not browser.browser_tools.isVisible()
    preview.back.click()
    wait_for(browser.grid.isVisible)
    browser.footer.inspector.setChecked(False)
    QApplication.processEvents()
    assert enter(browser) is page
    browser.folders.resources.click()
    wait_for(browser.grid.isVisible)
    assert not browser.details.isVisible() and not browser.footer.inspector.isChecked()
    assert browser._selected_ids() == selection
