"""The desktop prompts for consent before any automatic or manual upgrade."""

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from threading import Event

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from iris.domain.library import Library
from iris.infrastructure.database import library as database
from iris.infrastructure.storage.backup import LocalBackupStore
from iris.services import BackupService, LibraryService
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll = QTimer(loop)
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    poll.start(10)
    QTimer.singleShot(10000, loop, loop.quit)
    loop.exec()
    assert ready()


@pytest.fixture
def old(tmp_path: Path) -> Library:
    library = LibraryService().create(tmp_path / "旧画集.irislib")
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            db.execute("BEGIN IMMEDIATE")
            database._migrate_0_to_1(db, library.id)
            for n in range(1, 9):
                getattr(database, f"_migrate_{n}_to_{n+1}")(db)
        (library.root / "library.db").write_bytes(db.serialize())
    return library


@pytest.fixture
def startup(old: Library, tmp_path: Path) -> Iterator[MainWindow]:
    app = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    session = DesktopSession(tmp_path / "settings.ini")
    assert session.remember(old)
    before = (old.root / "library.db").read_bytes()
    window = MainWindow(session=session)
    window.show()
    try:
        wait_for(lambda: window.upgrade_dialog is not None)
        assert window._busy and window.model.library is None
        assert window.upgrade_dialog.name.text() == old.name
        assert window.upgrade_dialog.upgrade.source_version == 9
        assert window.upgrade_dialog.upgrade.target_version == database.SCHEMA_VERSION
        assert (old.root / "library.db").read_bytes() == before
        yield window
    finally:
        window.close()
        wait_for(lambda: not window.isVisible())
        window.deleteLater()
        app.processEvents()


def test_cancel_startup_and_manual_switch_keep_databases_and_preferences(
    old: Library, startup: MainWindow, tmp_path: Path,
) -> None:
    before = (old.root / "library.db").read_bytes()
    dialog = startup.upgrade_dialog
    assert dialog.backup.isChecked() and not dialog.start.isEnabled()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    wait_for(lambda: not startup._busy)
    assert startup.model.library is None
    assert startup._session.last_library() == (old.root, old.id)
    other = LibraryService().create(tmp_path / "另一个库")
    startup.open_library(other.root)
    wait_for(lambda: startup.model.library == other and not startup._busy)
    startup.open_library(old.root)
    wait_for(lambda: startup.upgrade_dialog is not None)
    startup.upgrade_dialog.cancel.click()
    assert startup.model.library == other and not startup._busy
    assert startup._session.last_library() == (other.root, other.id)
    assert (old.root / "library.db").read_bytes() == before
    assert not list((old.root / "backups").iterdir())


def test_target_error_then_retry_with_verified_backup(
    old: Library, startup: MainWindow, tmp_path: Path,
) -> None:
    dialog = startup.upgrade_dialog
    dialog.destination.setText(str(tmp_path))
    dialog.start.click()
    wait_for(lambda: not dialog.busy)
    assert dialog.isVisible() and startup.model.library is None
    assert database.inspect_database(old.root / "library.db", old.id) == 9
    backup = tmp_path / "升级前备份"
    dialog.destination.setText(str(backup))
    dialog.start.click()
    wait_for(lambda: not startup._busy and startup.model.library == old)
    assert startup.upgrade_dialog is None
    assert BackupService().verify(backup).schema_version == 9
    assert database.inspect_database(old.root / "library.db", old.id) == database.SCHEMA_VERSION


def test_cancel_in_progress_prevents_upgrade(
    old: Library, startup: MainWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = LocalBackupStore.create_locked
    started, release = Event(), Event()

    def paused(*args, **kwargs):
        started.set()
        assert release.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(LocalBackupStore, "create_locked", paused)
    dialog = startup.upgrade_dialog
    dialog.destination.setText(str(tmp_path / "备份"))
    dialog.start.click()
    try:
        wait_for(started.is_set)
        dialog.cancel.click()
        assert startup._busy and not dialog.start.isEnabled()
    finally:
        release.set()
    wait_for(lambda: not startup._busy)
    assert startup.model.library is None and startup.upgrade_dialog is None
    assert database.inspect_database(old.root / "library.db", old.id) == 9


def test_direct_upgrade_requires_explicit_choice(old: Library, startup: MainWindow) -> None:
    dialog = startup.upgrade_dialog
    dialog.backup.click()
    assert dialog.start.text() == "直接升级" and not dialog.destination.isVisible()
    dialog.start.click()
    wait_for(lambda: not startup._busy and startup.model.library == old)
    prior, = (old.root / "backups").glob("*.db")
    assert database.inspect_database(prior, old.id) == 9


@pytest.mark.parametrize("stage", ["recovery", "navigation"])
def test_open_failure_after_commit_cannot_retry_migration(
    old: Library, startup: MainWindow, monkeypatch: pytest.MonkeyPatch, stage: str,
) -> None:
    dialog = startup.upgrade_dialog
    stopped, release = Event(), Event()

    def fail(*args: object) -> None:
        stopped.set()
        assert release.wait(10)
        raise ValueError("private path")

    with monkeypatch.context() as patch:
        if stage == "recovery":
            patch.setattr(LibraryService, "_recover", staticmethod(fail))
        else:
            patch.setattr("iris.ui.main_window._navigation", fail)
        dialog.backup.click()
        dialog.start.click()
        try:
            wait_for(stopped.is_set)
            if stage == "navigation":
                QTest.keyClick(dialog, Qt.Key.Key_Escape)
        finally:
            release.set()
        wait_for(lambda: not startup._busy or not dialog.busy)
        assert startup.upgrade_dialog is None and startup.model.library is None
        assert "已升级" in startup.footer.message.text() and "private path" not in startup._details
    assert database.inspect_database(old.root / "library.db", old.id) == database.SCHEMA_VERSION
    startup.open_library(old.root)
    wait_for(lambda: not startup._busy and startup.model.library == old)
    assert len(list((old.root / "backups").glob("*.db"))) == 1
