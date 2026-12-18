"""A saved rule opens in the normal paged grid and stays distinct from manual folders."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from iris.services import (
    AssetQuery, AssetService, ColorFilter, FolderService, ImportService, LibraryService,
    MetadataPatch, MetadataService, PaletteService, SmartFolder, SmartFolderService, TrashService,
)
from iris.ui import colors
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


@pytest.fixture
def window(tmp_path: Path) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    library = LibraryService().create(tmp_path / "练习.irislib")
    keys = []
    for i, color in enumerate(("#2266AA", "#2266AB", "#FF8800")):
        source = tmp_path / f"素材-{i}.png"
        with Image.new("RGB", (32, 24), color) as image:
            image.save(source)
        keys.append(ImportService(library).import_file(source).operation.asset.id)
    folders = FolderService(library)
    parent = folders.create("造型")
    leaf = folders.create("光影", parent.id)
    folders.add_assets(leaf.id, keys[:2])
    MetadataService(library).update(keys, MetadataPatch(add_tags=("速写",), author="A & B", rating=4))
    browser = MainWindow()
    browser.resize(840, 520)
    browser.show()
    try:
        browser.open_library(library.root)
        wait_for(lambda: browser.model.rowCount() == 3)
        yield browser
    finally:
        browser.close()
        wait_for(lambda: not browser.isVisible())
        browser.deleteLater()
        app.processEvents()


def scope(window: MainWindow) -> UUID:
    return next(item.id for item in window.folders.folders if item.name == "光影")


def open_rule(window: MainWindow, rule: SmartFolder) -> None:
    actions = window.folders.smart.menu().actions()
    next(item for item in actions if item.data() == str(rule.id)).trigger()
    wait_for(lambda: not window._busy and window.folders.smart.active == rule)


def create_rule(window: MainWindow, name: str = "已评分") -> SmartFolder:
    window.search.rating.setCurrentIndex(window.search.rating.findData(4))
    window.folders.smart_new.click()
    dialog = window.smart_dialog
    assert dialog is not None
    dialog.name.setText(name)
    dialog.save.click()
    wait_for(lambda: window.smart_dialog is None and not window._busy and window.model.rowCount() == 3)
    assert window.folders.smart.active is not None
    return window.folders.smart.active


def test_save_without_precomputed_members_and_reopen(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, panel, search = window.model, window.folders, window.search
    service = SmartFolderService(model.library)
    folder_id = scope(window)
    panel.tree.setCurrentItem(panel.tree.items[folder_id])
    wait_for(lambda: model.rowCount() == 2)
    search.field.setCurrentIndex(search.field.findData("author"))
    search.text.setText("A & B")
    search.tag.setCurrentIndex(search.tag.findData("速写"))
    search.rating.setCurrentIndex(search.rating.findData(4))
    search.orientation.setCurrentIndex(search.orientation.findData("landscape"))
    search.format.setCurrentIndex(search.format.findData("PNG"))
    workers = []
    create = SmartFolderService.create

    def record(*args, **kwargs) -> SmartFolder:
        workers.append(get_ident())
        return create(*args, **kwargs)

    monkeypatch.setattr(SmartFolderService, "create", record)
    panel.smart_new.click()
    editor = window.smart_dialog
    assert editor is not None and editor.scope.currentText() == "造型 / 光影"
    editor.name.setText(" 光线 & 造型 ")
    editor.color.setText("#2266aa")
    editor.tolerance.setText("0")
    editor.save.click()
    wait_for(lambda: window.smart_dialog is None and not window._busy and model.query.color is not None)
    assert len(workers) == 1 and workers[0] != get_ident()
    rule, = service.list_folders()
    assert rule.name == "光线 & 造型" and rule.folder_id == folder_id
    assert rule.query == model.query == search.query() == AssetQuery(
        text="A & B", field="author", tag="速写", rating=4, format="PNG",
        orientation="landscape", color=ColorFilter("#2266AA", 0),
    )
    wait_for(lambda: window.empty.isVisible())
    assert not panel.remove.isVisible() and not panel.more.isEnabled()
    assert not panel.all_assets.isChecked() and search.colors.isVisible()
    wait_for(search.colors.index.isEnabled)
    search.colors.index.click()
    wait_for(lambda: not window._busy and model.rowCount() == 1)
    assert model.asset(0).image.name == "素材-0.png"
    search.text.setText("别的作者")
    wait_for(lambda: window.empty.isVisible())
    assert "*" in panel.smart.text()
    assert service.get(rule.id) == rule
    open_rule(window, rule)
    wait_for(lambda: model.rowCount() == 1)
    assert "*" not in panel.smart.text()
    panel.all_assets.click()
    wait_for(lambda: model.rowCount() == 3)
    assert panel.smart.active is None and not search.query().active and model.folder_id is None
    window.open_library(model.library.root)
    wait_for(lambda: not window._busy and model.rowCount() == 3)
    open_rule(window, rule)
    wait_for(lambda: model.rowCount() == 1)
    assert model.folder_id == folder_id and model.query == rule.query


def test_smart_edit_retry_and_delete_keep_all_assets(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SmartFolderService(window.model.library)
    rule = create_rule(window)
    window.folders.smart_new.click()
    draft = window.smart_dialog
    draft.name.setText("已评分")
    draft.save.click()
    wait_for(draft.error.isVisible)
    assert draft.save.isEnabled() and draft.rating.currentData() == 4
    draft.cancel.click()
    menu = window.folders.smart.menu()
    next(a for a in menu.actions() if a.menu()).menu().actions()[0].trigger()
    editor = window.smart_dialog
    assert editor.entry == rule
    editor.name.setText("未评分")
    editor.rating.setCurrentIndex(editor.rating.findData(0))
    editor.save.click()
    wait_for(lambda: window.smart_dialog is None and not window._busy and window.empty.isVisible())
    current = service.get(rule.id)
    assert current.name == "未评分" and current.query.rating == 0
    assert window.model.query.rating == 0 and window.folders.smart.active == current
    window.folders.smart.edit.emit(current)
    editor = window.smart_dialog
    original = QMessageBox.exec
    calls = []

    def confirm(box: QMessageBox) -> int:
        target = box.defaultButton()
        assert target.text() == "取消"
        if calls:
            target = next(b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole)
        calls.append(box.text())
        QTimer.singleShot(0, target.click)
        return original(box)

    monkeypatch.setattr(QMessageBox, "exec", confirm)
    editor.remove.click()
    assert window.smart_dialog is editor and service.list_folders() == (current,)
    editor.remove.click()
    wait_for(lambda: window.smart_dialog is None and not window._busy and window.model.rowCount() == 3)
    assert not service.list_folders() and len(calls) == 2
    assert window.folders.smart.active is None and window.folders.all_assets.isChecked()
    assert not window.model.query.active


def test_stale_rule_scope_never_retargets_same_name(window: MainWindow) -> None:
    model, panel = window.model, window.folders
    folders, service = FolderService(model.library), SmartFolderService(model.library)
    old = scope(window)
    rule = service.create("文件夹限定", AssetQuery(), folder_id=old)
    window.refresh()
    wait_for(lambda: not window._busy)
    open_rule(window, rule)
    wait_for(lambda: model.rowCount() == 2)
    parent = next(item.parent_id for item in panel.folders if item.id == old)
    folders.delete(old)
    new = folders.create("光影", parent)
    folders.add_assets(new.id, [model.asset(0).id])
    # An unrelated edit may only refresh navigation. A stale rule still invalidates the grid.
    window.refresh(reload=False)
    wait_for(lambda: not window._busy and window.empty.isVisible())
    assert "失效" in window.empty.title.text() and model.folder_id == old
    window.empty.primary.click()
    dialog = window.smart_dialog
    assert dialog.scope.currentIndex() == -1 and dialog.error.isVisible()
    dialog.save.click()
    assert dialog.isEnabled() and not service.get(rule.id).available
    dialog.scope.setCurrentIndex(dialog.scope.findData(str(new.id)))
    dialog.save.click()
    wait_for(lambda: not window._busy and model.rowCount() == 1)
    assert service.get(rule.id).folder_id == new.id


def test_dynamic_membership_and_switch_library(window: MainWindow, tmp_path: Path) -> None:
    model, panel = window.model, window.folders
    rule = create_rule(window)
    key = model.asset(0).id
    window.grid.setCurrentIndex(model.index(0))
    window.edit_metadata()
    wait_for(lambda: window.metadata.data is not None)
    window.metadata.save_requested.emit(MetadataPatch(rating=5))
    wait_for(lambda: not window._busy and model.rowCount() == 2)
    assert panel.smart.active == rule
    trash = TrashService(model.library)
    trash.move_to_trash([model.asset(0).id])
    window.refresh()
    wait_for(lambda: not window._busy and model.rowCount() == 1)
    panel.trash.click()
    wait_for(lambda: model.trashed and model.rowCount() == 1)
    assert not panel.smart.isVisible() and not panel.boards.isVisible()
    assert panel.smart.active is None
    panel.all_assets.click()
    wait_for(lambda: not model.trashed and model.rowCount() == 2)
    assert key in {model.asset(i).id for i in range(2)}
    open_rule(window, rule)
    wait_for(lambda: model.rowCount() == 1)
    window.open_library(tmp_path / "新库", create=True)
    wait_for(lambda: model.library.root == tmp_path / "新库")
    assert not panel.smart.active and not panel.smart.entries and not window.search.query().active
    assert model.rowCount() == 0


def test_invalid_input_and_concurrent_revision_conflict(window: MainWindow) -> None:
    panel = window.folders
    panel.smart_new.click()
    editor = window.smart_dialog
    editor.name.setText("无条件")
    editor.save.click()
    assert editor.error.isVisible() and editor.isEnabled()
    editor.color.setText("wrong")
    editor.save.click()
    assert "色值" in editor.error.text()
    QTest.keyClick(editor, Qt.Key.Key_Escape)
    assert window.smart_dialog is None
    rule = create_rule(window)
    panel.smart.edit.emit(rule)
    editor = window.smart_dialog
    service = SmartFolderService(window.model.library)
    updated = service.update(replace(rule, name="另一窗口", query=AssetQuery(rating=5)))
    editor.name.setText("不覆盖")
    editor.save.click()
    wait_for(editor.error.isVisible)
    assert service.get(rule.id) == updated and editor.name.text() == "不覆盖"
    editor.cancel.click()
    window.refresh()
    wait_for(lambda: not window._busy and window.empty.isVisible())
    assert window.model.query.rating == 5 and panel.smart.active == updated


def test_fractional_tolerance_and_combined_panels(window: MainWindow) -> None:
    model, panel = window.model, window.folders
    for asset in AssetService(model.library).list_assets().items:
        PaletteService(model.library).ensure(asset.id)
    rule = SmartFolderService(model.library).create(
        "冷色", AssetQuery(color=ColorFilter("#2266AA", 1.25)),
    )
    window.refresh()
    wait_for(lambda: not window._busy)
    open_rule(window, rule)
    wait_for(lambda: model.rowCount() == 2)
    window.search.ai.click()
    wait_for(lambda: window.ai.tasks.idle() and not window.ai._action)
    assert window.width() == 840 and window.height() == 520 and panel.tree.height() >= 34
    assert model.query == window.search.query() == rule.query
    window.search.colors.tolerance.setValue(0)
    wait_for(lambda: model.rowCount() == 1)
    assert window.search.query().color.tolerance == 0
    open_rule(window, rule)
    wait_for(lambda: model.rowCount() == 2)
    assert window.ai.isHidden() and model.query == rule.query

def test_open_color_rule_does_not_index_previous_selection(window: MainWindow) -> None:
    model = window.model
    service = PaletteService(model.library)
    rule = SmartFolderService(model.library).create("红色", AssetQuery(color=ColorFilter("#FF8800", 0)))
    window.refresh()
    wait_for(lambda: not window._busy and model.rowCount() == 3)
    window.grid.setCurrentIndex(model.index(0))
    assert len(window.grid.selectedIndexes()) == 1
    open_rule(window, rule)
    wait_for(lambda: window.empty.isVisible() and window.search.colors.pick.isEnabled())
    assert service.counts() == (0, 3)


def test_color_rule_waits_for_old_inspection_to_publish(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = window.model
    rule = SmartFolderService(model.library).create("蓝色", AssetQuery(color=ColorFilter("#2266AA", 0)))
    window.refresh()
    wait_for(lambda: not window._busy and model.rowCount() == 3)
    entered, release = Event(), Event()
    inspect = colors._inspect

    def pause(service, selected):
        if selected:
            entered.set()
            assert release.wait(10)
        return inspect(service, selected)

    monkeypatch.setattr(colors, "_inspect", pause)
    row = next(i for i in range(3) if model.asset(i).image.name == "素材-0.png")
    window.grid.setCurrentIndex(model.index(row))
    window.search.palette_button.click()
    wait_for(entered.is_set)
    try:
        open_rule(window, rule)
        wait_for(window.empty.isVisible)
    finally:
        release.set()
    wait_for(lambda: model.rowCount() == 1 and model.query == rule.query)
    assert model.asset(0).image.name == "素材-0.png"


def test_repeated_navigation_preserves_full_rule_text_and_single_submenu(window: MainWindow) -> None:
    model, menu = window.model, window.folders.smart
    prefix = "Z" * 32767
    MetadataService(model.library).update([model.asset(0).id], MetadataPatch(author=prefix))
    rule = SmartFolderService(model.library).create(
        "长关键字", AssetQuery(text=prefix + "更多限定词", field="author"),
    )
    for _ in range(5):
        window.refresh()
        wait_for(lambda: not window._busy)
    assert len(menu.menu().findChildren(QMenu)) == 1
    open_rule(window, rule)
    wait_for(window.empty.isVisible)
    assert model.query == window.search.query() == rule.query
    menu.edit.emit(rule)
    assert window.smart_dialog.text.text() == rule.query.text
    window.smart_dialog.cancel.click()
