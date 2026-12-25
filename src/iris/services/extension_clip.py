"""Decode a single offline Iris extension handoff on the import worker."""

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from unicodedata import category

from iris.domain.assets import ImportCredit
from iris.domain.library import LibraryError
from iris.infrastructure.storage.library import check_directory_path, check_file, unique_fields
from iris.services.artist_matching import profile_identity
from iris.services.browser_drop import BrowserImage
from iris.services.resources import safe_url

MAX_CLIP_IMAGE = 32 * 1024 * 1024
_MAX_ENCODED = ((MAX_CLIP_IMAGE + 2) // 3) * 4
# Allow JSON escapes in the three URLs and the caption, but bound reads before parsing.
MAX_CLIP_BYTES = _MAX_ENCODED + 160 * 1024
_FIELDS = {"sourceUrl", "imageUrl", "profileUrl", "caption", "data"}
_OPTIONAL = {"displayName", "fileName"}
_INVALID = "无法读取 Iris 图片包，请从扩展重新拖入或导出 .irisclip 文件。"
_LARGE = "Iris 图片包过大，请使用不超过 32 MiB 的图片。"


@dataclass(frozen=True, slots=True)
class ExtensionClip:
    """Detached drag bytes or an explicitly selected file, never a path from JSON."""

    content: bytes | Path
    windows_text: bool = False

    def unpack(self) -> tuple[BrowserImage, bytes]:
        if self.windows_text and isinstance(self.content, bytes):
            try:
                # Native Windows CF_UNICODETEXT is UTF-16LE with a final NUL.
                text = self.content.decode("utf-16le").removesuffix("\0")
            except UnicodeDecodeError as exc:
                raise LibraryError(_INVALID) from exc
            return decode_clip(text.encode("utf-8"))
        return decode_clip(self.content)


def _read(path: Path) -> bytes:
    if path.suffix.lower() != ".irisclip" or path.as_posix().startswith("//"):
        raise LibraryError(_INVALID)
    try:
        check_directory_path(path)
        check_file(path)
        with path.open("rb") as stream:
            return stream.read(MAX_CLIP_BYTES + 1)
    except (OSError, ValueError, LibraryError) as exc:
        raise LibraryError("请选择本机可读取的普通 .irisclip 文件。") from exc


def decode_clip(content: bytes | Path) -> tuple[BrowserImage, bytes]:
    """Treat both transports as untrusted input. Image inspection follows in ImportService."""
    raw = _read(content) if isinstance(content, Path) else content
    if len(raw) > MAX_CLIP_BYTES:
        raise LibraryError(_LARGE)
    if not raw.startswith((b"IRISCLIP/1\n", b"IRISCLIP/1\r\n")):
        raise LibraryError(_INVALID)
    try:
        fields = json.loads(raw[raw.index(b"\n") + 1:].decode("utf-8"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError, LibraryError) as exc:
        raise LibraryError(_INVALID) from exc
    if (not isinstance(fields, dict) or not _FIELDS <= fields.keys() <= _FIELDS | _OPTIONAL
            or any(not isinstance(value, str) for value in fields.values())):
        raise LibraryError(_INVALID)

    source, image, profile = fields["sourceUrl"], fields["imageUrl"], fields["profileUrl"]
    if not source or any(value and (len(value) > 4096 or safe_url(value) != value)
                         for value in (source, image, profile)):
        raise LibraryError("图片包中的来源或图片网址无效，请核对扩展中的网址。")
    if profile and not profile_identity(profile):
        raise LibraryError("画师主页须为 X 或 Pixiv 的个人主页。")
    # Optional hints from newer extensions are metadata only. Never open a file by this name.
    display_name, file_name = fields.get("displayName", ""), fields.get("fileName", "")
    if (len(display_name) > 100 or len(file_name) > 255
            or any(category(c).startswith("C") or c in "\u2028\u2029" for c in display_name + file_name)
            or file_name in (".", "..") or any(c in file_name for c in "/\\")):
        raise LibraryError(_INVALID)
    caption = fields["caption"]
    if len(caption) > 500 or not all(c.isprintable() or c.isspace() for c in caption):
        raise LibraryError("请使用不超过 500 字的有效图注。")
    caption = " ".join(caption.split())
    notes = []
    if profile:
        notes.append(f"画师主页  {profile}")
    if caption:
        notes.append(f"图注  {caption}")
    if image and image != source:
        notes.append(f"图片地址  {image}")

    encoded = fields["data"]
    if len(encoded) > _MAX_ENCODED:
        raise LibraryError(_LARGE)
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise LibraryError(_INVALID) from exc
    if not data:
        raise LibraryError(_INVALID)
    if len(data) > MAX_CLIP_IMAGE:
        raise LibraryError(_LARGE)
    return BrowserImage(
        ImportCredit(source, "\n".join(notes)), image, profile_url=profile,
        display_name=display_name.strip() if profile else "", file_name=file_name,
    ), data
