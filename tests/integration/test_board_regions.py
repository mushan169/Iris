"""A board region belongs to its placement, including after a move or a purge."""

import sqlite3
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetService, BackupService, Board, BoardItem, BoardService, ImageRegion, ImageService,
    ImportService, LibraryService, TrashService,
)

SLEEVE = ImageRegion(9, 3, 13, 7)
CORNER = ImageRegion(0, 0, 1, 1)


@pytest.fixture
def sample(tmp_path: Path) -> tuple[Library, Asset]:
    library = LibraryService().create(tmp_path / "参考图.irislib")
    path = tmp_path / "衣袖.png"
    with Image.new("RGBA", (13, 7), "blue") as upright:
        upright.paste("red", (9, 3, 13, 7))
        upright.putpixel((0, 0), (10, 20, 30, 128))
        exif = Image.Exif()
        exif[274] = 6
        with upright.transpose(Image.Transpose.ROTATE_90) as stored:
            stored.save(path, exif=exif)
    result = ImportService(library).import_file(path)
    assert result.operation is not None and result.status == "imported"
    return library, result.operation.asset


def draft(asset: Asset) -> Board:
    return Board(uuid4(), "细节", 0, (
        BoardItem(uuid4(), asset.id, 0, 0, 1, 0, 0),
        BoardItem(uuid4(), asset.id, -3, 4.5, 2, 30, 1, stretch_x=-1.5, region=SLEEVE),
        BoardItem(uuid4(), asset.id, 6, -4, 0.5, -17, 2, stretch_y=-2.5, region=CORNER),
    ))


