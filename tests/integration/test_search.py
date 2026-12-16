from pathlib import Path

import pytest
from PIL import Image

from iris.domain.library import Library
from iris.services import (
    AssetQuery, AssetService, FolderService, ImportService, LibraryService, MetadataPatch,
    MetadataService,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    library = LibraryService().create(tmp_path / "素材库")
    sample = [
        ("夜景_%01.png", (40, 20), 5, "李明", "窗边\n逆光", ("室内光影", "光影练习")),
        ("习作02.png", (40, 20), 4, "ÉTUDES", "微光", ("光影", "Warm")),
        ("习作03.jpg", (20, 40), 4, "李明", "侧光", ("光影",)),
        ("习作04.bmp", (36, 36), 0, "", "", ()),
    ]
    keys = []
    for i, (name, size, rating, author, note, tags) in enumerate(sample):
        source = tmp_path / name
        Image.new("RGB", size, (40, 20, i * 40)).save(source)
        asset = ImportService(library).import_file(source).operation.asset
        keys.append(asset.id)
        MetadataService(library).update([asset.id], MetadataPatch(
            rating=rating, author=author, note=note, add_tags=tags,
            source_url="https://example.invalid/原稿?q=画集" if i == 2 else "",
        ))
    folders = FolderService(library)
    folders.add_assets(folders.create("参考").id, keys[:2])
    return library


def test_literal_unicode_phrase_and_scope(library: Library) -> None:
    assets = AssetService(library)
    for text, field, total in [
        ("习作", "name", 3), (" 光影 ", "tag", 3), ("光", "all", 3),
        ("李", "author", 2), ("李", "note", 0), ("窗边\n逆", "note", 1),
        ("E\u0301tudes", "author", 1), ("WARM", "all", 1), ("原稿", "all", 1),
        ("画集", "source_url", 1), ("画集", "tag", 0), ("   ", "all", 4),
        ("%", "all", 1), ("_", "all", 1), ("' OR 1=1 --", "all", 0),
    ]:
        page = assets.list_assets(query=AssetQuery(text=text, field=field))
        assert page.total == len(page.items) == len({a.id for a in page.items}) == total, text
    assert assets.list_assets().total == 4


def test_intersect_filters_direct_folder_exact_tag_and_unrated(library: Library) -> None:
    service = AssetService(library)
    folder, = FolderService(library).list_folders()
    page = service.list_assets(
        query=AssetQuery(text="光", field="note", rating=4, tag="光影",
                         orientation="landscape", format="PNG"),
        folder_id=folder.id,
    )
    assert page.total == 1 and page.items[0].image.name == "习作02.png"
    assert service.list_assets(query=AssetQuery(tag="光影")).total == 2
    assert service.list_assets(query=AssetQuery(tag="warm")).total == 1
    assert service.list_assets(query=AssetQuery(tag="光")).total == 0
    assert service.list_assets(query=AssetQuery(rating=0, orientation="square")).total == 1
    assert not service.list_assets(query=AssetQuery(orientation="portrait"), folder_id=folder.id).items
    assert service.list_assets(query=AssetQuery(orientation="portrait", format="JPEG")).total == 1
    assert MetadataService(library).list_tags() == ("Warm", "光影", "光影练习", "室内光影")


def test_sort_and_pages_stable_on_ties_and_hidden_imports(library: Library, tmp_path: Path) -> None:
    service = AssetService(library)
    for i in range(2):
        path = tmp_path / f"隐藏{i}.png"
        Image.new("RGB", (32, 32 + i)).save(path)
        job = service.prepare_import(path).operation
        if i:
            service.fail_import(job.id, "copy_failed")
    assert service.list_assets(query=AssetQuery(text="隐藏")).total == 0
    assert service.list_assets(query=AssetQuery(rating=0)).total == 1
    query = AssetQuery(text="光")
    for order in ("newest", "oldest", "name", "size", "rating"):
        expected = service.list_assets(query=query, order=order)
        pages = [service.list_assets(query=query, order=order, offset=i, limit=1) for i in range(4)]
        assert all(page.total == 3 for page in pages)
        assert tuple(a for page in pages for a in page.items) == expected.items
        assert not pages[-1].items
        if order == "rating":
            first, a, b = expected.items
            assert first.image.name == "夜景_%01.png" and str(a.id) < str(b.id)


def test_bad_filter_values_rejected() -> None:
    for filters in [
        {"field": "a.name; --"}, {"format": "jpeg"}, {"orientation": ">"}, {"text": "\0"},
        {"rating": True}, {"rating": -1}, {"rating": 6}, {"tag": " "},
    ]:
        with pytest.raises(ValueError):
            AssetQuery(**filters)
