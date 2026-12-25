import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetQuery, AssetService, FolderService, ImportService, LibraryService, MetadataPatch,
    MetadataService, TrashService,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    library = LibraryService().create(tmp_path / "参考.irislib")
    source = tmp_path / "source"
    source.mkdir()
    for i in range(3):
        Image.new("RGB", (i + 10, 24), "teal").save(source / f"{i}.png")
    ImportService(library).import_paths(source)
    return library


@pytest.fixture
def ids(library: Library) -> tuple[UUID, ...]:
    assets = AssetService(library).list_assets(order="name")
    assert assets.total == 3
    return tuple(asset.id for asset in assets.items)


def test_same_display_name_keeps_each_original_and_its_own_metadata(
    library: Library, ids: tuple[UUID, ...], tmp_path: Path,
) -> None:
    assets = AssetService(library)
    before = assets.get_assets(ids[:2])
    name = "@sspqdn ててて.png"
    MetadataService(library).update(ids[:1], MetadataPatch(note="第一张"))
    for asset in before:
        assets.rename(asset.id, name)

    reopened = LibraryService().open(library.root)
    matches = AssetService(reopened).list_assets(query=AssetQuery(field="name", text=name))
    assert {item.id for item in matches.items} == set(ids[:2])
    for asset in before:
        saved = AssetService(reopened).get_asset(asset.id)
        assert saved == replace(asset, image=replace(asset.image, name=name))
        source = tmp_path / "source" / asset.image.name
        assert (reopened.root / asset.image.relative_path).read_bytes() == source.read_bytes()
    assert MetadataService(reopened).summary(ids[0]).note == "第一张"
    assert MetadataService(reopened).summary(ids[1]).note == ""


def test_display_name_rejects_paths_and_unavailable_assets(
    library: Library, ids: tuple[UUID, ...], tmp_path: Path,
) -> None:
    assets = AssetService(library)
    for invalid in ("   ", "../other.png", r"C:\other.png", "a\nb.png"):
        with pytest.raises(LibraryError):
            assets.rename(ids[0], invalid)
    assert assets.get_asset(ids[0]).image.name == "0.png"

    source = tmp_path / "pending.png"
    Image.new("RGB", (36, 48)).save(source)
    pending = assets.prepare_import(source).operation
    TrashService(library).move_to_trash([ids[0]])
    for key in (ids[0], pending.asset.id, uuid4()):
        with pytest.raises(LibraryError):
            assets.rename(key, "改名.png")
    assert assets.get_asset(ids[0], trashed=True).image.name == "0.png"


