"""Browser drag metadata and byte-preserving import tests on temporary libraries."""

from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.assets import ImportCredit
from iris.domain.library import LibraryError
from iris.infrastructure.storage.imports import stage_original
from iris.services import AssetService, ImportService, LibraryService, MetadataPatch, MetadataService
from iris.services.artists import Artist, ArtistService
from iris.services.browser_drop import browser_image, import_browser_image
from iris.services.extension_clip import decode_clip
from test_extension_clip import make_clip


def test_browser_credit_uses_the_original_post_and_resolves_relative_image_links() -> None:
    post = "https://x.com/example/status/123"
    image = browser_image(
        f'Version:1.0\r\nSourceURL:{post}\r\n<a href="https://x.com/example">'
        '<img alt="夜空" src="//pbs.twimg.com/media/sky?format=jpg&amp;name=large"></a>',
        "https://pbs.twimg.com/media/sky?format=jpg&name=large",
    )
    assert image.credit.source_url == post
    assert image.image_url == "https://pbs.twimg.com/media/sky?format=jpg&name=large"
    assert image.credit.note == f"夜空\n图片地址  {image.image_url}"
    relative = browser_image(
        '<a href="/artworks/567"><img src="https://i.pximg.net/foo.png"></a>',
        header="SourceURL:https://www.pixiv.net/users/123",
    )
    assert relative.credit.source_url == "https://www.pixiv.net/artworks/567"
    assert browser_image(url="https://example.org/a.png").credit == ImportCredit("https://example.org/a.png")


@pytest.mark.parametrize("url", [
    "file:///D:/secrets.png", "//server/private", "javascript:alert(1)", "https://name:pw@example.org/p",
    "https://[bad", "https://host:99999/a", "data:text/html;base64,YQo=",
])
def test_unsafe_web_links_are_not_suggested(url: str) -> None:
    image = browser_image(f'<a href="{url}"><img src="{url}"></a>', url)
    assert not image.image_url and not image.inline and image.credit == ImportCredit()


def test_refuse_ambiguous_or_corrupt_drags(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "测试")
    with pytest.raises(LibraryError, match="多张图片"):
        browser_image('<img src="https://example.org/a.png"><img src="https://example.org/b.png">')
    with pytest.raises(LibraryError, match="损坏"):
        import_browser_image(
            library, browser_image('<img src="data:image/png;base64,???">'), None,
            folder_id=None, cancel=Event(),
        )
    assert AssetService(library).list_assets().total == 0


def test_browser_drop_duplicate_manual_data_and_cancellation(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "测试")
    src = tmp_path / "o.png"
    Image.new("RGB", (10, 12), "navy").save(src)
    data = src.read_bytes()
    key = ImportService(library).import_file(src).operation.asset.id
    metadata = MetadataService(library)
    metadata.update((key,), MetadataPatch(note="保留手写笔记", author="已确认"))
    image = browser_image(
        '<a href="https://x.com/abc/status/12"><img src="https://image.example/a.png" alt="图片描述"></a>'
    )
    stop = Event()

    def receive(choice):
        return import_browser_image(
            library, image, data, folder_id=None, cancel=stop, resolve_duplicate=lambda match: choice,
        ).results[0]

    assert receive("skip").status == "skipped"
    assert metadata.summary(key).source_url == ""
    assert receive("reuse").credit == "saved"
    assert metadata.summary(key).source_url == image.credit.source_url
    assert metadata.summary(key).note == "保留手写笔记"
    metadata.update((key,), MetadataPatch(source_url="已确认的原始来源"))
    before = metadata.summary(key)
    assert receive("reuse").credit == "preserved"
    copied = receive("copy")
    assert copied.status == "imported" and copied.credit == "saved"
    assert copied.operation.asset.image.name == "@abc.png"
    assert AssetService(library).get_asset(key).image.name == "o.png"
    assert metadata.summary(copied.operation.asset.id).source_url == image.credit.source_url
    assert receive("cancel").status == "cancelled"
    assert metadata.summary(key) == before
    assert AssetService(library).list_assets().total == 2


def test_same_author_same_name_different_images_keep_originals(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "测试")
    service = AssetService(library)
    for post, color in enumerate(("teal", "orange"), 1):
        source = tmp_path / f"原始 {post}.jpg"
        Image.new("RGB", (10, 12), color).save(source)
        image, data = decode_clip(make_clip(
            source.read_bytes(), sourceUrl=f"https://x.com/SSpqdn/status/{post}/photo/1",
            imageUrl=f"https://pbs.twimg.com/media/unknown{post}?format=jpg",
            profileUrl="https://x.com/SSpqdn", displayName="ててて",
        ))
        received, = import_browser_image(library, image, data, folder_id=None, cancel=Event()).results
        assert received.status == "imported"
        assert received.operation.asset.image.name == "@SSpqdn ててて.jpg"
        assert (library.root / received.operation.target_path).read_bytes() == data == source.read_bytes()
    items = service.list_assets().items
    assert len({asset.id for asset in items}) == len({asset.image.relative_path for asset in items}) == 2
    assert {asset.image.name for asset in items} == {"@SSpqdn ててて.jpg"}


