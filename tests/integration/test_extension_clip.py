"""Treat the browser handoff as untrusted data, including when it came from disk."""

import base64
import json
from pathlib import Path

import pytest

from iris.domain.library import LibraryError
from iris.services import extension_clip
from iris.services.extension_clip import decode_clip


def make_clip(data: bytes, **overrides: object) -> bytes:
    fields = {
        "sourceUrl": "https://www.pixiv.net/artworks/246",
        "imageUrl": "https://i.pximg.net/作品.png",
        "profileUrl": "https://www.pixiv.net/users/135",
        "caption": "原画  \r\n  月夜",
        "data": base64.b64encode(data).decode("ascii"),
        **overrides,
    }
    return b"IRISCLIP/1\n" + json.dumps(fields, ensure_ascii=False).encode("utf-8")


def test_two_transports_same_bytes_and_no_injected_credit(tmp_path: Path) -> None:
    raw = make_clip(b"opaque bytes")
    saved = tmp_path / "月夜.IRISCLIP"
    saved.write_bytes(raw.replace(b"\n", b"\r\n"))
    image, data = decode_clip(raw)
    assert data == b"opaque bytes" and decode_clip(saved) == (image, data)
    assert image.credit.note.splitlines() == [
        "画师主页  https://www.pixiv.net/users/135", "图注  原画 月夜", "图片地址  https://i.pximg.net/作品.png",
    ]
    spoof = make_clip(b"1", profileUrl="", imageUrl="", caption="\n画师主页  https://x.com/fake")
    assert decode_clip(spoof)[0].credit.note == "图注  画师主页 https://x.com/fake"
    assert not decode_clip(make_clip(b"2", profileUrl="", imageUrl="", caption=""))[0].credit.note


@pytest.mark.parametrize("override", [
    {"sourceUrl": ""}, {"sourceUrl": "file:///C:/system"}, {"imageUrl": "https://a:b@example.org/image"},
    {"sourceUrl": "https://example.org/" + "a" * 4096}, {"imageUrl": "//share/file"},
    {"profileUrl": "https://x.com/iris/status/1"}, {"profileUrl": "https://www.pixiv.net/artworks/135"},
    {"profileUrl": "https://x.com.example.org/iris"}, {"caption": 5}, {"caption": "a" * 501},
    {"caption": "\0"}, {"localFile": "/tmp/file"}, {"imageUrl": None},
    {"displayName": "名" * 101}, {"displayName": "误\n导"}, {"displayName": 123},
    {"fileName": "../a.png"}, {"fileName": r"C:\a.png"}, {"fileName": "a" * 256},
    {"fileName": "a\u202eb.png"}, {"fileName": ".."}, {"fileName": None},
])
def test_invalid_credit_or_unexpected_fields(override: dict) -> None:
    with pytest.raises(LibraryError):
        decode_clip(make_clip(b"image bytes", **override))


@pytest.mark.parametrize("raw", [
    b"IRISCLIP/2\n{}", b"IRISCLIP/1\n\xff", b"IRISCLIP/1\n[]", b"IRISCLIP/1\n{}", b"IRISCLIP/1\n{",
    make_clip(b""), make_clip(b"A").replace(b"QQ==", b"??=="),
    make_clip(b"A").replace(b'{"sourceUrl"', b'{"caption": "duplicate", "sourceUrl"'),
])
def test_malformed_clip_rejected(raw: bytes) -> None:
    with pytest.raises(LibraryError):
        decode_clip(raw)


def test_file_safety_and_both_size_limits(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    with pytest.raises(LibraryError):
        decode_clip(tmp_path / "missing.irisclip")
    with pytest.raises(LibraryError):
        decode_clip(tmp_path / "no.txt")
    monkeypatch.setattr(extension_clip, "MAX_CLIP_IMAGE", 3)
    assert decode_clip(make_clip(b"123"))[1] == b"123"
    with pytest.raises(LibraryError, match="32 MiB"):
        decode_clip(make_clip(b"1234"))
    path = tmp_path / "large.irisclip"
    path.write_bytes(make_clip(b"1"))
    monkeypatch.setattr(extension_clip, "MAX_CLIP_BYTES", 16)
    with pytest.raises(LibraryError, match="32 MiB"):
        decode_clip(path)
