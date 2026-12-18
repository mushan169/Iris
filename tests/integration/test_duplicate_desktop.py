"""Review generated duplicate candidates, with a real Qt event loop and temporary library."""

from collections.abc import Callable, Iterator
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPlainTextEdit

from iris.domain.library import Library, LibraryError
from iris.services import AssetService, DuplicateService, ImportService, LibraryService, TrashService
from iris.ui.duplicates import DuplicateDialog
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
def library(tmp_path: Path) -> Library:
    lib = LibraryService().create(tmp_path / "相似图练习.irislib")
    with Image.new("RGB", (96, 64), "#445E7B") as image:
        image.paste("#F0B54C", (23, 5, 83, 23))
        image.paste("#A13732", (8, 27, 40, 49))
        for name in ("构图.png", "副本.bmp", "缩小.jpg"):
            source = tmp_path / name
            if name.endswith(".jpg"):
                with image.resize((48, 32)) as small:
                    small.save(source)
            else:
                image.save(source)
            assert ImportService(lib).import_file(source).status == "imported"
    return lib


@pytest.fixture
def window(library: Library) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    browser = MainWindow()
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


def open_review(window: MainWindow) -> DuplicateDialog:
    window.header.duplicates.click()
    dialog = window.duplicates
    assert dialog is not None and dialog.isVisible() and window._busy
    assert dialog.threshold.currentData() == 6
    assert dialog.message.isVisible() and not dialog.cards.isVisible()
    return dialog