@pytest.mark.parametrize(("fields", "expected"), [
    ({}, "原图 (1).PNG"),
    ({"fileName": "手选.含空格 01.png"}, "手选.含空格 01.png"),
    ({"fileName": "星空\u3000夏.png"}, "星空\u3000夏.png"),
    ({"fileName": "本地.jpg"}, "本地.png"),
    ({"sourceUrl": "https://twitter.com/Some_Art/status/12"}, "@Some_Art.png"),
    ({"sourceUrl": "https://x.com/i/web/status/12"}, "原图 (1).PNG"),
    ({"sourceUrl": "https://x.com/home", "displayName": "陌生人"}, "原图 (1).PNG"),
    ({"sourceUrl": "https://www.pixiv.net/artworks/123"}, "原图 (1).PNG"),
    ({"sourceUrl": "https://x.com/some/status/12", "profileUrl": "https://x.com/other",
      "displayName": "另一位"}, "原图 (1).PNG"),
    ({"sourceUrl": "https://x.com/some/status/12", "profileUrl": "https://pixiv.net/users/111",
      "displayName": "另一位"}, "原图 (1).PNG"),
    ({"profileUrl": "https://pixiv.net/users/456", "displayName": "星夜"}, "Pixiv 456 星夜.png"),
    ({"profileUrl": "https://x.com/Art", "displayName": "@art"}, "@Art.png"),
    ({"imageUrl": "https://example.org/folder/nul.png"}, "_nul.png"),
    ({"imageUrl": "https://example.org/folder/a%2Fb.png"}, "a_b.png"),
    ({"imageUrl": "https://pbs.twimg.com/media/h8YU?format=png&name=large"}, "h8YU.png"),
])
def test_browser_display_names_preserve_original_or_confirmed_account(
    tmp_path: Path, fields: dict[str, str], expected: str,
) -> None:
    library = LibraryService().create(tmp_path / "测试")
    source = tmp_path / "demo.png"
    Image.new("RGB", (10, 12), "teal").save(source)
    defaults = {
        "sourceUrl": "https://example.org/page", "profileUrl": "",
        "imageUrl": "https://example.org/images/原图%20(1).PNG?token=secret",
        "caption": "画师主页  https://x.com/not_the_author",
    }
    image, data = decode_clip(make_clip(source.read_bytes(), **(defaults | fields)))
    result, = import_browser_image(library, image, data, folder_id=None, cancel=Event()).results
    assert result.status == "imported" and result.operation.asset.image.name == expected
    assert result.source.name == "image.png"


def test_browser_local_source_uses_only_one_exact_local_artist(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "测试")
    artists = ArtistService(tmp_path / "prefs" / "artists.json")
    image = browser_image(url="https://x.com/Artist/status/42")
    names = ("@Artist ててて.png", "@Artist.png", "原图 3.png")
    for n, name in enumerate(names, 1):
        if n < 3:
            artist = Artist(uuid4(), ("ててて", "同一主页")[n - 1], ("https://twitter.com/artist",))
            artists.save(library, artist, new=True)
        else:
            image = browser_image(url="https://example.org/page")
        source = tmp_path / f"原图 {n}.png"
        Image.new("RGB", (10, 11 + n), "teal").save(source)
        before = source.read_bytes()
        result, = import_browser_image(
            library, image, source, folder_id=None, cancel=Event(), artists=artists,
        ).results
        assert result.operation.asset.image.name == name
        assert source.read_bytes() == before


def test_browser_drop_credit_survives_recovery_and_failed_attempt_is_not_reused(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "测试")
    assets = AssetService(library)
    src = tmp_path / "o.png"
    Image.new("RGB", (10, 12), "navy").save(src)
    old = assets.prepare_import(src, credit=ImportCredit("https://example.org/old", name="@old")).operation
    assert old.asset.image.name == "@old.png"
    assets.fail_import(old.id, "cancelled")
    local = assets.prepare_import(src).operation
    assert local.asset.image.name == src.name
    assets.fail_import(local.id, "cancelled")
    credit = ImportCredit("https://example.org/new", "新来源", name="@new")
    pending = assets.prepare_import(src, credit=credit).operation
    stage_original(library, pending, src, Event())
    report, = ImportService(library).recover_pending()
    assert report.status == "recovered"
    assert assets.get_asset(pending.asset.id).image.name == "@new.png"
    fields = MetadataService(library).summary(pending.asset.id)
    assert (fields.source_url, fields.note) == (credit.source_url, credit.note)
