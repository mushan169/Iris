"""Loopback transport for desktop-approved, library-scoped browser imports."""

import json
import os
import re
import secrets
import select
import socket
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingTCPServer
from threading import Event, Lock, Thread
from time import monotonic
from typing import Literal
from uuid import UUID

from iris.domain.folders import folder_name
from iris.domain.library import LibraryError
from iris.services.extension_clip import MAX_CLIP_BYTES

_HOST = "127.0.0.1"
_MAX_CLIENTS = 4
_IO_TIMEOUT = 6.0
_REPLY_TIMEOUT = 18.0
_CONNECT_TIMEOUT = 50.0
_STOPPED = "Iris 已断开连接，请重新连接。"
_DENIED = "请在 Iris 中允许此扩展连接。"
_OCCUPIED = "已连接其他扩展，请先在 Iris 中断开连接。"
_INVALID = "请求格式无效，请重新拖入图片。"
_UNAVAILABLE = "Iris 暂时无法处理请求，请在桌面端检查。"
type Action = Literal["connect", "folders", "import", "create"]
type Reply = tuple[int, dict]


@dataclass(slots=True)
class BridgeRequest:
    """Queue this object onto the UI thread. A stopped or expired request cannot be revived."""

    action: Action
    library_id: UUID | None = None
    folder_id: UUID | None = None
    name: str = ""
    clip: bytes = field(default=b"", repr=False)
    extension_id: str = ""
    client_id: str = field(default="", repr=False)
    interactive: bool = False
    _ready: Event = field(default_factory=Event, init=False, repr=False)
    _lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _deadline: float = field(init=False, repr=False)
    _result: Reply | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self._deadline = monotonic() + (_CONNECT_TIMEOUT if self.action == "connect" else _REPLY_TIMEOUT)

    @property
    def active(self) -> bool:
        return not self._ready.is_set() and monotonic() < self._deadline

    def reply(self, status: int, body: dict) -> bool:
        with self._lock:
            if not self.active:
                return False
            self._result = status, body
            self._ready.set()
            return True

    def _wait(self) -> Reply:
        self._ready.wait(max(0.0, self._deadline - monotonic()))
        with self._lock:
            # An OS wait can round its deadline to a lower timer tick. Mark
            # expiration before responding so a late UI event cannot revive it.
            if self._result is None:
                self._result = 504, {"error": "Iris 响应超时，请先确认桌面端结果再重试。"}
                self._ready.set()
            return self._result