@pytest.fixture
def confirmations(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    """Choose the default first, then the destructive button only on a second request."""
    execute = QMessageBox.exec
    calls = []

    def respond(box: QMessageBox) -> int:
        target = box.defaultButton()
        if calls:
            target = next(
                b for b in box.buttons() if box.buttonRole(b) == QMessageBox.ButtonRole.DestructiveRole
            )
        calls.append((box.text(), box.defaultButton().text(), box.escapeButton().text()))
        QTimer.singleShot(0, target.click)
        return execute(box)

    monkeypatch.setattr(QMessageBox, "exec", respond)
    return calls


def test_compare_navigate_confirm_one_and_restore(
    window: MainWindow, library: Library, confirmations: list[tuple[str, str, str]],
) -> None:
    dialog = open_review(window)
    dialog.resize(760, 450)
    dialog.scan.click()
    wait_for(dialog.cards.isVisible)
    assert "3 对" in dialog.status.text() and "0 位" in dialog.distance.text()
    assert not dialog.previous.isEnabled() and dialog.next.isEnabled()
    first = dialog.left.asset, dialog.right.asset
    assert {a.image.format for a in first} == {"PNG", "BMP"}
    for card in (dialog.left, dialog.right):
        assert len(card.canvas.scene().items()) == 1
        assert card.asset.image.sha256[:8] in card.info.text()
    dialog.next.click()
    wait_for(dialog.cards.isVisible)
    assert "2 / 3" in dialog.position.text() and dialog.previous.isEnabled()
    assert (dialog.left.asset, dialog.right.asset) != first
    dialog.previous.click()
    wait_for(dialog.cards.isVisible)
    assert (dialog.left.asset, dialog.right.asset) == first

    selected, keep = first
    dialog.left.move.click()
    assert len(confirmations) == 1 and selected.image.name in confirmations[0][0]
    assert confirmations[0][1:] == ("取消", "取消")
    assert not dialog.moved and AssetService(library).list_assets().total == 3
    dialog.left.move.click()
    wait_for(lambda: dialog.moved == 1 and dialog.cards.isVisible())
    assert "1 / 1" in dialog.position.text() and not dialog.next.isEnabled()
    assert selected not in (dialog.left.asset, dialog.right.asset)
    assert keep in (dialog.left.asset, dialog.right.asset)
    assert (library.root / selected.image.relative_path).is_file()
    dialog.close_button.click()
    wait_for(lambda: not window._busy and window.model.rowCount() == 2)
    window.folders.trash.click()
    wait_for(lambda: window.model.trashed and window.model.rowCount() == 1)
    assert window.model.asset(0).id == selected.id and not window.header.duplicates.isVisible()
    window.grid.setCurrentIndex(window.model.index(0))
    window.folders.restore.click()
    wait_for(lambda: not window._busy and window.model.rowCount() == 0)
    window.folders.all_assets.click()
    wait_for(lambda: not window.model.trashed and window.model.rowCount() == 3)
    assert AssetService(library).get_asset(selected.id) == selected


@pytest.mark.parametrize("close", [False, True])
def test_cancel_and_resume_or_wait_for_worker_on_close(
    window: MainWindow, monkeypatch: pytest.MonkeyPatch, close: bool,
) -> None:
    dialog = open_review(window)
    started, release = Event(), Event()
    computed = []
    original = DuplicateService._digest

    def pause(service: DuplicateService, key: UUID) -> bytes:
        computed.append((key, get_ident()))
        started.set()
        assert release.wait(10)
        return original(service, key)

    monkeypatch.setattr(DuplicateService, "_digest", pause)
    dialog.scan.click()
    try:
        wait_for(started.is_set)
        assert dialog.cancel.isVisible() and not dialog.threshold.isEnabled()
        if close:
            window.close()
            assert window.isVisible() and dialog.isVisible()
        else:
            dialog.cancel.click()
            assert not dialog.cancel.isEnabled()
    finally:
        release.set()
    if close:
        wait_for(lambda: not window.isVisible())
        assert window.duplicates is None and len(computed) == 1
        return
    wait_for(lambda: dialog.scan.isVisible() and "已停止" in dialog.message.text())
    assert len(computed) == 1 and dialog.threshold.isEnabled()
    dialog.scan.click()
    wait_for(dialog.cards.isVisible)
    assert len(computed) == len({key for key, _ in computed}) == 3
    assert all(thread != get_ident() for _, thread in computed)
    dialog.threshold.setCurrentIndex(0)
    assert dialog.message.isVisible() and dialog.left.asset is None
    dialog.scan.click()
    wait_for(dialog.cards.isVisible)
    assert "1 / 1" in dialog.position.text() and len(computed) == 3


def test_failed_digest_can_be_retried_and_details_do_not_expose_paths(
    window: MainWindow, library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    dialog = open_review(window)
    original = DuplicateService._digest
    failed = window.model.asset(0)
    details = []

    def fail_one(service: DuplicateService, key: UUID) -> bytes:
        if key == failed.id:
            raise LibraryError(f"模拟读取失败 {library.root}")
        return original(service, key)

    def inspect(box: QDialog) -> int:
        details.append(box.findChild(QPlainTextEdit).toPlainText())
        return 0

    with monkeypatch.context() as patch:
        patch.setattr(DuplicateService, "_digest", fail_one)
        patch.setattr(QDialog, "exec", inspect)
        dialog.scan.click()
        wait_for(dialog.cards.isVisible)
        assert "1 / 1" in dialog.position.text() and dialog.details.isVisible()
        dialog.details.click()
        assert failed.image.name in details[0] and str(library.root) not in details[0]
    dialog.scan.click()
    wait_for(dialog.cards.isVisible)
    assert "1 / 3" in dialog.position.text() and not dialog.details.isVisible()


def test_keep_moved_after_preview_rejects_confirmation_and_rescans(
    window: MainWindow, library: Library, confirmations: list[tuple[str, str, str]],
) -> None:
    dialog = open_review(window)
    dialog.scan.click()
    wait_for(dialog.cards.isVisible)
    selected, keep = dialog.right.asset, dialog.left.asset
    dialog.right.move.click()
    TrashService(library).move_to_trash([keep.id])
    dialog.right.move.click()
    wait_for(lambda: dialog.message.isVisible() and dialog.scan.isEnabled())
    assert "重新扫描" in dialog.status.text() and len(confirmations) == 2
    assert dialog.moved == 0 and AssetService(library).get_asset(selected.id) == selected
    dialog.scan.click()
    wait_for(dialog.cards.isVisible)
    assert "1 / 1" in dialog.position.text() and keep not in (dialog.left.asset, dialog.right.asset)
    dialog.close_button.click()
    wait_for(lambda: not window._busy and window.model.rowCount() == 2)


def test_move_requires_confirmation_and_both_verified_originals(library: Library) -> None:
    assets = AssetService(library)
    selected, keep, _ = assets.list_assets().items
    service = TrashService(library)
    with pytest.raises(LibraryError):
        service.move_duplicate(selected, keep)
    with pytest.raises(LibraryError):
        service.move_duplicate(selected, selected, confirmed=True)
    path = library.root / keep.image.relative_path
    content = path.read_bytes()
    path.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
    with pytest.raises(LibraryError):
        service.move_duplicate(selected, keep, confirmed=True)
    assert assets.get_asset(selected.id) == selected and assets.get_asset(keep.id) == keep
    assert assets.list_assets(trashed=True).total == 0
