"""Exercise real, ephemeral loopback sockets without a browser, network or personal data."""

import json
import re
import shutil
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from queue import Queue
from uuid import uuid4

import pytest

from iris.domain.library import LibraryError
from iris.services import clip_bridge
from iris.services.clip_bridge import BridgeRequest, ClipBridge
from iris.services.extension_clip import MAX_CLIP_BYTES

_ORIGIN = "chrome-extension://" + "a" * 32
_CONNECT = {"Origin": _ORIGIN, "X-Iris-Extension": "a" * 32, "X-Iris-Client": "x" * 43}
_LIBRARY = uuid4()
_FOLDER = uuid4()
_CLIP = b'IRISCLIP/1\n{"data":"test"}'  # Full validation is owned by extension_clip.


def request(
    code: str, action: str = "folders", body: bytes = b"", *,
    method: str = "POST", headers: dict | None = None, duplicate: tuple[str, str] | None = None,
) -> tuple[int, dict]:
    port, token = code.split(".")
    conn = HTTPConnection("127.0.0.1", int(port), timeout=4)
    values = {
        "Host": f"127.0.0.1:{port}", "Authorization": f"Bearer {token}",
        "Content-Length": str(len(body)),
    }
    if action in {"import", "create"}:
        values.update({"X-Iris-Library": str(_LIBRARY), "Content-Type": "text/plain;charset=UTF-8"})
    elif action == "connect":
        values.pop("Authorization")
        values.update(_CONNECT)
    if headers:
        values.update(headers)
    try:
        conn.putrequest(method, "/v1/" + action, skip_host=True)
        for k, v in values.items():
            if v is not None:
                conn.putheader(k, v)
        if duplicate:
            conn.putheader(*duplicate)
        conn.endheaders(body)
        response = conn.getresponse()
        assert response.getheader("Access-Control-Allow-Origin") is None
        assert response.getheader("Cache-Control") == "no-store"
        assert response.getheader("Content-Type") == "application/json; charset=utf-8"
        assert response.getheader("Connection") == "close"
        result = json.loads(response.read())
        if response.status >= 400:
            assert result.keys() == {"error"} and result["error"]
        return response.status, result
    finally:
        conn.close()


@pytest.fixture
def session():
    calls = []

    def dispatch(item: BridgeRequest) -> None:
        calls.append(item)
        item.reply(200, {"action": item.action, "name": item.name})

    bridge = ClipBridge(dispatch)
    try:
        yield bridge.start(), calls
    finally:
        bridge.stop()


def test_browser_handoff_preserves_ids_content_and_utf8(session) -> None:
    code, calls = session
    assert re.fullmatch(r"\d+\.[A-Za-z0-9_-]{43}", code)
    assert request(code, headers={"Origin": _ORIGIN})[0] == 200
    assert request(code, "create", " 水彩 🌕 ".encode(), headers={
        "Origin": _ORIGIN, "X-Iris-Folder": str(_FOLDER),
    }) == (200, {"action": "create", "name": "水彩 🌕"})
    assert request(code, "import", _CLIP, headers={"Content-Type": "text/plain"})[0] == 200
    assert request(code, "import", _CLIP, headers={"X-Iris-Folder": str(_FOLDER)})[0] == 200
    folders, create, all_images, to_folder = calls
    assert folders.library_id is None and folders.folder_id is None
    assert create.library_id == _LIBRARY and create.folder_id == _FOLDER and not create.clip
    assert all_images.library_id == _LIBRARY and all_images.folder_id is None
    assert to_folder.folder_id == _FOLDER and to_folder.clip == _CLIP
    assert not to_folder.active and not to_folder.reply(200, {})