class _Server(ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def __init__(self, dispatch: Callable[[BridgeRequest], None], port: int) -> None:
        self._dispatch = dispatch
        self.token = secrets.token_urlsafe(32)
        self._origin = ""
        self._client_id = ""
        self._connecting_origin = ""
        self._lock = Lock()
        self._stopped = False
        # Each socket holds a read deadline until its request has been handed to the UI.
        self._clients: dict[socket.socket, float | BridgeRequest] = {}
        super().__init__((_HOST, port), _Handler)
        self.authority = f"{_HOST}:{self.server_address[1]}"

    def verify_request(self, request: socket.socket, client_address: tuple[str, int]) -> bool:
        with self._lock:
            if self._stopped or client_address[0] != _HOST or len(self._clients) >= _MAX_CLIENTS:
                return False
            self._clients[request] = monotonic() + _IO_TIMEOUT
            return True

    def service_actions(self) -> None:
        # Bound total time for headers and body, even for a slow trickle of bytes.
        with self._lock:
            for client, entry in self._clients.items():
                if isinstance(entry, float):
                    if monotonic() < entry:
                        continue
                    with suppress(OSError):
                        client.shutdown(socket.SHUT_RDWR)
                elif entry.action == "connect" and entry.active and self._abandoned(client):
                    entry.reply(503, {"error": "扩展已取消连接。"})

    @staticmethod
    def _abandoned(client: socket.socket) -> bool:
        # The empty handshake is complete. A readable socket now means either
        # EOF or extra input on this strictly single-request connection.
        try:
            readable, _, exceptional = select.select([client], [], [client], 0)
            return bool(readable or exceptional)
        except (OSError, ValueError):
            return True

    def shutdown_request(self, request: socket.socket) -> None:
        with self._lock:
            self._clients.pop(request, None)
        super().shutdown_request(request)

    def handle_error(self, request, client_address) -> None:
        # A browser can abandon the request at any point. Do not log private request details.
        pass

    def allow_origin(self, origin: str | None) -> bool:
        if origin is None:
            return True  # Some extension service workers send no Origin.
        if not re.fullmatch(r"chrome-extension://[a-p]{32}", origin):
            return False
        with self._lock:
            if self._connecting_origin and self._connecting_origin != origin:
                return False
            if not self._origin:
                self._origin = origin
            return self._origin == origin

    def submit(self, client: socket.socket, request: BridgeRequest) -> Reply:
        with self._lock:
            if self._stopped:
                return 503, {"error": _STOPPED}
            deadline = self._clients.get(client)
            if not isinstance(deadline, float) or monotonic() >= deadline:
                return 408, {"error": "发送图片超时，请重新拖放。"}
            if request.action == "connect":
                origin = "chrome-extension://" + request.extension_id
                if ((self._origin and self._origin != origin)
                        or (self._client_id and self._client_id != request.client_id)):
                    return 403, {"error": _OCCUPIED}
                if self._connecting_origin:
                    return 409, {"error": "请先处理 Iris 中待确认的连接。"}
                # Reserve the slot only. No permanent binding before the desktop approves.
                self._connecting_origin = origin
            self._clients[client] = request
        try:
            if request.active:
                self._dispatch(request)
        except Exception:
            request.reply(503, {"error": _UNAVAILABLE})
        status, body = request._wait()
        if request.action != "connect":
            return status, body
        with self._lock:
            self._connecting_origin = ""
            if self._stopped or self._abandoned(client):
                return 503, {"error": _STOPPED}
            if status != 200:
                error = body.get("error")
                if not isinstance(error, str) or self.token in error:
                    error = _DENIED
                return status, {"error": error}
            self._origin = origin
            self._client_id = request.client_id
            return 200, {**body, "token": self.token}

    def disconnect(self) -> None:
        with self._lock:
            self._stopped = True
            for client, entry in self._clients.items():
                if isinstance(entry, BridgeRequest):
                    entry.reply(503, {"error": _STOPPED})
                else:
                    with suppress(OSError):
                        client.shutdown(socket.SHUT_RDWR)
        self.shutdown()
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    """One non-cacheable response per connection. No browser-page CORS access."""

    server: _Server
    timeout = _IO_TIMEOUT

    def log_message(self, format, *args) -> None:
        pass

    def _respond(self, status: int, body: dict) -> None:
        try:
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        except (ValueError, TypeError, RecursionError):
            status, data = 500, json.dumps({"error": _UNAVAILABLE}).encode()
        self.close_connection = True
        self.send_response_only(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_error(self, code: int, message=None, explain=None) -> None:
        # Never echo a request line (including any accidental pairing code).
        self._respond(405 if code == 501 else code, {"error": _INVALID})

    def _one(self, key: str) -> str | None:
        values = self.headers.get_all(key, [])
        if len(values) > 1:
            raise ValueError
        return values[0] if values else None

    def _uuid(self, key: str) -> UUID | None:
        value = self._one(key)
        if value is None:
            return None
        result = UUID(value)
        if str(result) != value.lower():
            raise ValueError
        return result

    def _connect(self) -> BridgeRequest | Reply:
        extension = self._one("X-Iris-Extension") or ""
        client = self._one("X-Iris-Client") or ""
        interactive = self._one("X-Iris-Interactive")
        origin = self._one("Origin")
        if (not re.fullmatch(r"[a-p]{32}", extension) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", client)
                or origin not in (None, "chrome-extension://" + extension)):
            return 403, {"error": _DENIED}
        if interactive not in (None, "0", "1"):
            raise ValueError
        return BridgeRequest("connect", extension_id=extension, client_id=client, interactive=interactive == "1")

    def _receive(self) -> BridgeRequest | Reply:
        if self._one("Host") != self.server.authority:
            return 403, {"error": "仅支持 Iris 本机连接。"}
        if self.path != "/v1/connect":
            auth = self._one("Authorization") or ""
            if not auth.isascii() or not secrets.compare_digest(auth, "Bearer " + self.server.token):
                return 401, {"error": "连接已失效，请重新连接 Iris。"}
            if not self.server.allow_origin(self._one("Origin")):
                return 403, {"error": "请使用已授权的 Iris 扩展。"}
        if (self.path not in ("/v1/connect", "/v1/folders", "/v1/create", "/v1/import")
                or self.requestline.split()[1] != self.path):
            return 404, {"error": "未知的 Iris 请求。"}
        if any(key in self.headers for key in ("Transfer-Encoding", "Content-Encoding", "Expect")):
            raise ValueError
        length = self._one("Content-Length")
        if length is not None and not re.fullmatch(r"[0-9]{1,10}", length):
            raise ValueError
        size = int(length or 0)
        content_type = self._one("Content-Type")
        empty = self.path in ("/v1/folders", "/v1/connect")
        if (content_type is not None or not empty) and not re.fullmatch(
            r'text/plain(?:\s*;\s*charset=(?:utf-8|"utf-8"))?', content_type or "", re.IGNORECASE,
        ):
            return 415, {"error": "请使用 UTF-8 纯文本发送。"}
        library, folder = self._uuid("X-Iris-Library"), self._uuid("X-Iris-Folder")
        if empty:
            if size or library or folder:
                raise ValueError
            return self._connect() if self.path == "/v1/connect" else BridgeRequest("folders")
        if library is None or not size:
            raise ValueError
        if size > (512 if self.path == "/v1/create" else MAX_CLIP_BYTES):
            return 413, {"error": "文件夹名称过长或图片超过大小限制。"}
        payload = self.rfile.read(size)
        if len(payload) != size:
            raise ValueError
        if self.path == "/v1/create":
            return BridgeRequest("create", library, folder, name=folder_name(payload.decode("utf-8")))
        if not payload.startswith((b"IRISCLIP/1\n", b"IRISCLIP/1\r\n")):
            raise ValueError
        return BridgeRequest("import", library, folder, clip=payload)

    def do_POST(self) -> None:
        try:
            item = self._receive()
        except (ValueError, LibraryError):
            self.send_error(400)
            return
        if isinstance(item, BridgeRequest):
            item = self.server.submit(self.connection, item)
        self._respond(*item)


class ClipBridge:
    """Use a known loopback port for the extension, or an ephemeral port for tests."""

    def __init__(self, dispatch: Callable[[BridgeRequest], None], port: int = 0) -> None:
        self._dispatch = dispatch
        self._port = port
        self._lifecycle = Lock()
        self._server: _Server | None = None
        self._thread: Thread | None = None

    def start(self) -> str:
        with self._lifecycle:
            return self._start()

    def _start(self) -> str:
        if self._server is None:
            if type(self._port) is not int or (self._port and not 1024 <= self._port <= 65535):
                raise LibraryError("Iris 浏览器连接端口无效。")
            try:
                server = _Server(self._dispatch, self._port)
                thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True, name="iris-clip")
                try:
                    thread.start()
                except RuntimeError:
                    server.server_close()
                    raise
            except (OSError, RuntimeError) as exc:
                raise LibraryError("无法启动 Iris 浏览器连接，请检查端口占用或本机网络权限。") from exc
            self._server, self._thread = server, thread
        return f"{self._server.server_address[1]}.{self._server.token}"

    def stop(self) -> None:
        with self._lifecycle:
            if self._server is not None:
                self._server.disconnect()
                self._server = None
            if self._thread is not None:
                self._thread.join()
                self._thread = None
