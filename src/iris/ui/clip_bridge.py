"""Approve local Chrome imports once per library and extension installation."""

from functools import partial
from hashlib import sha256
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from iris.domain.folders import Folder
from iris.domain.library import Library, LibraryError
from iris.services import FolderService, ImportReport
from iris.services.clip_bridge import BridgeRequest, ClipBridge
from iris.services.extension_clip import ExtensionClip
from iris.ui.tasks import Tasks
from iris.ui.theme import themed_style

if TYPE_CHECKING:
    from iris.ui.main_window import MainWindow


def _folder(folder: Folder) -> dict:
    return {"id": str(folder.id), "name": folder.name,
            "parentId": str(folder.parent_id) if folder.parent_id else None}


def _create(library: Library, request: BridgeRequest) -> tuple[Folder, tuple[Folder, ...]]:
    if not request.active:
        raise LibraryError("连接请求已过期。")
    service = FolderService(library)
    created = service.create(request.name, request.folder_id)
    return created, service.list_folders()


def _import_result(report: object, error: str) -> tuple[int, dict]:
    # Keep local paths, temporary file names and diagnostics inside the desktop application.
    if error or not isinstance(report, ImportReport):
        return 422, {"error": "图片导入失败，请在 Iris 查看提示。"}
    if not report.results and report.cancelled:
        return 200, {"status": "cancelled", "message": "已取消导入。"}
    if len(report.results) != 1:
        return 422, {"error": "未能导入图片，请检查 Iris 任务详情。"}
    item = report.results[0]
    if item.assignment == "unassigned" or item.status == "unassigned":
        return 409, {"error": "图片已在库中，但未能归类，请在 Iris 中重试归类。"}
    outcomes = {
        "imported": ("imported", "图片已导入 Iris。"),
        "restored": ("reused", "已从回收站恢复图片。"),
        "duplicate": ("reused", "已复用库内的图片。"),
        "cancelled": ("cancelled", "已取消导入。"),
        "skipped": ("skipped", "已跳过重复图片。"),
    }
    if item.status not in outcomes:
        return 422, {"error": "未完成导入，请在 Iris 查看任务详情。"}
    status, message = outcomes[item.status]
    if item.credit == "failed":
        message += "来源未保存，请在素材详情中补充。"
    return 200, {"status": status, "message": message}


