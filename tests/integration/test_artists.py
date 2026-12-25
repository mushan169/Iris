"""Artist profiles belong to a desktop user and link only to explicitly chosen local IDs."""

import json
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage import resource_links as storage
from iris.services import (
    AssetService, ImportService, LibraryService, NewPalette, SavedPaletteService, TrashService,
)
from iris.services.artists import Artist, ArtistService, linked_works
from iris.services.resource_links import LinkService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "画集.irislib")


def _work(library: Library, width: int = 8) -> UUID:
    path = library.root.parent / f"风景-{width}.png"
    with Image.new("RGB", (width, 8), "teal") as image:
        image.save(path)
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation
    return result.operation.asset.id


def test_multiple_pages_and_names_do_not_identify_an_artist(tmp_path: Path, library: Library) -> None:
    path = tmp_path / "用户" / "artists.json"
    service = ArtistService(path)
    assert service.load(library) == () and not path.exists()
    first = Artist(uuid4(), "海风", ("https://example.org/a", "https://other.test/海风"), "海边\n光影")
    second = Artist(uuid4(), first.name, ("https://example.org/b",))
    assert service.save(library, first, new=True) == (first,)
    assert service.save(library, second, new=True) == (first, second)
    updated = replace(first, urls=first.urls + ("https://example.org/a?type=sketch",))
    assert service.save(library, updated, new=False) == (updated, second)
    with pytest.raises(LibraryError, match="已存在"):
        service.save(library, first, new=True)
    with pytest.raises(LibraryError, match="不在收藏"):
        service.save(library, replace(first, id=uuid4()), new=False)
    with pytest.raises(LibraryError, match="确认"):
        service.remove(library, first.id)
    assert ArtistService(path).load(library) == (updated, second)
    assert service.remove(library, first.id, confirmed=True) == (second,)
    assert ArtistService(path).load(library) == (second,)


def test_only_current_library_associations_are_visible_and_editable(tmp_path: Path, library: Library) -> None:
    other = LibraryService().create(tmp_path / "其他.irislib")
    a, b = _work(library), _work(other)
    red = SavedPaletteService(library).create_palette(NewPalette("山")).current
    blue = SavedPaletteService(other).create_palette(NewPalette("山")).current
    assert red and blue
    shared = Artist(uuid4(), "临山", ("https://example.org/lin",))
    left = replace(shared, asset_ids=(a,), palette_ids=(red.id,))
    right = replace(shared, asset_ids=(b,), palette_ids=(blue.id,), note="两地写生")
    path = tmp_path / "artists.json"
    service = ArtistService(path)
    service.save(library, left, new=True)
    raw = json.loads(path.read_bytes())
    assert raw["artists"][0]["libraries"] == {
        str(library.id): {"asset_ids": [str(a)], "palette_ids": [str(red.id)]}
    }
    assert service.load(other) == (shared,)
    with pytest.raises(LibraryError, match="作品"):
        service.save(other, left, new=False)
    with pytest.raises(LibraryError, match="调色盘"):
        service.save(other, replace(right, palette_ids=(red.id,)), new=False)
    assert service.save(other, right, new=False) == (right,)
    reopened = ArtistService(path)
    assert reopened.load(library) == (replace(left, note=right.note),)
    assert library.root.name not in path.read_text(encoding="utf-8")
    reopened.save(library, replace(shared, note=right.note), new=False)
    assert reopened.load(other) == (right,)
    assert reopened.remove(library, shared.id, confirmed=True) == ()
    assert ArtistService(path).load(other) == ()
    for current, key, palette in ((library, a, red), (other, b, blue)):
        assert AssetService(current).get_asset(key)
        assert SavedPaletteService(current).catalog().current == palette


def test_restore_missing_refs_and_explicit_unlink_in_memory(library: Library) -> None:
    service = ArtistService(None)
    trash = TrashService(library)
    palettes = SavedPaletteService(library)
    palette = palettes.create_palette(NewPalette("夕照")).current
    assert palette
    asset = _work(library)
    linked = Artist(uuid4(), "画师", asset_ids=(asset,), palette_ids=(palette.id,))
    service.save(library, linked, new=True)
    trash.move_to_trash([asset])
    assert linked_works(library, linked.asset_ids).total == 0
    with pytest.raises(LibraryError, match="作品"):
        service.save(library, replace(linked, id=uuid4()), new=True)
    palettes.delete_palette(palette, confirmed=True)
    updated = replace(linked, note="等待恢复")
    assert service.save(library, updated, new=False) == (updated,)
    trash.restore([asset])
    assert linked_works(library, linked.asset_ids).items[0].id == asset
    trash.move_to_trash([asset])
    trash.delete_permanently([asset], confirmed=True)
    assert _work(library) != asset and linked_works(library, linked.asset_ids).total == 0
    assert service.load(library) == (updated,)
    service.save(library, replace(updated, asset_ids=(), palette_ids=()), new=False)
    with pytest.raises(LibraryError, match="作品"):
        service.save(library, linked, new=False)
    with pytest.raises(LibraryError, match="调色盘"):
        service.save(library, replace(linked, asset_ids=()), new=False)


