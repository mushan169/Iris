"""Drive real Iris main-window drops with locally generated extension data."""

from pathlib import Path
from threading import get_ident

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent
from PySide6.QtWidgets import QApplication, QFileDialog

from iris.domain.library import Library
from iris.services import AssetService, FolderService, MetadataPatch, MetadataService, extension_clip
from iris.ui.main_window import MainWindow
from test_extension_clip import make_clip
from test_folder_drop_desktop import (
    drop_files, drop_web, library, open_library, picture, row_point, wait_for, window,
)


@pytest.mark.parametrize("mode", ["text", "html", "utf8", "utf16", "file", "picker"])
def test_clip_import_preserves_bytes_and_credit_on_worker(
    window: MainWindow, library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    target = FolderService(library).create("画师收藏")
    source = picture(tmp_path / "手绘.png", "navy").read_bytes()
    clip = tmp_path / "作品.irisclip"
    packet = make_clip(source).replace(b"\n", b"\r\n")
    open_library(window, library)
    calls = []
    decode = extension_clip.decode_clip

    def observe(content):
        calls.append(get_ident())
        return decode(content)

    monkeypatch.setattr(extension_clip, "decode_clip", observe)
    if mode in ("text", "html", "utf8", "utf16"):
        mime = QMimeData()
        if mode == "utf8":
            mime.setData("text/plain;charset=UTF-8", packet)
        elif mode == "utf16":
            mime.setData('application/x-qt-windows-mime;value="CF_UNICODETEXT"',
                         (packet.decode("utf-8") + "\0").encode("utf-16le"))
        else:
            mime.setText(packet.decode("utf-8"))
        if mode == "html":
            mime.setHtml('<img src="https://example.org/other.png">')
            mime.setData("image/png", b"other")
        drop_web(window, target.id, mime)
    else:
        clip.write_bytes(packet)
        if mode == "file":
            drop_files(window, row_point(window, target.id), clip)
        else:
            monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: ([str(clip)], ""))
            window.choose_files()
    wait_for(lambda: not window._busy and window.model.rowCount() == 1)
    assert len(calls) == 1 and calls[0] != get_ident()
    assert window.model.folder_id == (None if mode == "picker" else target.id)
    asset = window.model.asset(0)
    assert (library.root / asset.image.relative_path).read_bytes() == source
    info = MetadataService(library).summary(asset.id)
    assert info.source_url == "https://www.pixiv.net/artworks/246"
    assert info.note.splitlines() == [
        "画师主页  https://www.pixiv.net/users/135", "图注  原画 月夜", "图片地址  https://i.pximg.net/作品.png",
    ]
    if mode in ("file", "picker"):
        assert clip.read_bytes() == packet


def test_duplicate_clip_reuse_never_replaces_manual_credit(
    window: MainWindow, library: Library, tmp_path: Path,
) -> None:
    target = FolderService(library).create("图集")
    source = picture(tmp_path / "参考图.png", "teal")
    open_library(window, library)
    window.import_paths([source])
    wait_for(lambda: not window._busy and window.model.rowCount() == 1)
    uid = window.model.asset(0).id
    metadata = MetadataService(library)
    metadata.update([uid], MetadataPatch(source_url="手填来源", note="已有备注"))
    before = metadata.summary(uid)
    mime = QMimeData()
    mime.setText(make_clip(source.read_bytes()).decode("utf-8"))
    drop_web(window, target.id, mime)
    wait_for(lambda: window.import_dialog is not None)
    window.import_dialog.confirm.click()
    wait_for(lambda: not window._busy and window.model.folder_id == target.id)
    assert FolderService(library).memberships(uid) == (target.id,)
    assert metadata.summary(uid) == before and AssetService(library).list_assets().total == 1


def test_bad_clip_does_not_fall_back_to_another_image(
    window: MainWindow, library: Library, tmp_path: Path,
) -> None:
    target = FolderService(library).create("画师收藏")
    source = picture(tmp_path / "原图.png", "gray")
    open_library(window, library)
    mime = QMimeData()
    mime.setText("普通文本")
    enter = QDragEnterEvent(QPointF(row_point(window, target.id)), Qt.DropAction.CopyAction, mime,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(window, enter)
    assert not enter.isAccepted()
    mime.setText("IRISCLIP/1\n{}")
    mime.setData("image/png", source.read_bytes())
    drop_web(window, target.id, mime)
    wait_for(lambda: not window._busy)
    assert "图片包" in window.footer.message.text()
    mime.setText(make_clip(b"not an image").decode("utf-8"))
    drop_web(window, target.id, mime)
    wait_for(lambda: not window._busy)
    assert "格式不支持" in window.footer.message.text()
    clip = tmp_path / "合并.irisclip"
    clip.write_bytes(make_clip(source.read_bytes()))
    window.import_paths([source, clip])
    assert "单独" in window.footer.message.text() and not window._busy
    assert AssetService(library).list_assets().total == 0


def test_clip_drag_move_does_not_retrieve_the_packet(
    window: MainWindow, library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = FolderService(library).create("图集")
    open_library(window, library)
    mime = QMimeData()
    mime.setText("IRISCLIP/1\n{}")
    args = (QPointF(row_point(window, target.id)), Qt.DropAction.CopyAction, mime,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    calls = []
    read = mime.data
    monkeypatch.setattr(mime, "data", lambda fmt: calls.append(fmt) or read(fmt))
    window.drops.enter(QDragEnterEvent(*args))
    assert calls == ["text/plain"]
    for _ in range(5):
        event = QDragMoveEvent(*args)
        window.drops.move(event)
        assert event.isAccepted()
    assert calls == ["text/plain"]
    window.drops.clear()