class ChromeDrop(QObject):
    """Serialize listener and grant I/O. Reject stale requests before touching the library."""

    port = 41583
    requested = Signal(object, object)

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window
        self.dialog: _ConnectionDialog | None = None
        self.prompt: _AllowDialog | None = None
        self.library: Library | None = None
        self.code = ""
        self.error = ""
        self.grant = ""
        self.forget_failed = False
        self._authorized = False
        self._bridge: ClipBridge | None = None
        self._session: object | None = None
        self._pending: BridgeRequest | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.pending_import)
        self.tasks = Tasks(self)
        self.tasks.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.requested.connect(self._dispatch, Qt.ConnectionType.QueuedConnection)

    @property
    def status(self) -> str:
        if self.forget_failed:
            return "撤销失败"
        if self.error and self._authorized:
            return "未能保存授权"
        if self._authorized:
            return "已连接"
        if self.code:
            return "等待连接"
        if self._bridge:
            return "正在开启"
        return "无法连接" if self.error else "已停止"

    def _sync(self) -> None:
        if self.dialog:
            self.dialog.sync()

    @Slot()
    def show(self) -> None:
        window = self.window
        if not window.model.library or window._closing or window._busy:
            return
        if self.dialog is None:
            self.dialog = _ConnectionDialog(self)
        self.dialog.sync()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def start(self) -> None:
        window = self.window
        if self._bridge or window._closing or window._busy or not window.model.library:
            return
        if self.library is not window.model.library:
            self.library = window.model.library
            self.grant = ""
            if window._session:
                self.tasks.start(("load", self.library), partial(window._session.chrome_grant, self.library.id))
        self.error = ""
        self._session = object()
        self._bridge = ClipBridge(partial(self.requested.emit, self._session), port=self.port)
        self.tasks.start(("start", self._session), self._bridge.start)
        self._sync()

    @Slot(object, object, str)
    def _finished(self, key: object, result: object, error: str) -> None:
        if not isinstance(key, tuple):
            return
        # Background connection errors belong to the Chrome menu and dialog.
        # The main task report may still contain assets the user needs to reassign.
        action, owner = key
        if action == "start" and owner is self._session:
            if error or not isinstance(result, str):
                self.stop()
                self.error = error or "无法开启 Chrome 拖放，请检查本机端口是否被占用。"
            else:
                self.code = result
        elif owner is self.library:
            if action == "load" and isinstance(result, str):
                self.grant = result
            elif action in ("save", "forget") and result is not True:
                self.forget_failed = action == "forget"
                self.error = ("本次已停止连接，但未能清除本机授权。请检查设置后重试。" if action == "forget"
                              else "未能记住本机授权，重新打开素材库时需要再次确认。")
        self._sync()

    def stop(self) -> None:
        self._timer.stop()
        self._pending = None
        self._session = None
        self._authorized = False
        self.code = ""
        if self.prompt:
            self.prompt.reject()
        if self._bridge:
            self.tasks.start(None, self._bridge.stop)
            self._bridge = None
        self._sync()

    def revoke(self) -> None:
        self.stop()
        self.library = None
        self.forget_failed = False
        self.grant = self.error = ""
        if self.dialog:
            self.dialog.close()
            self.dialog.deleteLater()
            self.dialog = None

    def _remember(self, grant: str) -> None:
        self.grant = grant
        self.forget_failed = False
        self.error = ""
        settings = self.window._session
        if settings and self.library:
            self.tasks.start(("save" if grant else "forget", self.library),
                             partial(settings.remember_chrome_grant, self.library.id, grant))
        self._sync()

    def forget(self) -> None:
        self.stop()
        self._remember("")

    def _snapshot(self) -> dict:
        return {"libraryId": str(self.library.id), "libraryName": self.library.name,
                "folders": [_folder(f) for f in self.window.folders.folders], "busy": self._busy()}

    def _connect(self, request: BridgeRequest) -> None:
        # The random installation ID and bearer token never enter the settings file.
        identity = f"{self.library.id}:{request.extension_id}:{request.client_id}"
        grant = request.extension_id + "." + sha256(identity.encode("ascii")).hexdigest()
        if self.grant == grant:
            self._authorize(request, grant)
        elif self.grant:
            request.reply(403, {"error": "已授权其他扩展，请先在 Iris 的「Chrome 拖放」中撤销授权。"})
        elif not request.interactive:
            request.reply(403, {"error": "请在扩展中点击「连接 Iris」，然后在桌面端允许连接。"})
        elif self.prompt or QApplication.activeModalWidget():
            request.reply(409, {"error": "请先处理 Iris 中的对话框，再重新连接。"})
        else:
            prompt = self.prompt = _AllowDialog(self.window, request)
            prompt.finished.connect(partial(self._decide, prompt, request, grant))
            prompt.show()
            prompt.raise_()
            prompt.activateWindow()
            QApplication.alert(self.window)

    def _decide(self, prompt: "_AllowDialog", request: BridgeRequest, grant: str, result: int) -> None:
        if prompt is not self.prompt:
            return
        self.prompt = None
        prompt.deleteLater()
        if (result == QDialog.DialogCode.Accepted and self.code and request.active
                and self.library is self.window.model.library and not self.window._closing):
            self._authorize(request, grant)
        else:
            request.reply(403, {"error": "Iris 未允许此次连接。"})

    def _authorize(self, request: BridgeRequest, grant: str) -> None:
        if request.reply(200, self._snapshot()):
            self._authorized = True
            if not self.grant:
                self._remember(grant)
            else:
                self._sync()

    def _busy(self) -> bool:
        window = self.window
        return bool(window._busy or self._pending or window.preview.row >= 0
                    or window.folders.resources.isChecked() or window.artist_dialog
                    or window.tool_resources or window.backup_dialog or QApplication.activeModalWidget())

    @Slot(object, object)
    def _dispatch(self, session: object, request: BridgeRequest) -> None:
        if not request.active:
            return
        window, library = self.window, self.library
        if (session is not self._session or not self.code or window._closing
                or not library or library is not window.model.library):
            request.reply(409, {"error": "连接已失效，请重新连接 Iris。"})
            return
        if request.action == "connect":
            self._connect(request)
            return
        if not self._authorized:
            request.reply(403, {"error": "请先在 Iris 允许连接。"})
            return
        folders = window.folders.folders
        if request.action == "folders":
            request.reply(200, self._snapshot())
            return
        if request.library_id != library.id:
            request.reply(409, {"error": "素材库已变更，请重新选择。"})
            return
        if self._busy():
            request.reply(409, {"error": "Iris 正忙，请返回素材网格后再试。"})
            return
        if request.folder_id is not None and not any(f.id == request.folder_id for f in folders):
            request.reply(409, {"error": "该文件夹已失效，请刷新后重新选择。"})
            return
        if request.action == "create":
            self._pending = request
            window._set_busy(True)
            window.tasks.start("chrome-create", partial(_create, library, request))
        elif request.action == "import":
            self._pending = request
            self._timer.start(12000)
            window.import_web_image(ExtensionClip(request.clip), None, request.folder_id)
        else:
            request.reply(400, {"error": "不支持的操作。"})

    def finish_create(self, result: object, error: str) -> None:
        request, self._pending = self._pending, None
        if error or not isinstance(result, tuple):
            self.window._notice(error or "创建文件夹失败。")
            if request:
                request.reply(409, {"error": "创建失败，请检查名称和父文件夹并刷新目录。"})
            self.window.refresh(reload=False)
            return
        created, folders = result
        self.window.folders.populate(folders)
        self.window._notice("已从 Chrome 创建文件夹。")
        if request:
            request.reply(200, _folder(created))

    def pending_import(self) -> None:
        if self._pending and self._pending.action == "import":
            self._pending.reply(200, {"status": "pending", "message": "请在 Iris 确认或查看导入结果。"})
            self._pending = None
            self._timer.stop()

    def finish_import(self, report: object, error: str) -> None:
        if self._pending and self._pending.action == "import":
            self._timer.stop()
            self._pending.reply(*_import_result(report, error))
            self._pending = None


