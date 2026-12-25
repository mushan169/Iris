"""User-approved Chrome handoff with a real loopback request and the actual Qt import queue."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import socket
from pathlib import Path
from uuid import UUID, uuid4

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QLineEdit

from iris.domain.library import Library
from iris.services import AssetService, FolderService, LibraryService, MetadataService
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow
from test_folder_drop_desktop import library, open_library, wait_for, window
from test_startup_desktop import app, desktop


_DEMO = Path(__file__).resolve().parents[2] / "docs" / "benchmarks" / "iris-demo.irisclip"


def _post(code: str, action: str, library_id: UUID | None = None, folder: str = "",
          body: bytes = b"", *, client: str = "x" * 43, interactive: bool = False,
          prompted: Callable[[], None] | None = None, ui: MainWindow | None = None) -> tuple[int, dict]:
    port, token = code.split(".")
    headers = {
        "Authorization": "Bearer " + token,
        "Origin": "chrome-extension://" + "a" * 32,
        "Content-Type": "text/plain;charset=UTF-8",
    }
    if action == "connect":
        del headers["Authorization"]
        headers["X-Iris-Extension"] = "a" * 32
        headers["X-Iris-Client"] = client
        headers["X-Iris-Interactive"] = "1" if interactive else "0"
    if library_id:
        headers["X-Iris-Library"] = str(library_id)
    if folder:
        headers["X-Iris-Folder"] = folder

    def send() -> tuple[int, dict]:
        connection = HTTPConnection("127.0.0.1", int(port), timeout=8)
        try:
            connection.request("POST", "/v1/" + action, body, headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(send)
        if prompted:
            wait_for(lambda: task.done() or ui.chrome_drop.prompt is not None)
            assert ui.chrome_drop.prompt
            prompted()
        wait_for(task.done)
        return task.result()


def _pair(window: MainWindow) -> str:
    drop = window.chrome_drop
    wait_for(lambda: bool(drop.code))
    window.app_menu.sync()
    window.app_menu.chrome_drop.trigger()
    panel = drop.dialog
    assert panel and panel.isVisible() and not panel.findChildren(QLineEdit)
    panel.accept()
    status, result = _post(drop.code, "connect", interactive=True,
                           prompted=lambda: drop.prompt.allow.click(), ui=window)
    assert status == 200 and result["libraryId"] == str(window.model.library.id)
    assert drop.code.endswith("." + result["token"]) and drop.prompt is None
    return drop.code


def test_pair_choose_new_nested_folder_and_receive_image(window: MainWindow, library: Library) -> None:
    parent = FolderService(library).create("画师")
    open_library(window, library)
    code = _pair(window)
    status, result = _post(code, "folders")
    assert status == 200
    assert result == {
        "libraryName": library.name, "libraryId": str(library.id), "busy": False,
        "folders": [{"id": str(parent.id), "name": parent.name, "parentId": None}],
    }
    status, created = _post(code, "create", library.id, str(parent.id), "山与湖".encode())
    assert status == 200 and created["parentId"] == str(parent.id) and created["name"] == "山与湖"
    assert _post(code, "folders")[1]["folders"][-1] == created
    assert UUID(created["id"]) in window.folders.tree.items
    status, report = _post(code, "import", library.id, created["id"], _DEMO.read_bytes())
    assert status == 200 and report["status"] == "imported"
    wait_for(lambda: not window._busy and window.model.rowCount() == 1)
    uid = window.model.asset(0).id
    assert FolderService(library).memberships(uid) == (UUID(created["id"]),)
    assert MetadataService(library).summary(uid).source_url == "https://example.org/iris/demo"
    status, report = _post(code, "import", library.id, str(parent.id), _DEMO.read_bytes())
    assert status == 200 and report["status"] == "pending"
    wait_for(lambda: window.import_dialog is not None)
    window.import_dialog.reject()
    wait_for(lambda: not window._busy)
    assert AssetService(library).list_assets().total == 1
    assert FolderService(library).memberships(uid) == (UUID(created["id"]),)


def test_bridge_rejects_busy_stale_and_invalid_inputs(window: MainWindow, library: Library) -> None:
    open_library(window, library)
    code = _pair(window)
    packet = _DEMO.read_bytes()
    window._set_busy(True)
    try:
        assert _post(code, "folders")[1]["busy"]
        assert _post(code, "create", library.id, body=b"name")[0] == 409
        assert _post(code, "import", library.id, body=packet)[0] == 409
    finally:
        window._set_busy(False)
    assert _post(code, "import", uuid4(), body=packet)[0] == 409
    assert _post(code, "import", library.id, str(uuid4()), packet)[0] == 409
    assert _post(code, "create", uuid4(), body=b"name")[0] == 409
    assert _post(code, "create", library.id, str(uuid4()), b"name")[0] == 409
    assert _post(code, "import", library.id, body=b"IRISCLIP/1\n{}")[0] == 422
    assert not window._busy
    assert not FolderService(library).list_folders()
    assert not AssetService(library).list_assets().total
    status, result = _post(code, "import", library.id, body=packet)
    assert status == 200 and result["status"] == "imported"
    wait_for(lambda: window.model.rowCount() == 1 and not window._busy)
    assert not FolderService(library).memberships(window.model.asset(0).id)


def test_automatic_connections_never_prompt_or_reveal_library_before_consent(
    window: MainWindow, library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    drop = window.chrome_drop
    open_library(window, library)
    wait_for(lambda: bool(drop.code))
    status, response = _post(drop.code, "connect")
    assert status == 403 and set(response) == {"error"} and drop.prompt is None
    assert _post(drop.code, "folders")[0] == 403
    status, response = _post(drop.code, "connect", interactive=True,
                             prompted=lambda: drop.prompt.deny.click(), ui=window)
    assert status == 403 and set(response) == {"error"} and not drop.grant
    monkeypatch.setattr("iris.services.clip_bridge._CONNECT_TIMEOUT", 0.15)
    assert _post(drop.code, "connect", interactive=True)[0] == 504
    if drop.prompt:
        drop.prompt.allow.click()
    assert not drop.grant and _post(drop.code, "folders")[0] == 403
    monkeypatch.setattr("iris.services.clip_bridge._CONNECT_TIMEOUT", 50.0)
    code = _pair(window)
    assert _post(code, "folders")[0] == 200
    assert _post(code, "connect", client="y" * 43)[0] == 403


def test_stop_switch_and_close_revoke_access(window: MainWindow, library: Library, tmp_path: Path) -> None:
    drop = window.chrome_drop
    drop.start()
    assert drop.library is None
    open_library(window, library)
    code = _pair(window)
    drop.show()
    drop.dialog.toggle.click()
    assert not drop.code
    wait_for(lambda: not drop.tasks.pool.activeThreadCount())
    with pytest.raises(OSError):
        _post(code, "folders")
    # Reuse the same port to exercise the ordering of listener shutdown and restart.
    drop.port = int(code.split(".")[0])
    drop.dialog.toggle.click()
    wait_for(lambda: bool(drop.code))
    assert _post(code, "folders")[0] == 401
    assert _post(drop.code, "connect")[0] == 200
    code = drop.code
    other = LibraryService().create(tmp_path / "second.irislib")
    open_library(window, other)
    wait_for(lambda: bool(drop.code))
    assert drop.dialog is None and _post(code, "folders")[0] == 401
    assert _post(drop.code, "connect")[0] == 403
    status, _ = _post(drop.code, "connect", interactive=True, prompted=drop.stop, ui=window)
    assert status in (403, 503) and drop.prompt is None and not drop.grant
    drop.start()
    code = _pair(window)
    assert _post(code, "folders")[1]["libraryId"] == str(other.id)
    window.close()
    wait_for(lambda: not window.isVisible())
    with pytest.raises(OSError):
        _post(code, "folders")


def test_one_grant_per_library_persists_without_secrets_and_can_be_revoked(
    app: QApplication, tmp_path: Path, library: Library,
) -> None:
    settings = DesktopSession(tmp_path / "session.ini")
    assert settings.remember(library)
    with desktop(app, settings) as browser:
        code = _pair(browser)
    grant = settings.chrome_grant(library.id)
    assert grant.startswith("a" * 32 + ".")
    data = settings.path.read_bytes()
    assert b"x" * 43 not in data and code.split(".")[1].encode() not in data
    with desktop(app, settings) as browser:
        drop = browser.chrome_drop
        wait_for(lambda: bool(drop.code))
        assert _post(drop.code, "connect", client="y" * 43, interactive=True)[0] == 403
        assert _post(drop.code, "connect")[0] == 200 and drop.prompt is None
        other = LibraryService().create(tmp_path / "other.irislib")
        open_library(browser, other)
        wait_for(lambda: bool(drop.code))
        assert _post(drop.code, "connect")[0] == 403
        open_library(browser, library)
        wait_for(lambda: bool(drop.code))
        assert _post(drop.code, "connect")[0] == 200 and drop.grant == grant
        drop.show()
        drop.dialog.forget.click()
        assert not drop.code and not drop.grant
    assert not settings.chrome_grant(library.id)
    with desktop(app, settings) as browser:
        wait_for(lambda: bool(browser.chrome_drop.code))
        assert _post(browser.chrome_drop.code, "connect")[0] == 403


def test_listener_failure_can_be_retried_without_reopening(window: MainWindow, library: Library) -> None:
    drop = window.chrome_drop
    open_library(window, library)
    wait_for(lambda: bool(drop.code))
    drop.stop()
    window._notice("有图片需要归类", "上次任务的详情")
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen()
        drop.port = blocker.getsockname()[1]
        drop.start()
        wait_for(lambda: bool(drop.error))
        assert window._details == "上次任务的详情" and window.footer.detail.isVisible()
        assert window.footer.message.text() == "有图片需要归类"
        window.app_menu.sync()
        assert "无法连接" in window.app_menu.chrome_drop.text()
        drop.show()
        assert "端口" in drop.dialog.status.text() and not drop.code
    drop.dialog.toggle.click()
    wait_for(lambda: bool(drop.code))
    assert not drop.error and _post(drop.code, "connect")[0] == 403


def test_revocation_settings_error_stops_listener_and_offers_retry(
    app: QApplication, tmp_path: Path, library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = DesktopSession(tmp_path / "session.ini")
    assert settings.remember(library)
    with desktop(app, settings) as browser:
        code = _pair(browser)
        drop = browser.chrome_drop
        wait_for(lambda: not drop.tasks.pool.activeThreadCount())
        assert settings.chrome_grant(library.id)
        with monkeypatch.context() as patch:
            patch.setattr(DesktopSession, "remember_chrome_grant", lambda *args: False)
            drop.show()
            drop.dialog.forget.click()
            wait_for(lambda: drop.forget_failed)
        with pytest.raises(OSError):
            _post(code, "folders")
        assert drop.dialog.forget.isVisible() and "未能清除" in drop.dialog.status.text()
        drop.dialog.forget.click()
    assert not settings.chrome_grant(library.id)
