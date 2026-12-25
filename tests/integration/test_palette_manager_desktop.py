"""Exercise the manager through Iris's real offscreen browser and threaded task queue."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QColorDialog, QFileDialog, QMenu, QWidget

from iris.domain.library import Library
from iris.domain.saved_palettes import UNGROUPED, NewPalette, PaletteCatalog, PaletteTarget
from iris.services import ImportService, LibraryService, SavedPaletteService
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow
from iris.ui.palette_manager import PaletteManager

LEFT = Qt.MouseButton.LeftButton
RIGHT = Qt.MouseButton.RightButton
RETURN = Qt.Key.Key_Return
ESCAPE = Qt.Key.Key_Escape


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll = QTimer(loop)
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    poll.start(10)
    QTimer.singleShot(6000, loop, loop.quit)
    loop.exec()
    poll.stop()
    assert ready()


@pytest.fixture
def library(tmp_path: Path) -> Library:
    library = LibraryService().create(tmp_path / "写生")
    path = tmp_path / "潮汐.png"
    with Image.new("RGB", (120, 90), "#2379BB") as image:
        image.paste("#F2C471", (0, 0, 40, 90))
        image.save(path)
    assert ImportService(library).import_file(path).status == "imported"
    return library


@pytest.fixture
def session(tmp_path: Path) -> DesktopSession:
    return DesktopSession(tmp_path / "session.ini")


@pytest.fixture
def window(library: Library, session: DesktopSession) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    win = MainWindow(session=session)
    win.show()
    try:
        wait_for(lambda: not win._busy)
        win.open_library(library.root)
        wait_for(lambda: win.model.rowCount() == 1 and not win.details.collector.pending)
        win.grid.setCurrentIndex(win.model.index(0))
        wait_for(win.details.collector.isVisible)
        yield win
    finally:
        win.close()
        wait_for(lambda: not win.isVisible())
        win.deleteLater()
        app.processEvents()


def manage(window: MainWindow) -> PaletteManager:
    button = window.folders.palettes
    assert button.isEnabled() and button.isVisible()
    QTest.mouseClick(button, LEFT)
    wait_for(lambda: window.palette_manager is not None and not window.palette_manager.pending)
    manager = window.palette_manager
    assert manager.isVisible() and window._busy
    return manager


def close_manager(window: MainWindow) -> None:
    window.palette_manager.close()
    wait_for(lambda: window.palette_manager is None and not window.details.collector.pending)
    assert not window._busy


def submit(manager: PaletteManager, name: str | None = None) -> None:
    editor = manager.editor
    assert editor.isVisible() and editor.confirm.isEnabled()
    if name is not None:
        editor.name.setText(name)
        QTest.keyClick(editor.name, RETURN)
    else:
        QTest.mouseClick(editor.confirm, LEFT)
    wait_for(lambda: not manager.pending)
    assert not editor.mode, manager.status.text()


def command(menu: QMenu, text: str) -> QAction:
    return next(a for a in menu.actions() if a.text().partition("\t")[0].removesuffix("…") == text)


def click_command(menu: QMenu, text: str) -> None:
    action = command(menu, text)
    assert menu.isVisible() and action.isVisible() and action.isEnabled()
    QTest.mouseClick(menu, LEFT, pos=menu.actionGeometry(action).center())


def assert_rounded_popup(widget: QWidget) -> None:
    # A radius on the item alone can still leave a square native window behind it.
    image = widget.grab().toImage()
    assert image.pixelColor(image.width() // 2, image.height() // 2).alpha() == 255
    for x in (0, image.width() - 1):
        for y in (0, image.height() - 1):
            assert image.pixelColor(x, y).alpha() == 0


def test_group_and_palette_creation_move_dissolve_and_confirmed_deletion(
    window: MainWindow, library: Library, session: DesktopSession,
) -> None:
    m = manage(window)
    assert m.empty.isVisible() and not m.add.isEnabled() and not m.export.isEnabled()
    assert not m.manage_group.isEnabled()
    m.new_group.click()
    submit(m, "海景")
    assert m.tree.groups["海景"].childCount() == 0 and m.manage_group.isEnabled()
    m.first.click()
    assert m.editor.groups.currentText() == "海景"
    submit(m, "初稿")
    key = m.catalog.current.id
    assert m.catalog.current.label == "海景 / 初稿" and session.last_palette(library.id) == key
    assert m.badge.isVisible() and m.add.isEnabled() and not m.export.isEnabled()
    command(m.group_menu, "重命名分组").trigger()
    submit(m, "海边")
    assert "海景" not in m.tree.groups and m.catalog.current.group == "海边"
    m.rename.click()
    submit(m, "日落")
    m.new_group.click()
    submit(m, "黄昏")
    tree = m.tree
    item = tree.palettes[key]
    QTest.mouseClick(tree.viewport(), LEFT, pos=tree.visualItemRect(item).center())
    wait_for(lambda: not m.pending)
    assert m.catalog.current.label == "海边 / 日落"
    m.move.click()
    m.editor.groups.setCurrentText("黄昏")
    submit(m)
    assert tree.groups["海边"].childCount() == 0 and tree.palettes[key].parent() == tree.groups["黄昏"]
    command(m.group_menu, "解散分组").trigger()
    assert m.editor.mode == "dissolve"
    m.editor.cancel.click()
    assert m.catalog.current.group == "黄昏"
    command(m.group_menu, "解散分组").trigger()
    submit(m)
    assert "黄昏" not in tree.groups and m.catalog.current.group == UNGROUPED
    assert not m.manage_group.isEnabled()
    m.first.click()
    m.editor.value.setText("ffeedd")
    submit(m)
    m.delete.trigger()
    assert m.editor.mode == "delete" and "日落" in m.editor.title.text()
    QTest.keyClick(m.editor.cancel, ESCAPE)
    assert m.grid.count() == 1 and m.isVisible() and not m.editor.mode
    m.delete.trigger()
    submit(m)
    assert not m.catalog.targets and m.empty.isVisible() and not m.export.isEnabled()
    close_manager(window)
    after = SavedPaletteService(library).catalog()
    assert not after.targets and "海边" in after.groups
    assert window.details.collector.catalog == after
    assert not window.details.collector.toggle.isChecked() and not window.details.collector.save.isVisible()


def test_group_context_stays_on_group_and_default_group_still_offers_creation(
    window: MainWindow, library: Library,
) -> None:
    service = SavedPaletteService(library)
    service.create_palette(NewPalette("远山", "风景"))
    service.create_palette(NewPalette("远山", "练习"))
    m = manage(window)
    tree, menu = m.tree, m.group_menu
    viewport = tree.viewport()
    shown = []
    menu.aboutToShow.connect(lambda: shown.append(m.group))
    pos = tree.visualItemRect(tree.groups["风景"]).center()
    QTest.mouseClick(viewport, RIGHT, pos=pos)
    wait_for(menu.isVisible)
    assert_rounded_popup(menu)
    # Windows may deliver a context event after the button release.
    QApplication.sendEvent(viewport, QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse, pos, viewport.mapToGlobal(pos),
    ))
    assert shown == ["风景"] and not m.pending and not m.palette_menu.isVisible()
    assert tree.currentItem() is tree.groups["风景"] and m.catalog.current is None
    assert command(menu, "解散分组").isEnabled()
    click_command(menu, "重命名分组")
    assert m.editor.mode == "rename-group" and m.editor.name.text() == "风景"
    m.editor.cancel.click()

    QTest.mouseClick(viewport, RIGHT, pos=tree.visualItemRect(tree.groups[UNGROUPED]).center())
    wait_for(menu.isVisible)
    assert shown == ["风景", UNGROUPED] and tree.currentItem() is tree.groups[UNGROUPED]
    for name in ("重命名分组", "解散分组"):
        assert not command(menu, name).isEnabled()
    click_command(menu, "新建调色盘")
    assert m.editor.mode == "new" and m.editor.groups.currentText() == UNGROUPED
    submit(m, "常用")
    assert m.catalog.current == service.catalog().current and m.catalog.current.group == UNGROUPED


def test_group_overview_and_keyboard_commands_edit_the_highlighted_object(
    window: MainWindow, library: Library,
) -> None:
    service = SavedPaletteService(library)
    first = service.create_palette(NewPalette("初稿", "海景")).current
    other = service.create_palette(NewPalette("初稿", "练习")).current
    m = manage(window)
    tree = m.tree
    QTest.mouseClick(tree.viewport(), LEFT, pos=tree.visualItemRect(tree.groups["海景"]).center())
    assert tree.currentItem() is tree.groups["海景"] and m.catalog.current is None
    assert m.overview.isVisible() and m.overview.count() == 1 and not m.grid.isVisible()
    assert m.manage_group.isVisible() and m.dissolve_button.isVisible()
    service.create_palette(NewPalette("晨曦", "海景"))
    QTest.keyClick(tree, Qt.Key.Key_F5)
    wait_for(lambda: not m.pending)
    assert tree.currentItem() is tree.groups["海景"] and m.catalog.current is None
    assert m.overview.isVisible() and m.overview.count() == 2
    QTest.keyClick(tree, Qt.Key.Key_F2)
    assert m.editor.mode == "rename-group" and m.editor.name.text() == "海景"
    submit(m, "写生")
    assert m.group == "写生" and tree.currentItem() is tree.groups["写生"]
    assert not m.catalog.current and m.overview.isVisible()
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert m.editor.mode == "dissolve" and "写生" in m.editor.title.text()
    m.editor.cancel.click()
    row, = m.overview.findItems("初稿", Qt.MatchFlag.MatchExactly)
    point = m.overview.visualItemRect(row).center()
    QTest.mouseClick(m.overview.viewport(), LEFT, pos=point)
    wait_for(lambda: not m.pending)
    assert m.catalog.current.id == first.id and tree.currentItem() is tree.palettes[first.id]
    QTest.keyClick(tree, Qt.Key.Key_F2)
    assert m.editor.mode == "rename" and m.editor.name.text() == "初稿"
    submit(m, "日落")
    QTest.keyClick(tree, Qt.Key.Key_Delete)
    assert m.editor.mode == "delete" and "日落" in m.editor.title.text()
    m.editor.cancel.click()
    assert service.catalog(first.id).current.label == "写生 / 日落"
    assert service.catalog(other.id).current == other


def test_right_click_then_row_more_moves_only_the_clicked_palette(
    window: MainWindow, library: Library, session: DesktopSession,
) -> None:
    c = window.details.collector
    c.toggle.click()
    c.save.click()
    wait_for(lambda: not c.pending)
    target = c.catalog.current
    service = SavedPaletteService(library)
    original = service.create_palette(NewPalette("天空", "海景"))
    original = service.add_color(original.current, "#2379BB", "天青")
    key = original.current.id
    service.create_group("练习")
    m = manage(window)
    tree = m.tree
    assert m.catalog.current == target
    pos = tree.visualItemRect(tree.palettes[key]).center()
    QTest.mouseClick(tree.viewport(), RIGHT, pos=pos)
    wait_for(m.palette_menu.isVisible)
    assert m.catalog.current.id == key and tree.currentItem() is tree.palettes[key]
    click_command(m.palette_menu, "重命名调色盘")
    assert m.editor.mode == "rename" and m.editor.name.text() == "天空"
    submit(m, "晴空")
    assert m.target_id == session.last_palette(library.id) == target.id

    more = QPoint(tree.viewport().width() - 16, tree.visualItemRect(tree.palettes[key]).center().y())
    QTest.mouseClick(tree.viewport(), LEFT, pos=more)
    wait_for(m.palette_menu.isVisible)
    m.palette_menu.setActiveAction(m.move_menu.menuAction())
    QTest.keyClick(m.palette_menu, Qt.Key.Key_Right)
    wait_for(m.move_menu.isVisible)
    assert_rounded_popup(m.palette_menu)
    assert_rounded_popup(m.move_menu)
    assert not command(m.move_menu, "海景").isEnabled()
    click_command(m.move_menu, "练习")
    wait_for(lambda: not m.pending)
    assert not m.editor.mode and m.catalog.current.label == "练习 / 晴空"
    assert tree.palettes[key].parent() is tree.groups["练习"]
    assert service.catalog(key).swatches == original.swatches
    assert m.target_id == session.last_palette(library.id) == target.id
    close_manager(window)
    assert c.catalog.current == target


def test_drag_unselected_palette_cancel_collision_and_move_to_default_group(
    window: MainWindow, library: Library,
) -> None:
    service = SavedPaletteService(library)
    source = service.create_palette(NewPalette("夜光", "写生"))
    source = service.add_color(source.current, "#334455", "远山")
    conflict = service.create_palette(NewPalette("夜光", "练习")).current
    key = source.current.id
    before = service.catalog(key)
    m = manage(window)
    tree = m.tree
    QTest.mouseClick(tree.viewport(), LEFT, pos=tree.visualItemRect(tree.palettes[conflict.id]).center())
    wait_for(lambda: not m.pending)
    assert m.catalog.current == conflict

    def drag(group: str, *, cancel: bool = False) -> None:
        start = tree.visualItemRect(tree.palettes[key]).center()
        end = tree.visualItemRect(tree.groups[group]).center()
        QTest.mousePress(tree.viewport(), LEFT, pos=start)
        QTest.mouseMove(tree.viewport(), end)
        assert "夜光" in m.status.text() and group in m.status.text()
        if cancel:
            QTest.keyClick(tree, ESCAPE)
        QTest.mouseRelease(tree.viewport(), LEFT, pos=end)
        wait_for(lambda: not m.pending)

    drag(UNGROUPED, cancel=True)
    assert m.isVisible() and service.catalog(key) == before
    drag("练习")
    assert "同名" in m.status.text()
    assert service.catalog(key) == before
    drag(UNGROUPED)
    assert tree.palettes[key].parent() is tree.groups[UNGROUPED]
    after = service.catalog(key)
    assert after.current.group == UNGROUPED and after.swatches == source.swatches
    assert service.catalog(conflict.id).current == conflict


def test_drag_from_overview_to_another_group_and_use_overview_menu(
    window: MainWindow, library: Library,
) -> None:
    service = SavedPaletteService(library)
    source = service.create_palette(NewPalette("雾蓝", "色稿")).current
    service.create_group("常用")
    m = manage(window)
    tree, overview = m.tree, m.overview
    tree.setCurrentItem(tree.groups["色稿"])
    viewport = overview.viewport()
    start = overview.visualItemRect(overview.item(0)).center()
    dest = tree.visualItemRect(tree.groups["常用"]).center()
    end = viewport.mapFromGlobal(tree.viewport().mapToGlobal(dest))
    QTest.mousePress(viewport, LEFT, pos=start)
    QTest.mouseMove(viewport, end)
    assert "雾蓝" in m.status.text() and "常用" in m.status.text()
    QTest.mouseRelease(viewport, LEFT, pos=end)
    wait_for(lambda: not m.pending)
    assert m.catalog.current.id == source.id and service.catalog(source.id).current.group == "常用"
    tree.setCurrentItem(tree.groups["常用"])
    QTest.mouseClick(viewport, RIGHT, pos=overview.visualItemRect(overview.item(0)).center())
    wait_for(m.palette_menu.isVisible)
    click_command(m.palette_menu, "重命名调色盘")
    assert m.editor.mode == "rename" and m.editor.name.text() == "雾蓝"
    m.editor.cancel.click()


def test_palette_move_rejects_replaced_group_and_keeps_palette(
    window: MainWindow, library: Library,
) -> None:
    service = SavedPaletteService(library)
    service.create_group("旧稿")
    palette = service.create_palette(NewPalette("暮色", "定稿")).current
    m = manage(window)
    m.move.click()
    combo = m.editor.groups
    assert not m.editor.confirm.isEnabled()
    combo.showPopup()
    wait_for(combo.view().isVisible)
    assert_rounded_popup(combo.view().window())
    combo.hidePopup()
    combo.setCurrentText("旧稿")
    assert m.editor.confirm.isEnabled()
    service.dissolve_group("旧稿", confirmed=True)
    service.create_group("旧稿")
    m.editor.confirm.click()
    wait_for(lambda: not m.pending)
    assert "分组已变化" in m.status.text() and m.editor.mode == "move"
    assert service.catalog(palette.id).current == palette
    m.editor.cancel.click()
    tree = m.tree
    QTest.mouseDClick(tree.viewport(), LEFT, pos=tree.visualItemRect(tree.palettes[palette.id]).center())
    assert m.editor.mode == "rename" and m.editor.name.text() == "暮色"
    m.editor.cancel.click()
    QTest.keyClick(tree, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    wait_for(m.palette_menu.isVisible)
    m.palette_menu.close()


def test_browsing_does_not_redirect_collections_and_source_opens_in_place(
    window: MainWindow, library: Library, session: DesktopSession,
) -> None:
    c = window.details.collector
    QTest.mouseClick(c.toggle, LEFT)
    c.rows[0].pick.click()
    c.save.click()
    wait_for(lambda: not c.pending)
    first = c.catalog.current
    c.rows[1].pick.click()
    m = manage(window)
    assert m.source.isEnabled() and "潮汐.png" in m.source.text()
    m.source.click()
    wait_for(lambda: m.preview.isVisible() and m.preview.actual.isEnabled())
    assert m.preview.title.text() == "潮汐.png" and m.preview.reviewing
    QTest.keyClick(m.preview, ESCAPE)
    assert m.page.isVisible() and m.grid.currentRow() == 0
    m.new_palette.click()
    submit(m, "天空")
    second = m.catalog.current
    m.search.setText("不存在")
    assert m.no_results.isVisible()
    m.search.setText("潮汐")
    assert m.tree.palettes[second.id].isHidden() and not m.tree.palettes[first.id].isHidden()
    m.tree.setCurrentItem(m.tree.palettes[first.id])
    wait_for(lambda: not m.pending)
    assert m.catalog.current == first and m.set_target.isVisible()
    assert session.last_palette(library.id) == m.target_id == second.id
    close_manager(window)
    assert c.catalog.current == second and c.rows[1].pick.isChecked()
    m = manage(window)
    m.tree.setCurrentItem(m.tree.palettes[first.id])
    wait_for(lambda: not m.pending)
    m.set_target.click()
    wait_for(lambda: not m.pending)
    assert m.badge.isVisible() and session.last_palette(library.id) == first.id
    close_manager(window)
    assert c.catalog.current == first and c.rows[1].pick.isChecked() and c.rows[0].saved.text() == "已存"
    assert c.toggle.isChecked() and c.save.isVisible()
    c.save.click()
    wait_for(lambda: not c.pending)
    assert [s.hex for s in c.catalog.swatches] == ["#2379BB", "#F2C471"]
    assert not SavedPaletteService(library).catalog(second.id).swatches


def test_hex_picker_rename_drag_nudge_remove_and_undo(
    window: MainWindow, library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    copied = []
    monkeypatch.setattr(QApplication.clipboard(), "setText", copied.append)
    m = manage(window)
    m.new_palette.click()
    submit(m, "手绘")
    form = m.editor
    m.add.click()
    form.value.setText("gggggg")
    QTest.keyClick(form.value, RETURN)
    wait_for(lambda: not m.pending)
    assert form.isVisible() and "六位" in m.status.text() and m.grid.count() == 0
    form.value.setText("aabbcc")
    submit(m, "薄雾")
    assert m.color_name.text() == "薄雾" and "#AABBCC" in m.values.text()
    assert not m.source.isEnabled()
    m.add.click()
    form.value.setText("#AABBCC")
    form.confirm.click()
    wait_for(lambda: not m.pending)
    assert form.isVisible() and "重复" in m.status.text() and m.grid.count() == 1
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor())
    form.pick.click()
    assert form.value.text() == "#AABBCC"
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#f2c471"))
    form.pick.click()
    assert form.value.text() == "#F2C471"
    submit(m)
    m.add.click()
    form.value.setText("#2379bb")
    submit(m)
    grid = m.grid
    viewport = grid.viewport()
    pos = grid.visualItemRect(grid.item(1)).center()
    QTest.mouseClick(viewport, LEFT, pos=pos)
    QTest.mouseDClick(viewport, LEFT, pos=pos)
    assert form.mode == "color" and form.title.text() == "#F2C471"
    submit(m, "晨曦")
    assert grid.currentRow() == 1 and m.color_name.text() == "晨曦"
    m.copy.click()
    QTest.keyClick(grid, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert copied == ["#F2C471", "#F2C471"]
    start = grid.visualItemRect(grid.item(0)).center()
    end = grid.visualItemRect(grid.item(2)).center()
    QTest.mousePress(viewport, LEFT, pos=start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, LEFT, pos=end)
    wait_for(lambda: not m.pending)
    assert [s.hex for s in m.catalog.swatches] == ["#F2C471", "#2379BB", "#AABBCC"]
    assert grid.currentRow() == 2 and not m.right.isEnabled()
    m.left.click()
    wait_for(lambda: not m.pending)
    assert [s.name for s in m.catalog.swatches] == ["晨曦", "薄雾", ""]
    original = m.catalog.swatches
    m.remove.click()
    wait_for(lambda: not m.pending)
    assert m.undo.isVisible() and grid.count() == 2
    QTest.mouseDClick(m.remove, LEFT)
    QTest.mouseRelease(m.remove, LEFT)
    wait_for(lambda: not m.pending)
    assert grid.count() == 2
    m.undo.click()
    wait_for(lambda: not m.pending)
    assert not m.undo.isVisible() and m.catalog.swatches == original and grid.currentRow() == 1
    m.right.click()
    wait_for(lambda: not m.pending)
    assert m.catalog.swatches[-1].name == "薄雾"
    close_manager(window)
    assert SavedPaletteService(library).catalog() == window.details.collector.catalog


def test_aco_preview_save_cancel_replace_and_readback(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    c = window.details.collector
    QTest.mouseClick(c.toggle, LEFT)
    c.save.click()
    wait_for(lambda: not c.pending)
    m = manage(window)
    m.right.click()
    wait_for(lambda: not m.pending)
    m.rename_color.click()
    submit(m, "海水")
    m.export.click()
    assert m.export_panel.isVisible() and not m.details.isVisible() and not m.grid.isEnabled()
    assert [s.hex for s in m.ribbon.colors] == ["#F2C471", "#2379BB"]
    assert "2 色" in m.export_info.text() and "RGB" in m.export_info.text()
    m.back.click()
    assert not m.export_panel.isVisible() and m.details.isVisible()
    m.export.click()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: ("", ""))
    m.save.click()
    assert m.export_panel.isVisible() and not m.pending
    path = tmp_path / "交流.aco"
    path.write_bytes(b"original")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(path), ""))
    m.save.click()
    wait_for(lambda: not m.pending)
    assert m.editor.mode == "overwrite" and path.name in m.editor.title.text()
    m.editor.cancel.click()
    assert path.read_bytes() == b"original"
    m.export.click()
    m.save.click()
    wait_for(lambda: not m.pending)
    assert m.editor.mode == "overwrite"
    path.write_bytes(b"changed by another program")
    m.editor.confirm.click()
    wait_for(lambda: not m.pending)
    assert m.export_panel.isVisible() and path.read_bytes() == b"changed by another program"
    m.save.click()
    wait_for(lambda: not m.pending)
    assert m.editor.mode == "overwrite"
    submit(m)
    assert "已导出 2 色" in m.status.text() and m.details.isVisible()
    data = path.read_bytes()
    assert data.startswith(bytes.fromhex("0001 0002 0000 F2F2 C4C4 7171 0000 0000 2323 7979 BBBB 0000 0002 0002"))
    assert data.endswith("海水\0".encode("utf-16-be"))
    assert "潮汐.png".encode("utf-16-be") not in data


def test_stale_edit_and_export_never_replace_a_newer_palette(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    c = window.details.collector
    QTest.mouseClick(c.toggle, LEFT)
    c.save.click()
    wait_for(lambda: not c.pending)
    m = manage(window)
    m.rename_color.click()
    m.editor.name.setText("本地名称")
    service = SavedPaletteService(library)
    changed = service.rename_color(m.catalog.current, m.catalog.swatches[0].id, "新名称")
    m.editor.confirm.click()
    wait_for(lambda: not m.pending)
    assert m.editor.name.text() == "本地名称" and "刷新" in m.status.text()
    m.editor.cancel.click()
    path = tmp_path / "过期.aco"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(path), ""))
    m.export.click()
    m.save.click()
    wait_for(lambda: not m.pending)
    assert m.export_panel.isVisible() and "刷新" in m.status.text() and not path.exists()
    m.back.click()
    m.reload.click()
    wait_for(lambda: not m.pending)
    assert m.catalog == changed and m.color_name.text() == "新名称"
    m.export.click()
    m.save.click()
    wait_for(lambda: not m.pending)
    assert "新名称".encode("utf-16-be") in path.read_bytes()
    assert service.catalog() == changed
    close_manager(window)
    assert c.catalog == changed


def test_deleted_target_never_redirects_pending_picks_to_another_palette(
    window: MainWindow, library: Library,
) -> None:
    c = window.details.collector
    QTest.mouseClick(c.toggle, LEFT)
    c.rows[0].pick.click()
    c.save.click()
    wait_for(lambda: not c.pending)
    first = c.catalog
    c.rows[1].pick.click()
    m = manage(window)
    m.new_palette.click()
    submit(m, "练习")
    m.delete.trigger()
    submit(m)
    close_manager(window)
    assert c.catalog.current is None and c.catalog.targets == first.targets
    assert c.rows[1].pick.isChecked() and not c.save.isEnabled()
    assert SavedPaletteService(library).catalog() == first
    m = manage(window)
    m.new_group.click()
    submit(m, "空组")
    close_manager(window)
    assert c.catalog.current is None and "空组" in c.catalog.groups
    assert c.rows[1].pick.isChecked() and "重选" in c.status.text()
    m = manage(window)
    m.tree.setCurrentItem(m.tree.palettes[first.current.id])
    wait_for(lambda: not m.pending)
    m.rename.click()
    submit(m, "保留的另一盘")
    close_manager(window)
    assert c.catalog.current is None and c.catalog.targets[0].name == "保留的另一盘"
    assert c.rows[1].pick.isChecked() and not c.save.isEnabled() and "重选" in c.status.text()


def test_long_names_and_eight_swatches_in_compact_and_wide_windows(
    window: MainWindow, library: Library,
) -> None:
    service = SavedPaletteService(library)
    catalog = service.create_palette(NewPalette("沿岸逆光写生" * 12))
    long_group = "逆光人像明暗交界线" * 12
    service.create_group(long_group)
    for i in range(8):
        catalog = service.add_color(catalog.current, f"#AA33{i:02X}", "浅粉色晚霞" * 12)
    m = manage(window)

    def check_row(*items: QWidget) -> None:
        for item in items:
            assert item.isVisible() and item.parentWidget().rect().contains(item.geometry())
        for left, right in zip(items, items[1:]):
            assert left.geometry().right() < right.geometry().left()

    m.resize(820, 480)
    wait_for(lambda: m.width() == 820 and m.height() == 480)
    assert "…" in m.title.text() and "…" in m.color_name.text()
    check_row(m.title, m.count, m.set_target, m.more)
    check_row(m.sample, m.color_name, m.rename_color, m.copy, m.left, m.right, m.remove)
    assert m.title.sizeHint().width() <= m.title.width()
    assert m.color_name.sizeHint().width() <= m.color_name.width()
    m.add.click()
    e = m.editor
    wait_for(e.value.isVisible)
    check_row(e.title, e.pick, e.value, e.name, e.cancel, e.confirm)
    assert e.geometry().bottom() < m.grid.geometry().top()
    assert e.value.width() >= e.value.fontMetrics().horizontalAdvance("#FFFFFF")
    e.cancel.click()
    m.resize(1140, 610)
    grid = m.grid
    wait_for(lambda: grid.count() == 8 and not grid.verticalScrollBar().isVisible())
    assert grid.horizontalScrollBar().maximum() == grid.verticalScrollBar().maximum() == 0
    assert all(grid.viewport().rect().contains(grid.visualItemRect(grid.item(i))) for i in range(8))

    m.resize(820, 480)
    pos = m.tree.visualItemRect(m.tree.groups[long_group]).center()
    QTest.mouseClick(m.tree.viewport(), LEFT, pos=pos)
    wait_for(m.manage_group.isVisible)
    assert m.group == long_group and "…" in m.title.text() and long_group in m.title.toolTip()
    check_row(m.title, m.count, m.manage_group, m.dissolve_button)
    assert m.title.sizeHint().width() <= m.title.width() and not m.more.isVisible()


def test_management_preserves_an_unsent_new_palette_draft(window: MainWindow, library: Library) -> None:
    collector = window.details.collector
    QTest.mouseClick(collector.toggle, LEFT)
    collector.rows[0].pick.click()
    collector.save.click()
    wait_for(lambda: not collector.pending)
    previous = collector.catalog.current
    collector.rows[1].pick.click()
    collector.create.click()
    collector.group.setEditText("新练习")
    collector.name.setText("海雾")
    m = manage(window)
    m.rename_color.click()
    submit(m, "青蓝")
    m.new_group.click()
    submit(m, "新的空组")
    close_manager(window)
    assert collector.editor.isVisible() and collector.name.text() == "海雾"
    assert collector.group.currentText() == "新练习" and collector.group.findText("新的空组") >= 0
    assert collector.rows[1].pick.isChecked()
    collector.save.click()
    wait_for(lambda: not collector.pending)
    assert collector.catalog.current.label == "新练习 / 海雾"
    assert [s.name for s in SavedPaletteService(library).catalog(previous.id).swatches] == ["青蓝"]


def test_main_window_close_waits_for_submitted_color(
    window: MainWindow, library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    m = manage(window)
    m.new_palette.click()
    submit(m, "等待写入")
    started, release = Event(), Event()
    owner = get_ident()
    add = SavedPaletteService.add_color

    def blocked(
        service: SavedPaletteService, palette: PaletteTarget, value: str, name: str = "",
    ) -> PaletteCatalog:
        assert get_ident() != owner
        started.set()
        assert release.wait(6)
        return add(service, palette, value, name)

    monkeypatch.setattr(SavedPaletteService, "add_color", blocked)
    m.add.click()
    m.editor.value.setText("aa3355")
    m.editor.confirm.click()
    try:
        wait_for(started.is_set)
        assert not m.editor.confirm.isEnabled()
        window.close()
        assert window.isVisible() and m.pending
    finally:
        release.set()
    wait_for(lambda: not window.isVisible())
    assert [s.hex for s in SavedPaletteService(library).catalog().swatches] == ["#AA3355"]