class _AllowDialog(QDialog):
    def __init__(self, window: "MainWindow", request: BridgeRequest) -> None:
        super().__init__(window)
        self.setWindowTitle("连接 Iris")
        self.setMinimumWidth(430)
        self.resize(466, 265)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        title = QLabel("允许 Chrome 扩展访问此素材库？")
        title.setStyleSheet("font-size: 17px; font-weight: 600;")
        layout.addWidget(title)
        name = QLabel(window.model.library.name)
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setWordWrap(True)
        themed_style(name, "color: #c4b5ff; font-size: 15px;")
        layout.addWidget(name)
        note = "此扩展可读取库名和文件夹列表、创建文件夹并导入图片。"
        if window._session:
            note += "Iris 会在本机记住此次授权。"
        info = QLabel(note + "仅当你刚刚点击了「连接 Iris」时才允许。")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addWidget(QLabel(f"扩展 ID    {request.extension_id}"))
        layout.addStretch()
        actions = QHBoxLayout()
        actions.addStretch()
        self.deny = QPushButton("拒绝")
        self.deny.setDefault(True)
        self.deny.clicked.connect(self.reject)
        actions.addWidget(self.deny)
        self.allow = QPushButton("允许连接")
        self.allow.setObjectName("primary")
        self.allow.setAutoDefault(False)
        self.allow.clicked.connect(self.accept)
        actions.addWidget(self.allow)
        layout.addLayout(actions)
        # The server invalidates the request on timeout or disconnect, even while Qt was busy.
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.reject() if not request.active else None)
        self.timer.start(250)


class _ConnectionDialog(QDialog):
    def __init__(self, controller: ChromeDrop) -> None:
        super().__init__(controller.window)
        self.controller = controller
        self.setWindowTitle("Chrome 拖放")
        self.setMinimumWidth(420)
        self.resize(460, 258)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        title = QLabel("从 Chrome 拖入图片")
        title.setStyleSheet("font-size: 17px; font-weight: 600;")
        layout.addWidget(title)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        themed_style(self.status, "color: #c4b5ff;")
        layout.addWidget(self.status)
        self.identity = QLabel()
        self.identity.setWordWrap(True)
        layout.addWidget(self.identity)
        info = QLabel("在 Chrome 的 Iris 扩展中点击「连接 Iris」，回到桌面端选择「允许连接」。"
                      "每个素材库需单独授权。停止拖放后，重新打开素材库会恢复监听。")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addStretch()
        actions = QHBoxLayout()
        self.toggle = QPushButton()
        self.toggle.clicked.connect(self._toggle)
        actions.addWidget(self.toggle)
        self.forget = QPushButton("撤销授权并停止")
        self.forget.clicked.connect(controller.forget)
        actions.addWidget(self.forget)
        actions.addStretch()
        close = QPushButton("完成")
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def sync(self) -> None:
        bridge = self.controller
        enabled = bridge._bridge is not None
        current = bridge.window.model.library
        self.status.setText(bridge.error or f"{bridge.status}    ·    {current.name if current else ''}")
        self.identity.setText(f"已授权扩展    {bridge.grant[:32]}" if bridge.grant else "尚未授权扩展")
        self.forget.setVisible(bool(bridge.grant) or bridge.forget_failed)
        self.forget.setText("重试撤销" if bridge.forget_failed else "撤销授权并停止")
        self.toggle.setText("停止拖放" if enabled else "开启拖放")
        self.toggle.setEnabled(enabled or not bridge.window._busy)

    def _toggle(self) -> None:
        if self.controller._bridge:
            self.controller.stop()
        else:
            self.controller.start()
