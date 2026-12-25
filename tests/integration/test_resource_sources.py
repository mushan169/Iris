"""Resource cards and their image pages share a live, library-local source scope."""

from pathlib import Path
from uuid import UUID

import pytest
from PIL import Image, PngImagePlugin

from iris.domain.library import Library
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetService, FolderService, ImportService, LibraryService, MetadataPatch,
    MetadataService, TrashService,
)
from iris.services.resource_sources import SourceService, source_site

CARD = "https://example.org/poses"


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "画集.irislib")


def add(library: Library, width: int, url: str) -> UUID:
    path = library.root.parent / f"example.org-{width}.png"
    info = PngImagePlugin.PngInfo()
    info.add_text("Source URL", CARD)
    with Image.new("RGB", (width, 10), "teal") as image:
        image.save(path, pnginfo=info)
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation
    key = result.operation.asset.id
    MetadataService(library).update([key], MetadataPatch(source_url=url, note=CARD))
    return key


@pytest.mark.parametrize(("url", "site"), [
    (" HTTP://WWW.Example.org.:8080/画集?q=1#图 ", "example.org"),
    ("https://www.例子.测试/", "xn--fsqu00a.xn--0zwm56d"),
    ("https://XN--FSQU00A.XN--0ZWM56D/", "xn--fsqu00a.xn--0zwm56d"),
    ("https://[2001:0DB8:0:0:0:0:0:1]:81/art", "2001:db8::1"),
    ("http://192.0.2.1:80", "192.0.2.1"),
    ("https://www2.example.org", "www2.example.org"),
    ("https://art.example.org", "art.example.org"),
    ("https://example.org.invalid/https://example.org", "example.org.invalid"),
    ("https://other.test/?source=https://example.org", "other.test"),
    ("https://user:secret@example.org", None),
    ("https://example.org@other.test", None),
    ("https://example.org:bad", None),
    ("https://example.org/%xx", None),
    ("https://example..org", None),
    ("ftp://example.org", None),
    ("example.org", None),
    (r"C:\素材\example.org", None),
    ("摘自 https://example.org", None),
    ("", None),
])
def test_exact_source_host(url: str, site: str | None) -> None:
    assert source_site(url) == site


def test_only_saved_source_links_match_and_each_asset_counts_once(library: Library) -> None:
    a = add(library, 10, "http://WWW.EXAMPLE.org.:8080/人物#动作")
    b = add(library, 11, "https://example.org/other?q=hands")
    add(library, 12, "https://art.example.org")
    add(library, 13, "https://example.org.invalid/")
    add(library, 14, "https://other.test/example.org")
    add(library, 15, "")
    add(library, 16, "画册 example.org")
    add(library, 17, "https://user@example.org")
    folders = FolderService(library)
    for name in ("人物", "速写"):
        folders.add_assets(folders.create(name).id, (a,))
    service = SourceService(library)
    assert service.counts() == {
        "example.org": 2, "art.example.org": 1, "example.org.invalid": 1, "other.test": 1,
    }
    page = service.list_assets(CARD)
    assert page.total == 2 and {item.id for item in page.items} == {a, b}
    assert service.list_assets("http://www.example.org/expressions") == page
    assert service.list_assets("https://unrelated.test").total == 0
    with pytest.raises(ValueError, match="网址"):
        service.list_assets("example.org")


def test_edits_trash_restore_and_library_isolation(library: Library) -> None:
    key = add(library, 20, CARD)
    other = LibraryService().create(library.root.parent / "其他.irislib")
    other_key = add(other, 21, CARD)
    sources = SourceService(library)
    metadata = MetadataService(library)
    trash = TrashService(library)
    assert sources.counts() == {"example.org": 1}
    assert sources.list_assets(CARD).items[0].id == key
    trash.move_to_trash([key])
    assert sources.counts() == {} and sources.list_assets(CARD).total == 0
    assert SourceService(other).list_assets(CARD).items[0].id == other_key
    trash.restore([key])
    assert sources.counts() == {"example.org": 1}
    assert sources.list_assets(CARD).items[0].id == key
    metadata.update([key], MetadataPatch(source_url="https://例子.测试/图片"))
    assert sources.counts() == {"xn--fsqu00a.xn--0zwm56d": 1}
    assert sources.list_assets(CARD).total == 0
    assert sources.list_assets("https://xn--fsqu00a.xn--0zwm56d/").items[0].id == key
    metadata.update([key], MetadataPatch(source_url=""))
    assert sources.counts() == {} and sources.list_assets("https://例子.测试").total == 0


def test_paging_matches_gallery_order_and_excludes_unpublished_assets(library: Library) -> None:
    for width in range(10, 15):
        add(library, width, CARD)
    assets = AssetService(library)
    path = library.root.parent / "pending.png"
    with Image.new("RGB", (30, 10), "teal") as image:
        image.save(path)
    assets.prepare_import(path)
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("UPDATE assets SET source_url = ? WHERE imported_at IS NULL", (CARD,))
        db.execute("UPDATE assets SET imported_at = ? WHERE width < 13", ("2020-01-01T00:00:00+00:00",))
    sources = SourceService(library)
    assert sources.counts() == {"example.org": 5}
    pages = [sources.list_assets(CARD, offset=i, limit=2) for i in (0, 2, 4, 6)]
    assert all(page.total == 5 and page.pending == 0 for page in pages)
    assert [len(page.items) for page in pages] == [2, 2, 1, 0]
    assert tuple(item for page in pages for item in page.items) == assets.list_assets().items
    for offset, limit in ((-1, 96), (2**63, 1), (0, 0), (0, 501), (False, 1)):
        with pytest.raises(ValueError, match="分页"):
            sources.list_assets(CARD, offset=offset, limit=limit)