def test_bad_auth_cannot_pin_origin_or_expose_secrets(session, capsys) -> None:
    code, calls = session
    other = "chrome-extension://" + "b" * 32
    assert request(code, headers={"Authorization": None, "Origin": other})[0] == 401
    assert request(code, headers={"Authorization": "Bearer wrong"})[0] == 401
    for origin in ("null", "https://example.org", "chrome-extension://fake", _ORIGIN + "/"):
        assert request(code, headers={"Origin": origin})[0] == 403
    assert request(code, headers={"Host": "example.org"})[0] == 403
    assert not calls
    assert request(code, headers={"Origin": _ORIGIN})[0] == 200
    assert request(code, headers={"Origin": other})[0] == 403
    assert request(code)[0] == 200
    assert len(calls) == 2
    for method in ("GET", "OPTIONS", "DELETE"):
        status, result = request(code, "folders?" + code, method=method)
        assert status == 405 and code not in result["error"]
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(("action", "body", "headers", "status"), [
    ("unknown", b"", {}, 404),
    ("folders?path=foo", b"", {}, 404),
    ("folders", b"1", {}, 400),
    ("folders", b"", {"X-Iris-Folder": str(_FOLDER)}, 400),
    ("folders", b"", {"Content-Length": "1.0"}, 400),
    ("folders", b"", {"Transfer-Encoding": "chunked"}, 400),
    ("folders", b"", {"Content-Encoding": "gzip"}, 400),
    ("create", b"   ", {}, 400),
    ("create", b"\xff", {}, 400),
    ("create", b"name\nbad", {}, 400),
    ("create", b"x" * 513, {}, 413),
    ("create", b"x", {"Content-Type": "application/json"}, 415),
    ("import", b"not a clip", {}, 400),
    ("import", b"", {"Content-Length": str(MAX_CLIP_BYTES + 1)}, 413),
    ("import", _CLIP, {"X-Iris-Library": None}, 400),
    ("import", _CLIP, {"X-Iris-Folder": "library/file"}, 400),
    ("import", _CLIP, {"Content-Type": None}, 415),
])
def test_invalid_requests_rejected_before_dispatch(session, action, body, headers, status) -> None:
    code, calls = session
    assert request(code, action, body, headers=headers)[0] == status
    assert calls == []


@pytest.mark.parametrize("header", ["Host", "Origin", "Authorization", "Content-Length", "X-Iris-Library"])
def test_duplicate_headers_are_not_accepted(session, header: str) -> None:
    code, calls = session
    status, _ = request(code, "create", b"x", headers={"Origin": _ORIGIN}, duplicate=(header, "other"))
    assert status == 400 and not calls


def test_stop_cancels_queued_requests_and_rotates_code() -> None:
    submitted = Queue()
    bridge = ClipBridge(submitted.put)
    bridge.stop()
    first = bridge.start()
    try:
        assert first == bridge.start()
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(request, first) for _ in range(2)]
            calls = [submitted.get(timeout=2) for _ in futures]
            assert all(r.active for r in calls)
            bridge.stop()
            assert all(not r.active and not r.reply(200, {}) for r in calls)
            assert all(future.result(timeout=2)[0] == 503 for future in futures)
        second = bridge.start()
        assert second.split(".")[1] != first.split(".")[1]
        assert request(second, headers={"Authorization": "Bearer " + first.split(".")[1]})[0] == 401
    finally:
        bridge.stop()
        bridge.stop()


def test_timeout_invalidates_late_ui_event(monkeypatch) -> None:
    monkeypatch.setattr(clip_bridge, "_REPLY_TIMEOUT", 0.12)
    calls = []
    bridge = ClipBridge(calls.append)
    try:
        status, _ = request(bridge.start())
        item, = calls
        assert status == 504 and not item.active
        assert not item.reply(200, {})
    finally:
        bridge.stop()


def test_dispatch_failure_keeps_details_private() -> None:
    def fail(_: BridgeRequest) -> None:
        raise RuntimeError("private detail")

    bridge = ClipBridge(fail)
    try:
        status, body = request(bridge.start())
        assert status == 503 and "private detail" not in body["error"]
    finally:
        bridge.stop()


def test_bind_failure_is_recoverable(monkeypatch) -> None:
    def fail(self) -> None:
        raise OSError("unavailable")

    bridge = ClipBridge(lambda _: None)
    with monkeypatch.context() as patch:
        patch.setattr(clip_bridge._Server, "server_bind", fail)
        with pytest.raises(LibraryError, match="本机网络权限"):
            bridge.start()
    try:
        assert bridge.start()
    finally:
        bridge.stop()


def test_busy_connection_limit_does_not_dispatch_excess_requests(monkeypatch) -> None:
    monkeypatch.setattr(clip_bridge, "_MAX_CLIENTS", 1)
    submitted = Queue()
    bridge = ClipBridge(submitted.put)
    code = bridge.start()
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            pending = executor.submit(request, code)
            item = submitted.get(timeout=2)
            try:
                with pytest.raises(ConnectionError):
                    request(code)
                assert submitted.empty()
            finally:
                item.reply(200, {"folders": []})
            assert pending.result(timeout=2) == (200, {"folders": []})
    finally:
        bridge.stop()


