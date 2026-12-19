"""Reference layouts are user data, including positions of deleted originals."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.library import transaction
from iris.infrastructure.database.trash import SQLiteTrashRepository
from iris.services import AssetService, ImportService, LibraryService, TrashService
from iris.services.boards import MAX_BOARD_ITEMS, Board, BoardItem, BoardService, BoardSummary


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "绘画参考.irislib")


def _asset(library: Library, name: str = "落日.png", color: str = "orange") -> Asset:
    path = library.root.parent / name
    with Image.new("RGB", (47, 31), color) as image:
        image.save(path)
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation is not None
    return result.operation.asset


def _board(*ids: UUID, name: str = "光影 / 参考") -> Board:
    return Board(uuid4(), name, 0, tuple(
        BoardItem(uuid4(), key, 33.25 * i, -20.5, 1.25, -45, i) for i, key in enumerate(ids)
    ))


def test_layout_round_trip_swap_repeat_asset_move_and_delete(library: Library) -> None:
    first, second = _asset(library), _asset(library, "远山.png", "teal")
    service = BoardService(library)
    initial = _board(first.id, second.id, first.id)
    saved = service.save(initial)
    assert saved == replace(initial, revision=1)
    a, b, c = saved.items
    a = replace(a, x=-81.75, y=101.75, scale=0.05, rotation=315, z_order=1, stretch_x=-20, stretch_y=0.05)
    b = replace(b, z_order=0, stretch_x=1.6, stretch_y=-0.75)
    updated = service.save(replace(saved, name="  A'B  ", items=(a, c, b)))
    assert updated == Board(initial.id, "A'B", 2, (b, a, c))
    moved = LibraryService().open(library.root.rename(library.root.with_name("移到新位置")))
    reopened = BoardService(moved)
    assert reopened.list_boards() == (BoardSummary(updated.id, "A'B", 2, 3),)
    assert reopened.get(updated.id) == updated
    with pytest.raises(LibraryError, match="确认"):
        reopened.delete(updated.id, revision=2)
    with pytest.raises(LibraryError):
        reopened.delete(updated.id, revision=2, confirmed=1)
    reopened.delete(updated.id, revision=2, confirmed=True)
    assert not reopened.list_boards()
    with transaction(moved.root / "library.db", write=False) as db:
        assert db.execute("SELECT count(*) FROM board_items").fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    for asset in (first, second):
        assert AssetService(moved).get_asset(asset.id) == asset
        source = moved.root.parent / asset.image.name
        assert (moved.root / asset.image.relative_path).read_bytes() == source.read_bytes()


def test_unique_names_and_empty_board(library: Library) -> None:
    service = BoardService(library)
    board = service.save(_board(name="  e\u0301tude  "))
    assert board.name == "étude" and not board.items
    for name in ("  ", "名字\n", "\x00题", "ÉTUDE"):
        with pytest.raises(LibraryError):
            service.save(_board(name=name))
    other = service.save(_board(name="另一块"))
    with pytest.raises(LibraryError, match="同名"):
        service.save(replace(other, name=" ÉTUDE "))
    assert service.get(other.id) == other
    assert len(service.list_boards()) == 2


def test_exactly_one_edit_can_commit_from_same_revision(library: Library) -> None:
    service = BoardService(library)
    draft = _board(_asset(library).id)
    original = service.save(draft)

    def edit(i: int) -> Board | None:
        try:
            return service.save(replace(original, items=(replace(original.items[0], x=i),)))
        except LibraryError as exc:
            assert "重新打开" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        winner, = [result for result in pool.map(edit, range(1, 5)) if result is not None]
    assert winner.revision == 2 and service.get(original.id) == winner
    with pytest.raises(LibraryError):
        service.delete(original.id, revision=1, confirmed=True)
    with pytest.raises(LibraryError):
        service.save(replace(draft, name="重复标识"))
    service.delete(original.id, revision=2, confirmed=True)
    with pytest.raises(LibraryError):
        service.save(winner)
    with pytest.raises(LibraryError):
        service.get(original.id)


def test_trash_restore_purge_and_reimport_keep_exact_placeholders(library: Library) -> None:
    asset = _asset(library)
    service, trash = BoardService(library), TrashService(library)
    board = service.save(_board(asset.id, asset.id))
    other = service.save(_board(asset.id, name="另一块"))
    trash.move_to_trash([asset.id])
    with pytest.raises(LibraryError):
        service.save(board)
    hidden = service.get(board.id)
    assert hidden.items == tuple(replace(p, status="trashed") for p in board.items)
    flipped = replace(hidden.items[1], rotation=90, stretch_x=-1.75, stretch_y=0.8)
    moved = service.save(replace(hidden, items=(hidden.items[0], flipped)))
    trash.restore([asset.id])
    restored = service.get(board.id)
    assert restored.items == tuple(replace(p, status="active") for p in moved.items)
    with pytest.raises(LibraryError):
        service.save(moved)

    trash.move_to_trash([asset.id])
    trash.delete_permanently([asset.id], confirmed=True)
    service = BoardService(LibraryService().open(library.root))
    with pytest.raises(LibraryError):
        service.save(moved)
    missing = service.get(board.id)
    assert missing.items == tuple(replace(p, asset_id=None, status="missing") for p in moved.items)
    assert service.get(other.id).items[0].status == "missing"
    assert sum(b.count for b in service.list_boards()) == 3
    fresh = _asset(library)
    assert fresh.id != asset.id and service.get(board.id) == missing
    with pytest.raises(LibraryError):
        service.save(replace(missing, items=(replace(missing.items[0], asset_id=fresh.id, status="active"),)))
    one = service.save(replace(missing, items=(replace(missing.items[0], x=100.25),)))
    assert service.get(board.id) == one
    empty = service.save(replace(one, items=()))
    assert service.get(empty.id) == empty


@pytest.mark.parametrize("unlink", [False, True])
def test_interrupted_purge_updates_references_on_recovery(library: Library, unlink: bool) -> None:
    asset = _asset(library)
    board = BoardService(library).save(_board(asset.id))
    TrashService(library).move_to_trash([asset.id])
    repository = SQLiteTrashRepository(library)
    trashed, = repository.trashed_assets((asset.id,))
    repository.record_purge(trashed)
    if unlink:
        (library.root / asset.image.relative_path).unlink()
    reopened = LibraryService().open(library.root)
    expected = replace(board.items[0], asset_id=None, status="missing") if unlink else replace(
        board.items[0], status="trashed"
    )
    assert BoardService(reopened).get(board.id).items == (expected,)
    assert not repository.pending_purges()


def test_no_cross_board_or_invalid_asset_references(library: Library) -> None:
    asset = _asset(library)
    service = BoardService(library)
    board = service.save(_board(asset.id))
    pending = library.root.parent / "未完成.png"
    with Image.new("RGB", (15, 10)) as image:
        image.save(pending)
    unpublished = AssetService(library).prepare_import(pending).operation.asset
    with pytest.raises(LibraryError):
        service.save(replace(board, id=uuid4(), revision=0, name="复制图项标识"))
    assert service.get(board.id) == board
    TrashService(library).move_to_trash([asset.id])
    draft = _board(asset.id, name="新板")
    placement = draft.items[0]
    for invalid in (
        placement, replace(placement, status="trashed"), replace(placement, asset_id=None, status="missing"),
        replace(placement, asset_id=uuid4()), replace(placement, asset_id=unpublished.id),
    ):
        with pytest.raises(LibraryError):
            service.save(replace(draft, items=(invalid,)))
    assert [entry.id for entry in service.list_boards()] == [board.id]


def test_placement_constraints_and_limits(library: Library) -> None:
    service = BoardService(library)
    asset = _asset(library)
    board = _board(asset.id)
    item = board.items[0]
    for changes in (
        {"x": float("nan")}, {"y": float("inf")}, {"rotation": True}, {"rotation": -361},
        {"scale": 0}, {"scale": 20.5}, {"x": -1_000_001}, {"z_order": 1}, {"z_order": False},
        {"stretch_x": True}, {"stretch_x": float("nan")}, {"stretch_x": -20.01}, {"stretch_x": 0},
        {"stretch_y": "1"}, {"stretch_y": float("-inf")}, {"stretch_y": -0.049}, {"stretch_y": 20.01},
        {"status": "missing"}, {"status": "hidden"}, {"asset_id": None},
    ):
        with pytest.raises(LibraryError):
            service.save(replace(board, items=(replace(item, **changes),)))
    with pytest.raises(LibraryError):
        service.save(replace(board, items=(item, replace(item, z_order=1))))
    with pytest.raises(LibraryError):
        service.save(replace(board, items=(item, replace(item, id=uuid4()))))
    many = _board(*([asset.id] * (MAX_BOARD_ITEMS + 1)))
    with pytest.raises(LibraryError):
        service.save(many)
    assert not service.list_boards()
    full = service.save(replace(many, items=many.items[:MAX_BOARD_ITEMS]))
    assert BoardService(LibraryService().open(library.root)).get(full.id) == full


def test_stretch_constraints_in_database(library: Library) -> None:
    BoardService(library).save(_board(_asset(library).id))
    with transaction(library.root / "library.db", write=True) as db:
        for axis in ("stretch_x", "stretch_y"):
            for invalid in (0, -0.01, 20.1, -21, None, "1x", float("nan"), float("inf")):
                with pytest.raises(sqlite3.IntegrityError):
                    db.execute(f"UPDATE board_items SET {axis} = ?", (invalid,))


def test_failure_replacing_layout_rolls_back_name_revision_and_items(library: Library) -> None:
    asset = _asset(library)
    service = BoardService(library)
    original = service.save(_board(asset.id))
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("""
            CREATE TRIGGER fail_second BEFORE INSERT ON board_items WHEN NEW.z_order = 1
            BEGIN SELECT RAISE(ABORT, 'injected failure'); END
        """)
    updated = replace(original, name="新名字", items=_board(asset.id, asset.id).items)
    with pytest.raises(LibraryError):
        service.save(updated)
    assert service.get(original.id) == original
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("DROP TRIGGER fail_second")
    assert service.save(updated) == replace(updated, revision=2)


@pytest.mark.parametrize("damage", [
    "UPDATE boards SET name_key = 'wrong'",
    "UPDATE board_items SET z_order = 2",
    "UPDATE board_items SET id = 'not-a-uuid'",
])
def test_invalid_user_layout_blocks_open_without_repair(library: Library, damage: str) -> None:
    BoardService(library).save(_board(_asset(library).id))
    path = library.root / "library.db"
    with transaction(path, write=True) as db:
        db.execute(damage)
    before = path.read_bytes()
    with pytest.raises(LibraryError):
        LibraryService().open(library.root)
    assert path.read_bytes() == before