def test_linked_works_uses_ordered_batches_and_skips_pending(library: Library) -> None:
    a, b = _work(library, 15), _work(library, 9)
    image_path = library.root.parent / "pending.png"
    with Image.new("RGB", (100, 30)) as image:
        image.save(image_path)
    pending = AssetService(library).prepare_import(image_path).operation.asset.id
    ids = (b, *(uuid4() for _ in range(499)), pending, a)
    page = linked_works(library, ids)
    assert page.total == 2 and tuple(item.id for item in page.items) == (b, a)
    with pytest.raises(LibraryError, match="作品"):
        ArtistService(None).save(library, Artist(uuid4(), "画师", asset_ids=(pending,)), new=True)


def test_invalid_edits_never_write_an_artist_file(tmp_path: Path, library: Library) -> None:
    path = tmp_path / "artists.json"
    service = ArtistService(path)
    draft = Artist(uuid4(), "松")
    key = uuid4()
    for artist in (
        replace(draft, name="  "), replace(draft, name="a" * 121),
        replace(draft, note="a" * 2001), replace(draft, note="a\x00"),
        replace(draft, urls=("https://user:secret@example.org",)),
        replace(draft, urls=("file:///C:/private",)), replace(draft, urls=("bad",)),
        replace(draft, urls=("https://EXAMPLE.ORG", "https://example.org/")),
        replace(draft, asset_ids=(key, key)), replace(draft, palette_ids=(key, key)),
    ):
        with pytest.raises(LibraryError):
            service.save(library, artist, new=True)
    assert not path.exists()


def test_load_refuses_malformed_data_even_in_other_libraries(tmp_path: Path, library: Library) -> None:
    path = tmp_path / "artists.json"
    service = ArtistService(path)
    artist = Artist(uuid4(), "南", asset_ids=(_work(library),))
    service.save(library, artist, new=True)
    data = json.loads(path.read_bytes())
    other = LibraryService().create(tmp_path / "其他.irislib")
    profile = data["artists"][0]
    bad = dict(profile, libraries={str(library.id): {"asset_ids": [None], "palette_ids": []}})
    for invalid in (
        dict(data, version=True), dict(data, format="iris.resource-links"),
        dict(data, artists=[profile, profile]), dict(data, artists=[bad]),
        dict(data, artists=[dict(profile, urls=["file:///home/example"])]),
    ):
        raw = json.dumps(invalid).encode()
        path.write_bytes(raw)
        with pytest.raises(LibraryError):
            service.load(other)
        with pytest.raises(LibraryError):
            service.save(other, Artist(uuid4(), "北"), new=True)
        assert path.read_bytes() == raw


def test_concurrent_change_and_rejected_replace_keep_newer_data(
    tmp_path: Path, library: Library, monkeypatch,
) -> None:
    path = tmp_path / "artists.json"
    left, right = ArtistService(path), ArtistService(path)
    first = Artist(uuid4(), "青")
    left.save(library, first, new=True)
    right.load(library)
    updated = replace(first, note="新备注")
    left.save(library, updated, new=False)
    before = path.read_bytes()
    with pytest.raises(LibraryError, match="刷新"):
        right.remove(library, first.id, confirmed=True)
    assert right.load(library) == (updated,)

    def refuse(*args) -> None:
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "replace", refuse)
        with pytest.raises(LibraryError, match="保存失败"):
            right.remove(library, first.id, confirmed=True)
    assert path.read_bytes() == before and not list(tmp_path.glob("*.tmp"))
    added = Artist(uuid4(), "绿")
    assert right.save(library, added, new=True) == (updated, added)


def test_failed_refresh_keeps_original_write_guard(tmp_path: Path, library: Library) -> None:
    path = tmp_path / "artists.json"
    service = ArtistService(path)
    first = Artist(uuid4(), "海风")
    service.save(library, first, new=True)
    newer = replace(first, note="另一个窗口")
    ArtistService(path).save(library, newer, new=False)
    restored = path.read_bytes()
    path.write_bytes(b"invalid")
    with pytest.raises(LibraryError):
        service.load(library)
    path.write_bytes(restored)
    with pytest.raises(LibraryError, match="刷新"):
        service.save(library, replace(first, note="草稿"), new=False)
    assert service.load(library) == (newer,)


def test_profile_is_outside_libraries_and_website_export(tmp_path: Path, library: Library) -> None:
    path = tmp_path / "artists.json"
    links = LinkService(tmp_path / "resources.json")
    with pytest.raises(LibraryError, match="画师资料"):
        links.export_file(path)
    assert not path.exists()
    artist = Artist(uuid4(), "北岸", note="私人记录")
    with pytest.raises(LibraryError, match="素材库"):
        ArtistService(library.root / "artists.json").save(library, artist, new=True)
    ArtistService(path).save(library, artist, new=True)
    exported = tmp_path / "站点.json"
    links.export_file(exported)
    assert artist.note not in exported.read_text(encoding="utf-8")
    with pytest.raises(LibraryError):
        links.preview(path)