def test_stop_interrupts_incomplete_client_without_dispatch() -> None:
    calls = []
    bridge = ClipBridge(lambda item: (calls.append(item), item.reply(200, {})))
    code = bridge.start()
    try:
        with socket.create_connection(("127.0.0.1", int(code.split(".")[0])), timeout=2) as client:
            client.sendall(b"POST /v1/folders HTTP/1.1\r\n")
            assert request(code) == (200, {})
            bridge.stop()
            try:
                assert client.recv(1) == b""
            except ConnectionResetError:
                pass
        assert len(calls) == 1
    finally:
        bridge.stop()


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is optional for desktop development")
def test_extension_client_can_connect_create_and_send_over_loopback() -> None:
    root = Path(__file__).resolve().parents[2]
    folders = []
    received = []
    attempts = []

    def dispatch(item: BridgeRequest) -> None:
        if item.action == "connect":
            attempts.append(item)
        if item.action in ("connect", "folders"):
            item.reply(200, {"libraryId": str(_LIBRARY), "libraryName": "测试", "busy": False, "folders": folders})
        elif item.library_id != _LIBRARY:
            item.reply(409, {"error": "库不符"})
        elif item.action == "create":
            folders.append({"id": str(_FOLDER), "parentId": None, "name": item.name})
            item.reply(200, folders[0])
        else:
            received.append(item)
            item.reply(200, {"status": "imported", "message": "已导入"})

    script = """
    import { connect, folders, createFolder, sendClip, disconnect } from './extensions/iris-chrome/bridge.mjs';
    import { readFileSync } from 'node:fs';
    import assert from 'node:assert/strict';
    const stored = {}, local = {};
    const storage = data => ({
       get: async () => data, set: async value => Object.assign(data, value),
       remove: async key => { delete data[key]; },
       setAccessLevel: async spec => assert.equal(spec.accessLevel, 'TRUSTED_CONTEXTS'),
    });
    globalThis.chrome = {runtime: { id: 'a'.repeat(32) }, storage: {
       session: storage(stored), local: storage(local),
    }};
    const port = Number(readFileSync(0, 'utf8'));
    const lib = await connect(true, port);
    assert.equal(lib.token, undefined);
    assert.ok(!JSON.stringify(local).includes(stored.irisBridge.token));
    delete stored.irisBridge;
    await connect(false, port);
    assert.equal(lib.libraryName, '测试');
    assert.equal(lib.folders.length, 0);
    const created = await createFolder(lib.libraryId, null, ' 星夜 ');
    assert.equal((await folders()).folders[0].name, '星夜');
    const packet = readFileSync('docs/benchmarks/iris-demo.irisclip', 'utf8').replace('\\r\\n', '\\n');
    const result = await sendClip(lib.libraryId, created.id, packet);
    assert.equal(result.status, 'imported');
    await disconnect();
    await assert.rejects(folders());
    """
    bridge = ClipBridge(dispatch)
    try:
        subprocess.run(
            [shutil.which("node"), "--input-type=module", "-e", script],
            input=bridge.start().split(".")[0].encode("ascii"), cwd=root, capture_output=True, check=True, timeout=15,
        )
        assert [item.interactive for item in attempts] == [True, False]
        assert attempts[0].client_id == attempts[1].client_id
        item, = received
        assert item.folder_id == _FOLDER and item.library_id == _LIBRARY
        assert item.clip == (root / "docs/benchmarks/iris-demo.irisclip").read_bytes().replace(b"\r\n", b"\n", 1)
    finally:
        bridge.stop()


@pytest.mark.parametrize("headers", [
    {"Origin": "null"},
    {"Origin": "https://www.pixiv.net"},
    {"Origin": "chrome-extension://" + "b" * 32},
    {"X-Iris-Extension": None},
    {"X-Iris-Extension": "q" * 32, "Origin": None},
    {"X-Iris-Client": None},
    {"X-Iris-Client": "z" * 42},
    {"X-Iris-Client": "=" * 43},
    {"Host": "localhost:41583"},
])
def test_connect_rejects_invalid_identity_before_desktop_dispatch(session, headers) -> None:
    code, calls = session
    assert request(code, "connect", headers=headers)[0] == 403
    assert not calls


def test_connect_disallows_web_preflight_duplicates_and_nonempty_bodies(session) -> None:
    code, calls = session
    assert request(code, "connect", method="OPTIONS")[0] == 405
    assert request(code, "connect", b"unexpected")[0] == 400
    assert request(code, "connect", headers={"X-Iris-Interactive": "true"})[0] == 400
    assert request(code, "connect", headers={"X-Iris-Library": str(_LIBRARY)})[0] == 400
    for name in ("X-Iris-Extension", "X-Iris-Client", "Origin"):
        assert request(code, "connect", duplicate=(name, _CONNECT[name]))[0] == 400
    assert not calls


