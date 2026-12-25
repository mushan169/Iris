"""Exercise desktop restarts using only temporary settings and libraries."""

import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QSettings, QTimer
from PySide6.QtWidgets import QApplication

from iris.services import LibraryService
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app() -> QApplication:
    application = QApplication.instance() or QApplication(["Iris", "-platform", "offscreen"])
    application.setQuitOnLastWindowClosed(False)
    return application


def wait_for(ready: Callable[[], bool]) -> None:
    loop = QEventLoop()
    poll = QTimer(loop)
    timeout = QTimer(loop)
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    poll.start(10)
    timeout.start(10000)
    try:
        loop.exec()
    finally:
        poll.stop()
        timeout.stop()
    assert ready()


@contextmanager
def desktop(app: QApplication, session: DesktopSession | None) -> Iterator[MainWindow]:
    window = MainWindow(session=session)
    window.show()
    try:
        wait_for(lambda: not window._busy and window.stack.currentWidget() is window.empty)
        yield window
    finally:
        window.close()
        wait_for(lambda: not window.isVisible())
        window.deleteLater()
        app.processEvents()


def test_menu_preferences_survive_immediate_exit_and_skipped_reopen(app: QApplication, tmp_path: Path) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    library = LibraryService().create(tmp_path / "绘画")
    assert session.remember(library)
    with desktop(app, session) as window:
        assert window.model.library == library
        window.app_menu.sync()
        window.app_menu.include_subfolders.trigger()
        window.app_menu.reopen_last_library.trigger()
    with desktop(app, session) as window:
        assert window.model.library is None
        assert session.last_library() == (library.root, library.id)
        window.app_menu.sync()
        assert not window.app_menu.include_subfolders.isChecked()
        assert not window.app_menu.reopen_last_library.isChecked()
        window.app_menu.reopen_last_library.trigger()
    with desktop(app, session) as window:
        assert window.model.library == library
        assert not window.folders.tree.include_subfolders
        assert window.preferences.reopen_last_library


def test_theme_menu_switches_and_persists_without_library(app: QApplication, tmp_path: Path) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    with desktop(app, session) as window:
        assert window.app_menu.dark.isChecked()
        original = window.styleSheet()
        window.app_menu.light.trigger()
        assert window.app_menu.light.isChecked() and not window.app_menu.dark.isChecked()
        assert "#f6f7fb" in window.styleSheet()
        assert window.header.palette().windowText().color().lightness() < 128
    with desktop(app, session) as window:
        assert window.preferences.light_theme and window.app_menu.light.isChecked()
        window.app_menu.dark.trigger()
        assert window.styleSheet() == original
    assert not session.preferences().light_theme


def test_restart_reopens_last_successful_selection(app: QApplication, tmp_path: Path) -> None:
    session = DesktopSession(tmp_path / "local" / "Iris" / "session.ini")
    first = tmp_path / "练习 #1, 100%.irislib"
    second = LibraryService().create(tmp_path / "速写.irislib")
    with desktop(app, session) as window:
        assert window.model.library is None and not window.footer.isVisible()
        assert not session.path.exists()
        window.open_library(first, create=True)
        wait_for(lambda: window.model.library is not None and window.stack.currentWidget() is window.empty)
        assert session.last_library() == (first, window.model.library.id)
    with desktop(app, session) as window:
        assert window.model.library.root == first
        window.open_library(second.root)
        wait_for(lambda: window.model.library == second and window.stack.currentWidget() is window.empty)
        window.open_library(tmp_path / "missing")
        wait_for(lambda: not window._busy)
        assert window.model.library == second
    with desktop(app, session) as window:
        assert window.model.library == second


@pytest.mark.parametrize("replacement", [False, True])
def test_unavailable_or_replaced_library_returns_home(
    app: QApplication, tmp_path: Path, replacement: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    library = LibraryService().create(tmp_path / "上次使用")
    assert session.remember(library)
    moved = library.root.rename(tmp_path / "已移动")
    if replacement:
        LibraryService().create(library.root)
    checked = []
    monkeypatch.setattr("iris.infrastructure.storage.library.verify_database", lambda *args: checked.append(args))
    with desktop(app, session) as window:
        assert window.model.library is None and window.empty.secondary.isEnabled()
        assert "请手动打开" in window.footer.message.text() and window.footer.detail.isVisible()
        assert not checked and library.root.exists() == replacement
        assert session.last_library() == (library.root, library.id)
        monkeypatch.undo()
        window.open_library(moved)
        wait_for(lambda: window.model.library is not None and window.stack.currentWidget() is window.empty)
        assert session.last_library() == (moved, library.id)


def test_reconnect_retries_last_good_path(app: QApplication, tmp_path: Path) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    library = LibraryService().create(tmp_path / "移动盘")
    assert session.remember(library)
    moved = library.root.rename(tmp_path / "暂时离线")
    with desktop(app, session) as window:
        assert window.model.library is None
    moved.rename(library.root)
    with desktop(app, session) as window:
        assert window.model.library == library


def test_bad_preference_is_discarded(app: QApplication, tmp_path: Path) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    settings = QSettings(str(session.path), QSettings.Format.IniFormat)
    settings.setValue("startup/path", "relative")
    settings.setValue("startup/id", "broken")
    settings.sync()
    with desktop(app, session) as window:
        assert window.model.library is None and "无效" in window._details
        assert session.last_library() is None


def test_settings_failure_does_not_prevent_open(app: QApplication, tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_bytes(b"regular file")
    session = DesktopSession(blocked / "session.ini")
    library = LibraryService().create(tmp_path / "草稿")
    with desktop(app, session) as window:
        window.open_library(library.root)
        wait_for(lambda: window.model.library == library and window.stack.currentWidget() is window.empty)
        assert "未能保存" in window.footer.message.text()
        assert blocked.read_bytes() == b"regular file"


def test_plain_window_is_isolated(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = DesktopSession(tmp_path / "session.ini")
    previous = LibraryService().create(tmp_path / "上次使用")
    assert session.remember(previous)
    monkeypatch.setattr(DesktopSession, "local", lambda: session)
    with desktop(app, None) as window:
        assert window.model.library is None
        window.open_library(tmp_path / "临时", create=True)
        wait_for(lambda: window.model.library is not None)
    assert session.last_library() == (previous.root, previous.id)


def test_application_entrypoint_reads_persisted_session(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "上次使用")
    assert DesktopSession(tmp_path / "Iris" / "session.ini").remember(library)
    script = """
import sys
from PySide6.QtCore import QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication
from iris.main import main
from iris.ui.clip_bridge import ChromeDrop
from iris.ui.main_window import MainWindow

app = QApplication(["Iris", "-platform", "offscreen"])
ChromeDrop.port = 0
QStandardPaths.writableLocation = lambda location: sys.argv[1]
def check():
    window = next(w for w in app.topLevelWidgets() if isinstance(w, MainWindow))
    if window._busy or window.stack.currentWidget() is window.loading:
        QTimer.singleShot(20, check)
    elif window.model.library is None or str(window.model.library.id) != sys.argv[2]:
        app.exit(1)
    else:
        window.close()

QTimer.singleShot(0, check)
QTimer.singleShot(6000, lambda: app.exit(2))
raise SystemExit(main([]))
"""
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script, str(tmp_path), str(library.id)],
        cwd=Path(__file__).resolve().parents[2] / "src", timeout=15, capture_output=True,
    )
    assert result.returncode == 0, result.stderr
