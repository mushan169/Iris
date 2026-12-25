"""Exercise the actual extension serializer and desktop importer together, without network."""

import shutil
import subprocess
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest

from iris.services import FolderService, LibraryService, MetadataService
from iris.services.artist_matching import link_matches, review_matches
from iris.services.artists import Artist, ArtistService
from iris.services.browser_drop import import_browser_image
from iris.services.extension_clip import ExtensionClip, decode_clip


_ROOT = Path(__file__).resolve().parents[2]
_DEMO = _ROOT / "docs" / "benchmarks" / "iris-demo.irisclip"


def test_documented_clip_is_a_self_contained_example(tmp_path: Path) -> None:
    image, data = decode_clip(_DEMO)
    assert image.credit.source_url == "https://example.org/iris/demo"
    assert "Iris 自制离线示例" in image.credit.note
    assert not image.image_url
    library = LibraryService().create(tmp_path / "test.irislib")
    result, = import_browser_image(library, image, data, folder_id=None, cancel=Event()).results
    assert result.status == "imported"
    assert result.operation.asset.image.name == "图片.png"
    assert (library.root / result.operation.asset.image.relative_path).read_bytes() == data


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is optional for Iris desktop development")
def test_chrome_drag_to_confirmed_pixiv_credit(tmp_path: Path) -> None:
    _, data = decode_clip(_DEMO)
    script = """
    import { readFileSync } from 'node:fs';
    import { inferOrigin } from './extensions/iris-chrome/origin.mjs';
    import { packet, dragPacket } from './extensions/iris-chrome/transfer.mjs';
    const metadata = inferOrigin({
      pageUrl: 'https://pixiv.net/en/artworks/123?session=secret',
      srcUrl: 'https://i.pximg.net/img/123.png?token=secret',
    }, {profileUrl:'https://www.pixiv.net/users/456', alt:'夜风 🌙'});
    const drag = { clearData() {}, setData(mime, text) {
      if (mime !== 'text/plain') throw new Error('Unexpected transport');
      process.stdout.write(text);
    }};
    dragPacket(drag, packet(metadata, readFileSync(0).toString('base64')));
    """
    encoded = subprocess.run(
        [shutil.which("node"), "--input-type=module", "-e", script],
        cwd=_ROOT, input=data, capture_output=True, check=True, timeout=15,
    ).stdout
    assert b"secret" not in encoded
    native = (encoded.decode("utf8").replace("\n", "\r\n") + "\0").encode("utf-16le")
    image, content = ExtensionClip(native, windows_text=True).unpack()
    assert (image, content) == decode_clip(encoded)
    assert content == data
    library = LibraryService().create(tmp_path / "library.irislib")
    folder = FolderService(library).create("收藏")
    path = tmp_path / "profiles" / "artists.json"
    service = ArtistService(path)
    artist = Artist(uuid4(), "测试画师", ("https://www.pixiv.net/users/456",))
    service.save(library, artist, new=True)
    result, = import_browser_image(
        library, image, content, folder_id=folder.id, cancel=Event(), artists=service,
    ).results
    asset = result.operation.asset
    assert asset.image.name == "Pixiv 456 测试画师.png"
    stored = MetadataService(library).summary(asset.id)
    assert stored.source_url == "https://www.pixiv.net/artworks/123"
    assert stored.note.splitlines() == [
        "画师主页  https://www.pixiv.net/users/456", "图注  夜风 🌙", "图片地址  https://i.pximg.net/img/123.png",
    ]
    review = review_matches(library, service, (asset.id,))
    assert review.rows[0].status == "suggested" and review.rows[0].artist_id == artist.id
    assert service.load(library) == (artist,)
    link_matches(library, service, review, frozenset([asset.id]))
    assert ArtistService(path).load(library)[0].asset_ids == (asset.id,)
    assert MetadataService(library).summary(asset.id) == stored