def test_connect_requires_approval_then_binds_both_extension_and_installation() -> None:
    catalog = {"libraryId": str(_LIBRARY), "libraryName": "测试", "busy": False, "folders": []}
    calls = []

    def dispatch(item: BridgeRequest) -> None:
        calls.append(item)
        if item.action == "connect" and not item.interactive:
            item.reply(403, {"error": "尚未授权", "token": "do not leak", **catalog})
        else:
            item.reply(200, catalog)

    bridge = ClipBridge(dispatch)
    code = bridge.start()
    try:
        assert request(code, "connect") == (403, {"error": "尚未授权"})
        assert not calls[0].interactive
        actor = {"X-Iris-Extension": "b" * 32, "Origin": None, "X-Iris-Interactive": "1"}
        status, data = request(code, "connect", headers=actor)
        assert status == 200 and data == {**catalog, "token": code.split(".")[1]}
        assert "token" not in catalog
        assert calls[1].interactive and calls[1].extension_id == "b" * 32
        assert calls[1].client_id == _CONNECT["X-Iris-Client"]
        assert request(code, "connect", headers={**actor, "X-Iris-Client": "y" * 43})[0] == 403
        assert request(code, "connect")[0] == 403
        assert request(code, headers={"Origin": _ORIGIN})[0] == 403
        assert len(calls) == 2
        assert request(code, headers={"Origin": "chrome-extension://" + "b" * 32}) == (200, catalog)
    finally:
        bridge.stop()


def test_existing_bearer_origin_cannot_be_replaced_by_connect(session) -> None:
    code, calls = session
    assert request(code, headers={"Origin": "chrome-extension://" + "b" * 32})[0] == 200
    assert request(code, "connect", headers={"X-Iris-Interactive": "1"})[0] == 403
    assert len(calls) == 1


def test_one_approval_at_a_time_and_stop_revokes_waiting_handshake() -> None:
    submitted = Queue()
    bridge = ClipBridge(submitted.put)
    code = bridge.start()
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            pending = executor.submit(request, code, "connect", headers={"X-Iris-Interactive": "1"})
            item = submitted.get(timeout=2)
            try:
                assert item.active and item.interactive
                assert request(code, "connect", headers={"X-Iris-Client": "y" * 43})[0] == 409
                assert request(code, headers={"Origin": "chrome-extension://" + "b" * 32})[0] == 403
                assert submitted.empty()
            finally:
                bridge.stop()
            assert pending.result(timeout=2)[0] == 503
            assert not item.reply(200, {})
    finally:
        bridge.stop()


def test_connect_timeout_does_not_issue_a_token_or_bind_an_origin(monkeypatch) -> None:
    monkeypatch.setattr(clip_bridge, "_CONNECT_TIMEOUT", 0.12)
    calls = []
    bridge = ClipBridge(calls.append)
    code = bridge.start()
    try:
        status, data = request(code, "connect", headers={"X-Iris-Interactive": "1"})
        assert status == 504 and "token" not in data and not calls[0].reply(200, {})
        status, data = request(code, "connect", headers={"Origin": None, "X-Iris-Extension": "b" * 32})
        assert status == 504 and "token" not in data and len(calls) == 2
    finally:
        bridge.stop()


def test_browser_abandoning_handshake_invalidates_the_desktop_prompt() -> None:
    submitted = Queue()
    bridge = ClipBridge(submitted.put)
    port = int(bridge.start().split(".")[0])
    try:
        client = HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            client.request("POST", "/v1/connect", headers={**_CONNECT, "X-Iris-Interactive": "1"})
            item = submitted.get(timeout=2)
            assert item.active and item.interactive
        finally:
            client.close()
        assert item._ready.wait(timeout=2)
        assert not item.active and not item.reply(200, {})
    finally:
        bridge.stop()


def test_explicit_loopback_port_can_be_reused_after_stop() -> None:
    # Use a free test port, never touch the port reserved for the actual desktop.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    bridge = ClipBridge(lambda item: item.reply(200, {}), port=port)
    try:
        first = bridge.start()
        assert first.startswith(str(port) + ".")
        assert request(first, "connect")[0] == 200
        bridge.stop()
        second = bridge.start()
        assert second.startswith(str(port) + ".") and second != first
        assert request(first)[0] == 401
        assert request(second, "connect")[0] == 200
    finally:
        bridge.stop()
