"""Inspect and edit synthetic illustrations through the Qt browser."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image, PngImagePlugin

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from iris.domain.assets import Asset
from iris.domain.library import Library
from iris.services import (
    ColorFilter, ColorSwatch, FolderService, ImportService, LibraryService, MetadataPatch,
    MetadataService, colors,
)
from iris.ui import details
from iris.ui.main_window import MainWindow

EMBEDDED = "https://example.invalid/art/42"
MANUAL = "https://example.invalid/collection/" + "a" * 144 + "?page=8&item=3"


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll, timeout = QTimer(), QTimer()
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    poll.start(10)
    timeout.start(10000)
    loop.exec()
    poll.stop()
    timeout.stop()
    assert ready()


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "习作.irislib")
    folders = FolderService(library)
    sketch = folders.create("速写", folders.create("人物").id)
    folders.create("速写", folders.create("风景").id)
    for name, color in (("手稿", "red"), ("临摹", "green"), ("留白", "white")):
        path = tmp_path / f"{name}.png"
        info = PngImagePlugin.PngInfo()
        if name != "留白":
            info.add_text("Source", EMBEDDED)
        with Image.new("RGB", (80, 40), color) as image:
            if name == "手稿":
                image.paste("blue", (60, 0, 80, 40))
            image.save(path, pnginfo=info)
        asset = ImportService(library).import_file(path).operation.asset
        if name == "手稿":
            folders.add_assets(sketch.id, [asset.id])
            MetadataService(library).update([asset.id], MetadataPatch(
                author="作者甲", source_url=MANUAL, rating=4, note="<b>对照</b>\n暖光",
                add_tags=("配色", "练习"),
            ))
    browser = MainWindow()
    browser.show()
    try:
        browser.open_library(library.root)
        wait_for(lambda: browser.model.rowCount() == 3 and browser.grid.isVisible())
        yield browser
    finally:
        # A failed assertion in a draft should not block teardown on a modal dialog.
        monkeypatch.setattr(browser.metadata, "can_discard", lambda: True)
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


def select(window: MainWindow, name: str) -> UUID:
    model = window.model
    row = next(i for i in range(model.rowCount()) if model.asset(i).image.name == name + ".png")
    index = model.index(row)
    window.grid.scrollTo(index)
    point = window.grid.visualRect(index).center()
    viewport = window.grid.viewport()
    assert viewport.rect().contains(point)
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=point)
    assert window._selected_ids() == (model.asset(row).id,)
    return model.asset(row).id


def labels(widget: QWidget) -> str:
    return "\n".join(label.text() for label in widget.findChildren(QLabel) if label.isVisible())


def test_single_click_preview_saved_source_and_folder_navigation(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel = window.details
    assert panel.isVisible() and not window.metadata.isVisible()
    tree = window.folders.tree
    roots = {f.id: f.name for f in window.folders.folders if not f.parent_id}
    children = {roots[f.parent_id]: f.id for f in window.folders.folders if f.parent_id}
    origin, target = children["人物"], children["风景"]
    tree.setCurrentItem(tree.items[origin])
    wait_for(lambda: window.model.folder_id == origin and window.model.rowCount() == 1)
    key = select(window, "手稿")
    wait_for(lambda: panel.copy_source.isVisible() and not panel.preview.pixmap().isNull())
    preview = panel.preview.pixmap()
    assert preview.width() / preview.height() == pytest.approx(2, abs=0.03)
    assert panel.name.text() == "手稿.png" and panel.author.text() == "作者甲"
    assert panel.note.textFormat() == Qt.TextFormat.PlainText
    assert panel.note.text() == "<b>对照</b>\n暖光"
    assert all(tag in panel.tags.text() for tag in ("配色", "练习"))
    asset = window.model.asset(0)
    assert "4 星" in panel.rating.text() and panel.format.text() == "PNG"
    assert panel.dimensions.text() == "80 × 40 px"
    assert panel.size_label.toolTip() == f"{asset.image.byte_size:,} 字节"
    assert panel.imported.text() == asset.imported_at.astimezone().strftime("%Y-%m-%d  %H:%M")
    assert EMBEDDED not in labels(panel) and not panel.source_action.isVisible()
    copied = []
    monkeypatch.setattr(QApplication.clipboard(), "setText", copied.append)
    panel.copy_source.click()
    assert copied == [MANUAL]
    assert panel.expand_source.isVisible()
    panel.expand_source.click()
    assert panel.source.text() == MANUAL
    assert [button.text() for button in panel.folder_buttons] == ["人物 / 速写"]
    window.add_dropped_assets(target, (key,))
    wait_for(lambda: not window._busy and len(panel.folder_buttons) == 2)
    assert window._selected_ids() == (key,)
    buttons = {button.text(): button for button in panel.folder_buttons}
    assert set(buttons) == {"人物 / 速写", "风景 / 速写"}
    buttons["风景 / 速写"].click()
    wait_for(lambda: window.model.folder_id == target and window.model.rowCount() == 1)
    assert window.folders.folder_id == target and window.model.asset(0).id == key


@pytest.mark.parametrize(("name", "draft"), [("临摹", EMBEDDED), ("留白", "")])
def test_adopt_or_add_source_only_on_explicit_save(window: MainWindow, name: str, draft: str) -> None:
    panel, editor = window.details, window.metadata
    key = select(window, name)
    service = MetadataService(window.model.library)
    wait_for(panel.source_action.isVisible)
    assert "未分类" in labels(panel)
    if draft:
        assert "来自图片元数据" in labels(panel) and "采用" in panel.source_action.text()
    else:
        assert "未记录" in panel.source.text() and "补充来源" in panel.source_action.text()
        assert not panel.copy_source.isVisible()
    panel.source_action.click()
    wait_for(editor.isVisible)
    assert not panel.isVisible() and editor.source.input.text() == draft
    if not draft:
        editor.source.input.setText("设计年鉴，第 8 页")
    editor.author.input.setText("新作者")
    assert service.read([key]).source_url == ""
    QTest.keyClick(editor.source.input, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    wait_for(lambda: not window._busy and panel.isVisible() and panel.author.text() == "新作者")
    assert window._selected_ids() == (key,)
    assert service.read([key]).source_url == (draft or "设计年鉴，第 8 页")
    assert panel.copy_source.isVisible() and not panel.source_action.isVisible()
    assert "来自图片元数据" not in labels(panel)


def test_palette_shared_with_toolbar_copy_hex_and_filter(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel, search = window.details, window.search
    decoded, copied = [], []
    original = colors.extract_palette

    def record(image: Image.Image) -> tuple[ColorSwatch, ...]:
        decoded.append(image.size)
        return original(image)

    monkeypatch.setattr(colors, "extract_palette", record)
    monkeypatch.setattr(QApplication.clipboard(), "setText", copied.append)
    select(window, "手稿")
    wait_for(lambda: sum(b.isVisible() for b in panel.swatches) == 2)
    assert not search.colors.isVisible()
    assert [b.property("hex") for b in panel.swatches if b.isVisible()] == ["#FF0000", "#0000FF"]
    assert "75%" in panel.copies[0].text() and "25%" in panel.copies[1].text()
    assert panel.swatches[0].width() > panel.swatches[1].width()
    panel.copies[1].click()
    assert copied == ["#0000FF"] and not window.model.query.active
    search.palette_button.click()
    wait_for(search.colors.swatches[1].isVisible)
    assert decoded == [(80, 40)]
    search.palette_button.click()
    wait_for(lambda: panel.swatches[1].isVisible())
    panel.swatches[1].click()
    wait_for(lambda: window.model.rowCount() == 1 and window.model.query.color is not None)
    assert window.model.query.color == ColorFilter("#0000FF")
    assert window.model.asset(0).image.name == "手稿.png"


def test_clear_selection_batch_editor_and_trash(window: MainWindow) -> None:
    panel = window.details
    select(window, "手稿")
    wait_for(lambda: panel.author.text() == "作者甲")
    window.grid.clearSelection()
    assert "全部素材" in labels(panel) and "3" in labels(panel) and "作者甲" not in labels(panel)
    window.grid.selectAll()
    assert "3" in panel.summary.text() and panel.edit.isVisible()
    assert "手稿.png" not in labels(panel) and not panel.copy_source.isVisible()
    panel.edit.click()
    wait_for(window.metadata.isVisible)
    assert not panel.isVisible() and len(window.metadata.data.asset_ids) == 3
    QTest.keyClick(window.metadata.tags.entry, Qt.Key.Key_Escape)
    wait_for(panel.isVisible)
    select(window, "手稿")
    wait_for(lambda: panel.author.text() == "作者甲")
    window.folders.trash.click()
    wait_for(lambda: window.model.trashed and window.empty.isVisible())
    assert not panel.isVisible() and not panel.edit.isVisible()
    window.folders.all_assets.click()
    wait_for(lambda: window.model.rowCount() == 3 and panel.isVisible())
    assert "作者甲" not in labels(panel) and not window._selected_ids()


def test_compact_details_scroll_and_collapsed_grid(window: MainWindow) -> None:
    panel, toggle = window.details, window.footer.inspector
    window.resize(840, 520)
    if panel.isVisible():
        toggle.click()
    wait_for(lambda: not panel.isVisible())
    width = window.grid.viewport().width()
    key = select(window, "手稿")
    toggle.click()
    wait_for(lambda: panel.copy_source.isVisible() and panel.copies[1].isVisible())
    panel.expand_source.click()
    wait_for(lambda: panel.source.text() == MANUAL)
    assert panel.source.height() >= 4 * panel.source.fontMetrics().lineSpacing()
    assert window.width() == 840 and window.height() == 520
    assert window.grid.viewport().width() < width
    assert panel.scroll.horizontalScrollBar().maximum() == 0
    bar = panel.scroll.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    assert bar.value() > 0
    caption = next(label for label in panel.scroll.findChildren(QLabel) if label.text() == "导入时间")
    assert not panel.imported.geometry().intersects(caption.geometry())
    point = panel.imported.mapTo(panel.scroll.viewport(), panel.imported.rect().center())
    assert panel.scroll.viewport().rect().contains(point)
    toggle.click()
    wait_for(lambda: not panel.isVisible() and window.grid.viewport().width() == width)
    assert window._selected_ids() == (key,)
    select(window, "留白")
    QTest.keyClick(window.grid, Qt.Key.Key_E, Qt.KeyboardModifier.ControlModifier)
    wait_for(window.metadata.isVisible)
    QTest.keyClick(window.metadata.tags.entry, Qt.Key.Key_Escape)
    wait_for(lambda: not window._busy)
    assert not panel.isVisible() and window.grid.isEnabled()


def test_out_of_order_read_for_same_asset_after_reselect(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel = window.details
    read = details.read_details
    started, release = Event(), Event()
    workers = []

    def delayed(library: Library, key: UUID) -> details.AssetDetails:
        workers.append(get_ident())
        result = read(library, key)
        if not started.is_set():
            started.set()
            assert release.wait(10)
        return result

    monkeypatch.setattr(details, "read_details", delayed)
    key = select(window, "手稿")
    try:
        wait_for(started.is_set)
        select(window, "留白")
        wait_for(lambda: panel.source.text() == "未记录" and panel.name.text() == "留白.png")
        service = MetadataService(window.model.library)
        service.update([key], MetadataPatch(author="新署名"))
        select(window, "手稿")
        wait_for(lambda: panel.author.text() == "新署名")
    finally:
        release.set()
    wait_for(lambda: not panel.tasks.pool.activeThreadCount())
    assert panel.author.text() == "新署名" and get_ident() not in workers


def test_late_embedded_source_cannot_cross_libraries(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    other = LibraryService().create(tmp_path / "第二个库")
    ImportService(other).import_file(tmp_path / "留白.png")
    panel = window.details
    started, release = Event(), Event()
    workers = []

    def delayed(library: Library, asset: Asset) -> str | None:
        workers.append(get_ident())
        if library == other:
            return None
        started.set()
        assert release.wait(10)
        return EMBEDDED

    monkeypatch.setattr(details, "embedded_source", delayed)
    select(window, "临摹")
    try:
        wait_for(started.is_set)
        assert panel.dimensions.text() == "80 × 40 px"
        window.open_library(other.root)
        wait_for(lambda: window.model.library == other and window.model.rowCount() == 1)
        assert not panel.copy_source.isVisible() and not panel.name.text()
        select(window, "留白")
        wait_for(lambda: panel.source.text() == "未记录")
    finally:
        release.set()
    wait_for(lambda: not panel.tasks.pool.activeThreadCount())
    assert panel.source.text() == "未记录" and not panel.copy_source.isVisible()
    assert get_ident() not in workers


def test_adoption_conflict_rolls_back_whole_draft(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    panel, editor = window.details, window.metadata
    key = select(window, "临摹")
    wait_for(panel.source_action.isVisible)
    panel.source_action.click()
    wait_for(editor.isVisible)
    service = MetadataService(window.model.library)
    service.update([key], MetadataPatch(source_url="手填出处"))
    editor.author.input.setText("未保存")
    editor.tags.entry.setText("新标签")
    editor.save.click()
    wait_for(editor.error.isVisible)
    assert "来源已被更新" in editor.error.text()
    data = service.read([key])
    assert data.source_url == "手填出处" and not data.author and not data.tags
    assert "新标签" not in service.list_tags()
    assert editor.source.input.text() == EMBEDDED and editor.save.isEnabled()
    monkeypatch.setattr(editor, "can_discard", lambda: True)
    editor.cancel.click()
    wait_for(lambda: panel.source.text() == "手填出处")


def test_edit_refreshes_a_still_matching_filtered_selection(window: MainWindow) -> None:
    window.search.text.setText("手稿")
    wait_for(lambda: window.model.rowCount() == 1)
    key = select(window, "手稿")
    window.details.edit.click()
    wait_for(window.metadata.isVisible)
    window.metadata.note.input.setPlainText("更新后的备注")
    window.metadata.save.click()
    wait_for(lambda: not window._busy and window.details.note.text() == "更新后的备注")
    assert window._selected_ids() == (key,)
    assert window.search.text.text() == "手稿"


def test_transparent_and_unreadable_images_keep_saved_details(
    window: MainWindow, tmp_path: Path,
) -> None:
    library = window.model.library
    panel = window.details
    path = tmp_path / "透明.png"
    with Image.new("RGBA", (80, 40)) as image:
        image.save(path)
    ImportService(library).import_file(path)
    broken = next(window.model.asset(i) for i in range(3) if window.model.asset(i).image.name == "临摹.png")
    MetadataService(library).update([broken.id], MetadataPatch(note="手写记录"))
    (library.root / broken.image.relative_path).write_bytes(b"broken")
    window.refresh()
    wait_for(lambda: window.model.rowCount() == 4)
    select(window, "透明")
    wait_for(lambda: "完全透明" in panel.hint.text())
    select(window, "临摹")
    assert "正在读取" in panel.hint.text()
    wait_for(lambda: "无法提取" in panel.hint.text() and panel.source.text() == "未记录")
    assert not any(item.isVisible() for item in panel.swatches)
    assert panel.note.text() == "手写记录" and panel.dimensions.text() == "80 × 40 px"
    assert panel.source_action.text() == "补充来源"


def test_double_click_inline_preview_navigation_and_return(window: MainWindow) -> None:
    window.search.text.setText(".png")
    wait_for(lambda: window.model.query.active and window.model.rowCount() == 3)
    first = window.model.index(0)
    grid, preview, details = window.grid, window.preview, window.details
    point = grid.visualRect(first).center()
    QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=point)
    wait_for(lambda: preview.actual.isEnabled() and preview.isVisible())
    assert not preview.isWindow() and preview.window() is window
    assert QApplication.activeModalWidget() is None and not grid.isVisible()
    assert window.folders.isVisible() and details.isVisible()
    assert not window.header.isVisible()
    assert not window.search.isVisible() and not window.footer.isVisible()
    assert preview.info.text() == "1 / 3" and not preview.previous.isEnabled()
    assert details.name.text() == window.model.asset(0).image.name
    assert preview.zoom.isVisible()
    preview.zoom.setValue(0)
    assert preview.canvas.pixel_scale() == pytest.approx(1.0)
    QTest.keyClick(preview, Qt.Key.Key_Right)
    wait_for(lambda: preview.row == 1 and preview.actual.isEnabled())
    assert details.name.text() == window.model.asset(1).image.name == preview.title.text()
    assert window._selected_ids() == (window.model.asset(1).id,)
    assert preview.info.text() == "2 / 3"
    preview.next.click()
    wait_for(lambda: details.author.text() == "作者甲" and preview.actual.isEnabled())
    assert preview.row == 2 and not preview.next.isEnabled()
    assert details.name.text() == "手稿.png"
    preview.back.click()
    wait_for(lambda: grid.isVisible() and grid.hasFocus())
    assert window.model.query.text == ".png" and window.search.text.text() == ".png"
    assert grid.currentIndex().row() == 2 and window._selected_ids() == (window.model.asset(2).id,)
    assert window.search.isVisible() and window.header.isVisible() and window.footer.isVisible()
    assert not preview.canvas.scene().items() and preview.row == -1


def test_preview_compact_collapse_edit_and_escape(window: MainWindow) -> None:
    window.resize(840, 520)
    select(window, "手稿")
    preview, details = window.preview, window.details
    assert not details.isVisible()
    QTest.keyClick(window.grid, Qt.Key.Key_Space)
    wait_for(lambda: preview.isVisible() and details.author.text() == "作者甲")
    assert not window.folders.isVisible() and details.isVisible()
    assert preview.back.parentWidget().rect().contains(preview.inspector.geometry())
    assert window.width() == 840
    details.collapse.click()
    assert not details.isVisible() and window.folders.isVisible()
    preview.inspector.click()
    wait_for(lambda: details.edit.isVisible() and details.name.text() == "手稿.png")
    details.edit.click()
    wait_for(window.metadata.isVisible)
    assert preview.isVisible() and not preview.next.isEnabled() and not details.isVisible()
    QTest.keyClick(window.metadata.tags.entry, Qt.Key.Key_Escape)
    wait_for(lambda: not window.metadata.isVisible())
    assert details.isVisible() and preview.isVisible()
    QTest.keyClick(preview, Qt.Key.Key_Escape)
    assert not preview.isVisible() and window.grid.isVisible() and window.folders.isVisible()
    assert not details.isVisible() and not window.footer.inspector.isChecked()


def test_preview_discards_late_image_when_opening_folder(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from iris.services import ImageService, Raster

    selected = select(window, "临摹")
    entered, release = Event(), Event()
    read = ImageService.preview

    def blocked(service: ImageService, key: UUID) -> Raster:
        if key == selected:
            entered.set()
            assert release.wait(8)
        return read(service, key)

    monkeypatch.setattr(ImageService, "preview", blocked)
    viewer = window.preview
    try:
        window.asset_menu.show_at(window.grid.visualRect(window.grid.currentIndex()).center())
        window.asset_menu.hide()
        window.asset_menu.preview.trigger()
        wait_for(entered.is_set)
        row = next(i for i in range(window.model.rowCount()) if window.model.asset(i).image.name == "手稿.png")
        viewer.show_row(row)
        wait_for(lambda: bool(window.details.folder_buttons))
        assert viewer.isVisible() and viewer.title.text() == "手稿.png"
        assert window.details.name.text() == viewer.title.text()
        window.details.folder_buttons[0].click()
        wait_for(lambda: window.grid.isVisible() and window.model.total == 1)
    finally:
        release.set()
    wait_for(lambda: viewer.tasks.pool.activeThreadCount() == 0)
    assert not viewer.isVisible() and not viewer.canvas.scene().items()
    assert window.model.asset(0).image.name == "手稿.png"
