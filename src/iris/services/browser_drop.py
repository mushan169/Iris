"""Import one browser-supplied image and its credit. Never fetch remote content."""

import base64
import re
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from threading import Event
from unicodedata import category
from urllib.parse import unquote, urljoin, urlsplit
from uuid import UUID

from iris.domain.assets import ImportCredit
from iris.domain.library import Library, LibraryError
from iris.domain.metadata import MetadataPatch
from iris.services.artist_matching import browser_artist_name, post_identity
from iris.services.artists import ArtistService
from iris.services.imports import DuplicateResolver, ImportReport, ImportResult, ImportService
from iris.services.metadata import MetadataService
from iris.services.resources import safe_url

MAX_IMAGE_BYTES = 64 * 1024 * 1024
MAX_FRAGMENT = 1024 * 1024
_INLINE = re.compile(r"data:image/(?:png|jpeg|webp|bmp);base64,", re.I)


@dataclass(frozen=True, slots=True)
class BrowserImage:
    credit: ImportCredit
    image_url: str
    inline: str = ""
    profile_url: str = ""
    display_name: str = ""
    file_name: str = ""


class _Fragment(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.link = ""
        self.images: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        fields = dict(attrs)
        if tag == "a":
            self.link = fields.get("href") or ""
        elif tag == "img":
            title = fields.get("alt") or fields.get("title") or ""
            self.images.append((self.link, fields.get("src") or "", title))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self.link = ""


def _web(value: str, base: str = "") -> str:
    if not value or len(value) > 4096 or not value.isprintable():
        return ""
    try:
        return safe_url(urljoin(base, value)) or ""
    except ValueError:
        return ""


def _image_link(url: str) -> bool:
    parts = urlsplit(url)
    return bool(
        parts.hostname in ("pbs.twimg.com", "i.pximg.net")
        or re.search(r"\.(?:jpe?g|png|webp|bmp|gif|avif)$", parts.path, re.I)
    )


def browser_image(html: str = "", url: str = "", *, header: str = "") -> BrowserImage:
    """Choose a credit from CF_HTML, the wrapped image link and the dragged URI."""
    if len(html) > MAX_FRAGMENT:
        raise LibraryError("网页片段过大，请只拖一张图片或选择本地原图。")
    preamble = (header or html)[:8192].partition("<")[0]
    match = re.search(r"(?im)^SourceURL:[ \t]*([^\r\n\0]+)", preamble)
    page = _web(match[1]) if match else ""
    fragment = _Fragment()
    try:
        fragment.feed(html)
        fragment.close()
    except (ValueError, AssertionError) as exc:
        raise LibraryError("无法读取网页片段，请重新拖入图片。") from exc
    if len(fragment.images) > 1:
        raise LibraryError("网页中包含多张图片，请一次拖入一张以核对来源。")
    anchor, src, caption = fragment.images[0] if fragment.images else ("", "", "")
    inline = next((s for s in (src, url) if _INLINE.match(s)), "")
    if len(inline) > MAX_FRAGMENT:
        raise LibraryError("内嵌图片过大，请选择本地原图。")
    link, image, dragged = _web(anchor, page), _web(src, page), _web(url)
    if not image and dragged and _image_link(dragged):
        image = dragged
    links = [s for s in (link, page, dragged) if s]
    source = (
        next((s for s in links if post_identity(s)), "")
        or next((s for s in links if s != image and not _image_link(s)), "")
        or image or next(iter(links), "")
    )
    caption = " ".join(caption.split())[:500]
    notes = [caption] if caption and caption.isprintable() and not any(c in caption for c in "<>") else []
    if image and image != source:
        notes.append(f"图片地址  {image}")
    return BrowserImage(ImportCredit(source, "\n".join(notes)), image, inline)


def _temporary_name(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif data.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        ext = "webp"
    elif data.startswith(b"BM"):
        ext = "bmp"
    else:
        raise LibraryError("浏览器提供的格式不支持，请选择 JPEG、PNG、WebP 或 BMP 原图。")
    return f"image.{ext}"


def _incoming_name(image: BrowserImage, artist: str, local: Path | None) -> str:
    """Keep all browser text away from physical paths, including the staging directory."""
    if artist:
        name = artist
    elif local is not None:
        return local.name
    elif image.file_name:
        name = image.file_name
    else:
        url = image.image_url or (image.credit.source_url if _image_link(image.credit.source_url) else "")
        name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    name = "".join(
        c if (c.isprintable() or category(c) == "Zs") and c not in '/\\:*?"<>|' else "_" for c in name
    )
    name = name[:255].strip().rstrip(". ") or "图片"
    return "_" + name[:254] if PureWindowsPath(name).is_reserved() else name


def _credit_status(library: Library, result: ImportResult, source_url: str) -> ImportResult:
    if not result.operation or not source_url:
        return result
    if result.status == "imported":
        return replace(result, credit="saved")
    if result.status not in ("duplicate", "restored"):
        return result
    # Fill only blank credits through the inspector's compare-and-set operation.
    metadata = MetadataService(library)
    key = result.operation.asset.id
    try:
        if metadata.summary(key).source_url:
            return replace(result, credit="preserved")
        metadata.adopt_source(key, MetadataPatch(source_url=source_url))
    except LibraryError:
        return replace(result, credit="failed")
    return replace(result, credit="saved")


def import_browser_image(
    library: Library, image: BrowserImage, payload: bytes | Path | None, *, folder_id: UUID | None,
    cancel: Event, resolve_duplicate: DuplicateResolver | None = None,
    artists: ArtistService | None = None,
) -> ImportReport:
    """Stage browser bytes privately, then use the normal journal and duplicate resolver."""
    if cancel.is_set():
        return ImportReport((), 1, True, folder_id)
    if image.credit.source_url and not safe_url(image.credit.source_url):
        raise LibraryError("请检查来源网址。")
    artist = browser_artist_name(
        library, artists, image.credit.source_url, image.profile_url, image.display_name,
    )
    name = _incoming_name(image, artist, payload if isinstance(payload, Path) else None)
    credit = replace(image.credit, name=name)
    service = ImportService(library, resolve_duplicate=resolve_duplicate)
    if isinstance(payload, Path):
        result = service.import_file(payload, folder_id=folder_id, cancel=cancel, credit=credit)
    else:
        if payload is None and image.inline:
            try:
                payload = base64.b64decode(image.inline.partition(",")[2], validate=True)
            except ValueError as exc:
                raise LibraryError("网页内嵌图片损坏，请选择本地原图。") from exc
        if not payload or len(payload) > MAX_IMAGE_BYTES:
            raise LibraryError("未收到有效图片或图片超过 64 MiB，请选择本地原图。")
        try:
            with TemporaryDirectory(prefix="iris-drop-", ignore_cleanup_errors=True) as directory:
                path = Path(directory) / _temporary_name(payload)
                path.write_bytes(payload)
                result = service.import_file(path, folder_id=folder_id, cancel=cancel, credit=credit)
        except OSError as exc:
            raise LibraryError("无法暂存浏览器图片，请检查本机临时目录和剩余空间。") from exc
    result = _credit_status(library, result, image.credit.source_url)
    return ImportReport((result,), 1, result.status == "cancelled", folder_id)