def test_two_regions_and_original_reorder_move_and_restore(
    sample: tuple[Library, Asset], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    library, asset = sample
    expected = draft(asset)
    boards = BoardService(library)
    calls: list[UUID] = []
    original = ImageService.oriented_size

    def checked(service: ImageService, key: UUID) -> tuple[int, int]:
        calls.append(key)
        return original(service, key)

    monkeypatch.setattr(ImageService, "oriented_size", checked)
    first = boards.save(expected)
    assert first == replace(expected, revision=1)
    whole, sleeve, corner = first.items
    items = (replace(corner, x=10, z_order=0), sleeve, replace(whole, z_order=2))
    saved = boards.save(replace(first, items=items))
    assert saved == replace(first, items=items, revision=2)
    assert calls == [asset.id]
    moved = LibraryService().open(library.root.rename(tmp_path / "移库.irislib"))
    assert BoardService(moved).get(saved.id) == saved
    backup = BackupService()
    snapshot = backup.create(moved, tmp_path / "备份")
    assert snapshot.count == 1 and snapshot.schema_version == 14
    assert backup.verify(snapshot.root) == snapshot
    restored = LibraryService().open(backup.restore(snapshot.root, tmp_path / "恢复").root)
    boards = BoardService(restored)
    opened = boards.get(saved.id)
    assert opened == saved and AssetService(restored).list_assets().total == 1
    assert (restored.root / asset.image.relative_path).read_bytes() == (tmp_path / asset.image.name).read_bytes()
    images = ImageService(restored)
    with images.region(asset.id, opened.items[0].region) as patch:
        assert patch.size == (1, 1) and patch.getpixel((0, 0)) == (10, 20, 30, 128)
    with images.region(asset.id, opened.items[1].region) as patch:
        assert patch.size == (4, 4) and patch.getcolors() == [(16, (255, 0, 0, 255))]
    boards.delete(opened.id, revision=opened.revision, confirmed=True)
    with transaction(restored.root / "library.db", write=False) as db:
        assert not db.execute("SELECT 1 FROM board_regions").fetchall()
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_trash_restore_purge_keep_regions_and_do_not_reattach(sample: tuple[Library, Asset]) -> None:
    library, asset = sample
    boards, trash = BoardService(library), TrashService(library)
    board = boards.save(draft(asset))
    trash.move_to_trash([asset.id])
    trashed = boards.get(board.id)
    assert trashed.items == tuple(replace(item, status="trashed") for item in board.items)
    with pytest.raises(LibraryError):
        boards.save(board)
    saved = boards.save(replace(trashed, name="保留图块"))
    trash.restore([asset.id])
    assert boards.get(board.id) == replace(saved, items=board.items)
    trash.move_to_trash([asset.id])
    trash.delete_permanently([asset.id], confirmed=True)
    boards = BoardService(LibraryService().open(library.root))
    missing = boards.get(board.id)
    assert missing.items == tuple(replace(item, asset_id=None, status="missing") for item in board.items)
    fresh = ImportService(library).import_file(library.root.parent / asset.image.name)
    assert fresh.operation is not None and fresh.operation.asset.id != asset.id
    assert boards.get(board.id) == missing
    tile = missing.items[1]
    with pytest.raises(LibraryError):
        boards.save(replace(missing, items=(replace(tile, z_order=0, region=CORNER),)))
    single = boards.save(replace(missing, items=(replace(tile, x=5, z_order=0),)))
    assert boards.get(board.id) == single
    with transaction(library.root / "library.db", write=False) as db:
        assert db.execute("SELECT item_id FROM board_regions").fetchall() == [(str(tile.id),)]


def test_bounds_and_integrity_checked_before_inserting_new_region(sample: tuple[Library, Asset]) -> None:
    library, asset = sample
    boards = BoardService(library)
    request = draft(asset)
    # The stored 7 × 13 image is 13 × 7 upright. Only the latter bounds are valid.
    for invalid in ((0, 0, 1, 1), ImageRegion(1, 5, 3, 8), ImageRegion(0, 0, 2**63, 1)):
        with pytest.raises(LibraryError):
            boards.save(replace(request, items=(replace(request.items[0], region=invalid),)))
    path = library.root / asset.image.relative_path
    path.write_bytes(b"?" * asset.image.byte_size)
    with pytest.raises(LibraryError):
        boards.save(request)
    assert not boards.list_boards()


def test_immutable_selection_and_atomic_snapshot_failure(sample: tuple[Library, Asset]) -> None:
    library, asset = sample
    boards = BoardService(library)
    saved = boards.save(draft(asset))
    whole, sleeve, corner = saved.items
    for changed in (replace(whole, region=CORNER), replace(sleeve, region=CORNER), replace(sleeve, region=None)):
        with pytest.raises(LibraryError, match="选区"):
            boards.save(replace(saved, items=(replace(changed, z_order=0),)))
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("""
            CREATE TRIGGER reject_corner BEFORE INSERT ON board_regions WHEN NEW.left_px = 0
            BEGIN SELECT RAISE(ABORT, 'injected failure'); END
        """)
    with pytest.raises(LibraryError):
        boards.save(replace(saved, name="改名", items=(whole, replace(sleeve, x=45), corner)))
    assert boards.get(saved.id) == saved


def test_storage_constraints_and_reject_corrupt_bounds_on_open(sample: tuple[Library, Asset]) -> None:
    library, asset = sample
    saved = BoardService(library).save(draft(asset))
    key = str(saved.items[0].id)
    path = library.root / "library.db"
    with transaction(path, write=True) as db:
        for values in (
            (key, -1, 0, 1, 1), (key, 1, 0, 1, 1), (key, 0, 1, 1, 1), (key, 0, None, 1, 1),
            (key, 0.5, 0, 1, 1), (key, 0, 0, 1, 2**31), (str(uuid4()), 0, 0, 1, 1),
            (str(saved.items[1].id), 0, 0, 1, 1),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("INSERT INTO board_regions VALUES (?, ?, ?, ?, ?)", values)
        db.execute("UPDATE board_regions SET right_px = 14")
    before = path.read_bytes()
    with pytest.raises(LibraryError, match="选区"):
        LibraryService().open(library.root)
    assert path.read_bytes() == before


def test_empty_region_table_still_requires_delete_cascade(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "空库.irislib")
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("DROP TABLE board_regions")
        db.execute("""
            CREATE TABLE board_regions (
                item_id TEXT PRIMARY KEY NOT NULL REFERENCES board_items(id),
                left_px INTEGER NOT NULL, top_px INTEGER NOT NULL,
                right_px INTEGER NOT NULL, bottom_px INTEGER NOT NULL
            )
        """)
    with pytest.raises(LibraryError, match="删除保护"):
        LibraryService().open(library.root)


def test_crops_resize_after_clipping_and_never_replace_whole_image_cache(tmp_path: Path) -> None:
    library = LibraryService().create(tmp_path / "局部预览")
    source = tmp_path / "分色.png"
    region = ImageRegion(17, 11, 1041, 267)
    with Image.new("RGBA", (1080, 310), "red") as image:
        image.paste((0, 0, 255, 128), region.box_for(image.size))
        image.save(source)
    result = ImportService(library).import_file(source)
    assert result.operation is not None
    key = result.operation.asset.id
    service = ImageService(library)
    whole = service.thumbnail(key, "medium")
    cache = library.root / "thumbnails"
    before = {file: file.read_bytes() for file in cache.rglob("*.png")}
    assert len(before) == 1
    for size, edge in (("small", 256), ("medium", 512)):
        crop = service.region_thumbnail(key, region, size)
        assert (crop.width, crop.height) == (edge, edge // 4)
        assert crop.rgba == bytes((0, 0, 255, 128)) * (crop.width * crop.height)
    assert {file: file.read_bytes() for file in cache.rglob("*.png")} == before
    assert service.thumbnail(key, "medium") == whole
