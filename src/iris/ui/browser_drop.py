"""Qt MIME adapter and the no-network fallback for browser drops."""

from dataclasses import replace
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING
from uuid import UUID

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, Qt, QUrl
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from iris.domain.library import Library, LibraryError
from iris.services.artists import ArtistService
from iris.services.browser_drop import (
    MAX_FRAGMENT, MAX_IMAGE_BYTES, BrowserImage, browser_image, import_browser_image,
)
from iris.services.extension_clip import MAX_CLIP_BYTES, ExtensionClip
from iris.services.imports import DuplicateResolver, ImportReport
from iris.services.resources import safe_url
from iris.ui.theme import themed_style

if TYPE_CHECKING:
    from iris.ui.main_window import MainWindow

type Payload = Path | bytes | QImage | None
_ENCODED = ("image/png", "image/jpeg", "image/webp", "image/bmp")
_CF_HTML = 'application/x-qt-windows-mime;value="HTML Format"'
_CF_TEXT = 'application/x-qt-windows-mime;value="CF_UNICODETEXT"'


def clip_text_format(mime: QMimeData) -> str:
    """Check the MIME labels only. DragMove can run many times per second."""
    if mime.hasFormat("text/plain"):
        return "text/plain"
    return next((fmt for fmt in mime.formats() if fmt == _CF_TEXT
                 or fmt.lower().replace(" ", "") == "text/plain;charset=utf-8"), "")


def extension_text(mime: QMimeData) -> tuple[QByteArray, bool] | None:
    """Prefer Qt's UTF-8 projection of Chrome's text. Do not parse JSON here."""
    if fmt := clip_text_format(mime):
        text = mime.data(fmt)
        native = fmt == _CF_TEXT
        if text.startsWith("IRISCLIP/".encode("utf-16le") if native else b"IRISCLIP/"):
            return text, native
    return None


def snapshot_clip(text: QByteArray, native: bool) -> ExtensionClip:
    if text.size() > (MAX_CLIP_BYTES * 2 + 2 if native else MAX_CLIP_BYTES):
        raise LibraryError("Iris 图片包过大，请使用不超过 32 MiB 的图片。")
    return ExtensionClip(bytes(text), native)


def is_web_drop(mime: QMimeData) -> bool:
    """Keep mixed, remote filesystem and ambiguous URI lists out of both routes."""
    if mime.hasUrls():
        urls = mime.urls()
        return len(urls) == 1 and (
            urls[0].scheme() in ("http", "https")
            and bool(safe_url(urls[0].toString(QUrl.ComponentFormattingOption.FullyEncoded)))
            or urls[0].scheme() == "data" and urls[0].toString().lower().startswith("data:image/")
        )
    return (mime.hasHtml() or mime.hasFormat(_CF_HTML) or mime.hasImage()
            or any(mime.hasFormat(fmt) for fmt in _ENCODED))


def snapshot(mime: QMimeData, local: Path | None = None) -> tuple[BrowserImage, Payload]:
    """Detach MIME data before returning from the drop event. Don't fetch any URLs."""
    html = mime.html() if mime.hasHtml() else ""
    header = ""
    if mime.hasFormat(_CF_HTML):
        raw = mime.data(_CF_HTML)
        header = bytes(raw[:8192]).decode("utf8", "replace")
        if not html and raw.size() <= MAX_FRAGMENT:
            html = bytes(raw).decode("utf8", "replace")
    url = ""
    if not local:
        if mime.hasUrls():
            url = mime.urls()[0].toString(QUrl.ComponentFormattingOption.FullyEncoded)
        elif mime.hasText():
            url = mime.text().strip()
    image = browser_image(html, url, header=header)
    if local:
        return image, local
    for fmt in _ENCODED:
        if mime.hasFormat(fmt):
            data = mime.data(fmt)
            if data.size() > MAX_IMAGE_BYTES:
                raise LibraryError("浏览器传入的图片超过 64 MiB，请选择本地原图。")
            if data:
                return image, bytes(data)
    if image.inline:
        return image, None
    if mime.hasImage():
        pixels = mime.imageData()
        if isinstance(pixels, QPixmap):
            pixels = pixels.toImage()
        if isinstance(pixels, QImage) and not pixels.isNull():
            if pixels.sizeInBytes() > 256 * 1024 * 1024:
                raise LibraryError("浏览器传入的像素过大，请选择本地原图。")
            return image, QImage(pixels)
    if not image.credit.source_url:
        raise LibraryError("浏览器没有提供图片或有效网页地址，请拖入本地原图。")
    return image, None


def run_import(
    library: Library, image: BrowserImage | ExtensionClip, payload: Payload,
    folder_id: UUID | None, cancel: Event, resolve_duplicate: DuplicateResolver,
    artists: ArtistService | None = None,
) -> ImportReport:
    """Encode only a pixel-only Qt drag. Original compressed image bytes always win."""
    if cancel.is_set():
        return ImportReport((), 1, True, folder_id)
    if isinstance(image, ExtensionClip):
        image, payload = image.unpack()
    elif isinstance(payload, QImage):
        buffer = QBuffer()
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not payload.save(buffer, "PNG"):
            raise LibraryError("无法读取拖入的图片，请改用本地原图。")
        payload = bytes(buffer.data())
    return import_browser_image(
        library, image, payload, folder_id=folder_id, cancel=cancel, resolve_duplicate=resolve_duplicate,
        artists=artists,
    )


class BrowserLinkDialog(QDialog):
    """Keep the selected destination and credit while the user supplies the missing original."""

    def __init__(
        self, window: "MainWindow", image: BrowserImage, folder_id: UUID | None, target_name: str,
    ) -> None:
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("从网页导入图片")
        self.setMinimumWidth(440)
        self.resize(530, 230)
        self._window, self._image = window, image
        self._library, self._folder_id = window.model.library, folder_id
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(10)
        title = QLabel()
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setText(f"导入到  {target_name}")
        title.setWordWrap(True)
        title.setStyleSheet("font-size: 17px; font-weight: 600;")
        layout.addWidget(title)
        explanation = QLabel("浏览器只传入了链接。请选择对应的本地图片，Iris 会一并保存下面的来源网址。")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self.source = QLineEdit(image.credit.source_url)
        self.source.setAccessibleName("来源网址")
        self.source.setCursorPosition(0)
        layout.addWidget(self.source)
        self.error = QLabel()
        themed_style(self.error, "color: #ffb8a3;")
        self.error.hide()
        layout.addWidget(self.error)
        layout.addStretch()
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.choose = QPushButton("选择本地图片…")
        self.choose.setObjectName("primary")
        self.choose.setDefault(True)
        self.choose.clicked.connect(self._select)
        row.addWidget(self.choose)
        layout.addLayout(row)

    def _select(self) -> None:
        url = safe_url(self.source.text())
        if not url:
            self.error.setText("请填写有效的 HTTP 或 HTTPS 网址。")
            self.error.show()
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, "选择对应的本地图片", "", "图片 (*.jpg *.jpeg *.png *.bmp *.webp);;所有文件 (*)"
        )
        if not filename:
            return
        if self._window.model.library is not self._library or self._window._busy or self._window._closing:
            self.reject()
            return
        updated = replace(self._image, credit=replace(self._image.credit, source_url=url))
        self.accept()
        self._window.import_web_image(updated, Path(filename), self._folder_id)