def test_user_fields_survive_duplicate_import_reopen_and_move(
    library: Library, ids: tuple[UUID, ...], tmp_path: Path
) -> None:
    service = MetadataService(library)
    folders = FolderService(library)
    folder = folders.create("暖光")
    folders.add_assets(folder.id, ids)
    original = AssetService(library).list_assets(folder_id=folder.id, order="name")
    source = tmp_path / "source" / "0.png"
    before = source.read_bytes()
    patch = MetadataPatch(
        rating=5, author="O'Neil", source_url="https://example.invalid/原稿?a=1&b=2",
        note="  逆光\n  反光面 <i> & '细节'  ", add_tags=(" 夕阳 ", "Sky", "sky", "É", "E\u0301"),
    )
    assert service.update([ids[0], ids[0]], patch) == 1
    assert ImportService(library).import_file(source).status == "duplicate"
    moved = LibraryService().open(library.root.rename(tmp_path / "移库"))
    saved = MetadataService(moved).read([ids[0]])
    assert (saved.rating, saved.note, saved.author, saved.source_url) == (
        5, patch.note, patch.author, patch.source_url
    )
    assert set(saved.tags) == {"Sky", "夕阳", "É"} and len(saved.tag_usage) == 3
    assert AssetService(moved).list_assets(folder_id=folder.id, order="name") == original
    assert before == source.read_bytes() == (moved.root / original.items[0].image.relative_path).read_bytes()
    with transaction(moved.root / "library.db", write=False) as db:
        assert db.execute("SELECT DISTINCT source FROM asset_tags").fetchall() == [("manual",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_mixed_fields_and_partial_tags_are_preserved_until_explicitly_changed(
    library: Library, ids: tuple[UUID, ...]
) -> None:
    service = MetadataService(library)
    service.update(ids[:1], MetadataPatch(rating=1, author="甲", note="注", add_tags=("暖色", "A")))
    service.update(ids[1:2], MetadataPatch(rating=3, author="乙", add_tags=("冷色", "a")))
    batch = service.read([ids[0], ids[1], ids[1]])
    assert batch.asset_ids == ids[:2] and batch.tags == ("A",)
    assert batch.author is batch.rating is batch.note is None
    assert batch.source_url == ""
    assert {tag.name: tag.count for tag in batch.tag_usage} == {"A": 2, "暖色": 1, "冷色": 1}

    change = MetadataPatch(source_url="纸质画册", add_tags=("共用",), remove_tags=("a", "不存在"))
    for _ in range(2):
        assert service.update(ids[:2], change) == 2
    a, b, untouched = [service.read([key]) for key in ids]
    assert (a.author, a.rating, a.note, set(a.tags)) == ("甲", 1, "注", {"暖色", "共用"})
    assert (b.author, b.rating, b.note, set(b.tags)) == ("乙", 3, "", {"冷色", "共用"})
    assert a.source_url == b.source_url == "纸质画册"
    assert not untouched.tags and not untouched.author and not untouched.source_url
    assert "不存在" not in {tag.name for tag in a.tag_usage}

    service.update(ids, MetadataPatch(rating=0, author="", note="", source_url=""))
    cleared = service.read(ids)
    assert cleared.rating == 0 and cleared.author == cleared.note == cleared.source_url == ""
    assert service.read(ids[:2]).tags == ("共用",)


@pytest.mark.parametrize("rating", [-1, 6, 3.5, True, "2"])
def test_rating_requires_integer_between_zero_and_five(
    library: Library, ids: tuple[UUID, ...], rating: object
) -> None:
    service = MetadataService(library)
    with pytest.raises(LibraryError, match="评分"):
        service.update(ids, MetadataPatch(rating=rating, author="不会写入"))
    assert service.read(ids).author == ""
    with transaction(library.root / "library.db", write=True) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE assets SET rating = ?", (5.5,))


@pytest.mark.parametrize("patch", [
    MetadataPatch(add_tags=(" ",)), MetadataPatch(add_tags="sky"),
    MetadataPatch(add_tags=("Sky",), remove_tags=(" sky ",)),
    MetadataPatch(add_tags=("a\tb",)), MetadataPatch(note="a\0b"),
    MetadataPatch(author="x\ny"), MetadataPatch(source_url=3),
])
def test_invalid_input_fails_before_any_write(
    library: Library, ids: tuple[UUID, ...], patch: MetadataPatch
) -> None:
    service = MetadataService(library)
    with pytest.raises(LibraryError):
        service.update(ids, patch)
    assert service.read(ids).tag_usage == ()


def test_missing_pending_and_failed_assets_cannot_be_edited(
    library: Library, ids: tuple[UUID, ...], tmp_path: Path
) -> None:
    source = tmp_path / "pending.png"
    Image.new("RGB", (36, 48)).save(source)
    assets = AssetService(library)
    pending = assets.prepare_import(source).operation
    service = MetadataService(library)
    for group in [(), (*ids, uuid4()), (*ids, pending.asset.id)]:
        with pytest.raises(LibraryError):
            service.read(group)
        with pytest.raises(LibraryError):
            service.update(group, MetadataPatch(rating=2, add_tags=("不应保留",)))
    assets.fail_import(pending.id, "copy_failed")
    with pytest.raises(LibraryError):
        service.update([pending.asset.id], MetadataPatch(rating=5))
    assert service.read(ids).rating == 0 and service.read(ids).tag_usage == ()


def test_database_error_rolls_back_fields_and_tag_catalog(
    library: Library, ids: tuple[UUID, ...]
) -> None:
    service = MetadataService(library)
    service.update(ids, MetadataPatch(note="原备注", add_tags=("原标签",)))
    before = service.read(ids)
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("""
            CREATE TRIGGER reject_removal BEFORE DELETE ON asset_tags
            BEGIN SELECT RAISE(ABORT, 'simulated failure'); END
        """)
    with pytest.raises(LibraryError):
        service.update(ids, MetadataPatch(
            note="新备注", rating=2, add_tags=("新标签",), remove_tags=("原标签",)
        ))
    assert service.read(ids) == before


def test_concurrent_edits_preserve_disjoint_fields_and_share_tags(
    library: Library, ids: tuple[UUID, ...]
) -> None:
    service = MetadataService(library)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [
            pool.submit(service.update, ids, MetadataPatch(rating=4, add_tags=("A", "光"))),
            pool.submit(service.update, ids, MetadataPatch(author="甲", add_tags=("a", "影"))),
        ]
        assert all(job.result() == 3 for job in jobs)
    saved = service.read(ids)
    assert saved.rating == 4 and saved.author == "甲"
    assert {name.casefold() for name in saved.tags} == {"a", "光", "影"}
    assert len(saved.tag_usage) == 3
