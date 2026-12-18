"""Exercise the desktop backup flow with a Qt event loop and temporary libraries."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog

from iris.domain.library import Library
from iris.services import AssetService, ImportService, LibraryService, TrashService
from iris.services.backup import BackupCancelled, BackupProgress, BackupService
from iris.ui.main_window import MainWindow


def wait_for(check: Callable[[], bool]) -> None:
    loop = QEventLoop()
    timer, timeout = QTimer(), QTimer()
    timer.timeout.connect(lambda: loop.quit() if check() else None)
    timeout.timeout.connect(loop.quit)
    timer.start(10)
    timeout.start(10000)
    loop.exec()
    timer.stop()
    timeout.stop()
    assert check()


@pytest.fixture
def library(tmp_path: Path) -> Library:
    library = LibraryService().create(tmp_path / "素材库.irislib", "<b>绘画参考</b>")
    for color in ("teal", "purple"):
        path = tmp_path / f"{color}.png"
        with Image.new("RGB", (32, 24), color) as image:
            image.save(path)
        assert ImportService(library).import_file(path).status == "imported"
    asset = AssetService(library).list_assets().items[0]
    assert TrashService(library).move_to_trash([asset.id]) == 1
    return library


@pytest.fixture
def window() -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow()
    window.resize(840, 520)
    window.show()
    try:
        yield window
    finally:
        if window.isVisible():
            window.close()
            wait_for(lambda: not window.isVisible())
        window.deleteLater()
        app.processEvents()


def test_create_verify_and_restore_without_switching(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    window.open_library(library.root)
    wait_for(lambda: window.model.rowCount() == 1)
    window.header.backup.trigger()
    create = window.backup_dialog
    assert create is not None and window._busy and window.model.paging_paused
    assert create.source.isReadOnly() and create.source.text() == str(library.root)
    assert not create.start.isEnabled() and not create.verify.isVisible()
    target = tmp_path / "完整备份"
    target.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args, **kw: str(target))
    create.choose_destination.click()
    assert create.start.isEnabled()
    create.start.click()
    wait_for(lambda: not create.busy)
    assert create.report and create.report.count == 2 and create.report.root == target
    assert create.detail.textFormat() == Qt.TextFormat.PlainText
    assert library.name in create.detail.text()
    assert create.verify.isVisible() and not create.open_button.isVisible()
    create.verify.click()
    wait_for(lambda: not create.busy)
    assert "校验通过" in create.status.text() and create.report.library_id == library.id
    create.dismiss.click()
    wait_for(lambda: window.backup_dialog is None and not window._busy)
    assert not window.model.paging_paused

    window.header.restore.trigger()
    restore = window.backup_dialog
    assert restore is not None
    restore.choose_source.click()
    restore.destination.setText(str(library.root))
    restore.start.click()
    wait_for(lambda: not restore.busy)
    assert restore.report is None and "失败" in restore.status.text()
    assert restore.start.isEnabled() and not restore.open_button.isVisible()
    new = tmp_path / "恢复.irislib"
    restore.destination.setText(str(new))
    restore.start.click()
    wait_for(lambda: not restore.busy)
    assert restore.open_button.isVisible() and restore.open_root is None
    restore.dismiss.click()
    wait_for(lambda: window.backup_dialog is None)
    assert window.model.library == library and not window._busy
    restored = LibraryService().open(new)
    assert restored.id == library.id
    expected = AssetService(library).list_assets(trashed=True)
    assert expected.total == 1 and AssetService(restored).list_assets(trashed=True) == expected


def test_verify_and_open_restored_library_from_welcome(
    window: MainWindow, library: Library, tmp_path: Path,
) -> None:
    source = BackupService().create(library, tmp_path / "备份").root
    assert not window.header.backup.isEnabled() and window.header.restore.isEnabled()
    window.header.restore.trigger()
    dialog = window.backup_dialog
    assert dialog is not None and not dialog.verify.isEnabled()
    dialog.source.setText("relative")
    dialog.verify.click()
    assert not dialog.busy and "绝对路径" in dialog.detail.text()
    dialog.source.setText(str(source))
    assert dialog.verify.isEnabled() and not dialog.start.isEnabled()
    dialog.verify.click()
    wait_for(lambda: not dialog.busy)
    assert dialog.report and dialog.report.count == 2 and not dialog.open_button.isVisible()
    destination = tmp_path / "新库.irislib"
    dialog.destination.setText(str(destination))
    assert dialog.report is None
    dialog.start.click()
    wait_for(lambda: not dialog.busy)
    assert window.model.library is None and dialog.open_button.isVisible()
    dialog.open_button.click()
    wait_for(lambda: window.backup_dialog is None and window.model.rowCount() == 1)
    assert window.model.library.root == destination and window.model.library.id == library.id


@pytest.mark.parametrize("restore", [False, True])
def test_dismissing_dialog_resumes_deferred_search(
    window: MainWindow, library: Library, restore: bool,
) -> None:
    window.open_library(library.root)
    wait_for(lambda: window.model.rowCount() == 1)
    asset = window.model.asset(0)
    window.search.text.setText(asset.image.name)
    assert window.model._delay.isActive()
    action = window.header.restore if restore else window.header.backup
    action.trigger()
    dialog = window.backup_dialog
    assert dialog is not None and window.model.paging_paused
    wait_for(lambda: not window.model._delay.isActive())
    assert window.stack.currentWidget() is window.loading and window.model.rowCount() == 0
    dialog.dismiss.click()
    wait_for(lambda: window.stack.currentWidget() is window.grid and window.model.rowCount() == 1)
    assert window.model.query.text == asset.image.name and window.model.asset(0) == asset


@pytest.mark.parametrize("close", [False, True])
def test_cancel_waits_for_worker_before_retry_or_window_close(
    window: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, close: bool,
) -> None:
    cancelled, release = Event(), Event()
    owner = get_ident()
    verify = BackupService.verify

    def paused(
        self: BackupService, source: Path, *, cancel: Event, on_progress: Callable[[BackupProgress], None],
    ) -> None:
        assert get_ident() != owner
        on_progress(BackupProgress("正在校验原图", 1, 4))
        assert cancel.wait(10)
        cancelled.set()
        assert release.wait(10)
        raise BackupCancelled()

    monkeypatch.setattr(BackupService, "verify", paused)
    window.header.restore.trigger()
    dialog = window.backup_dialog
    assert dialog is not None
    dialog.source.setText(str(tmp_path))
    dialog.verify.click()
    try:
        wait_for(lambda: dialog.bar.isVisible() and dialog.bar.value() == dialog.bar.maximum() // 4)
        assert "校验原图" in dialog.status.text() and not dialog.source.isEnabled()
        if close:
            window.close()
        else:
            dialog.cancel.click()
        wait_for(cancelled.is_set)
        assert dialog.busy and not dialog.cancel.isEnabled() and window.isVisible()
        assert window.backup_dialog is dialog and window._busy
    finally:
        release.set()
    if close:
        wait_for(lambda: not window.isVisible() and window.backup_dialog is None)
    else:
        wait_for(lambda: not dialog.busy)
        assert "已取消" in dialog.status.text() and not dialog.bar.isVisible()
        assert dialog.source.isEnabled() and dialog.verify.isEnabled() and dialog.report is None
        monkeypatch.setattr(BackupService, "verify", verify)
        dialog.verify.click()
        wait_for(lambda: not dialog.busy)
        assert "失败" in dialog.status.text() and "缺失" in dialog.detail.text()
