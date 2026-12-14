import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest
from PIL import Image

from iris.domain.assets import ImportReservation, InvalidImageError
from iris.domain.library import Library, LibraryError
from iris.services import AssetService, LibraryService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "绘画参考.irislib")


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "光影 #1.bmp"
    Image.new("RGB", (9, 7), "green").save(path)
    return path


def test_only_completed_import_is_visible_and_survives_move(
    library: Library, source: Path
) -> None:
    original = source.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    renamed = source.with_name("另一张.bmp")
    renamed.write_bytes(original)
    service = AssetService(library)
    first = service.prepare_import(source)
    pending = first.operation
    assert first.status == "reserved"
    assert pending.state == "pending"
    assert service.prepare_import(renamed) == ImportReservation("in_progress", pending)
    assert service.pending_imports() == [pending]
    assert service.get_asset(pending.asset.id) is None
    assert service.find_by_sha256(digest) is None

    # Simulate the final file placement performed by the next import stage.
    target = library.root / pending.target_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(original)
    done = service.complete_import(pending.id)
    assert done.state == "completed"
    assert done.asset.imported_at is not None
    assert service.complete_import(pending.id) == done

    moved = library.root.rename(library.root.with_name("新位置.irislib"))
    reopened = AssetService(LibraryService().open(moved))
    assert reopened.pending_imports() == []
    assert reopened.get_operation(pending.id) == done
    assert reopened.get_asset(pending.asset.id) == done.asset
    assert reopened.find_by_sha256(digest) == done.asset
    assert reopened.prepare_import(renamed) == ImportReservation("duplicate", done)
    assert (moved / done.target_path).read_bytes() == source.read_bytes() == original


def test_retry_keeps_failed_history_and_isolates_other_content(
    library: Library, source: Path
) -> None:
    service = AssetService(library)
    first = service.prepare_import(source).operation
    other = source.with_name("other.bmp")
    Image.new("RGB", (9, 7), "blue").save(other)
    second = service.prepare_import(other).operation
    assert first.asset.id != second.asset.id

    failed = service.fail_import(first.id, "copy_failed")
    assert failed.state == "failed" and failed.error == "copy_failed"
    assert service.fail_import(first.id, "copy_failed") == failed
    assert service.get_asset(first.asset.id) is None
    assert service.pending_imports() == [second]
    retry = service.prepare_import(source)
    assert retry.status == "reserved"
    assert retry.operation.id != first.id
    assert retry.operation.asset.id == first.asset.id

    target = library.root / retry.operation.target_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(source.read_bytes())
    with pytest.raises(LibraryError):
        service.complete_import(first.id)
    assert service.get_operation(first.id) == failed
    assert service.complete_import(retry.operation.id).state == "completed"
    assert service.pending_imports() == [second]


def test_missing_or_wrong_file_keeps_operation_pending(library: Library, source: Path) -> None:
    service = AssetService(library)
    pending = service.prepare_import(source).operation
    with pytest.raises(LibraryError):
        service.complete_import(pending.id)

    target = library.root / pending.target_path
    target.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (9, 7), "blue").save(target)
    assert target.stat().st_size == source.stat().st_size
    with pytest.raises(LibraryError):
        service.complete_import(pending.id)
    assert service.pending_imports() == [pending]
    assert service.get_asset(pending.asset.id) is None


def test_concurrent_reservations_share_one_pending_import(library: Library, source: Path) -> None:
    start = Barrier(2)

    def reserve() -> ImportReservation:
        service = AssetService(library)
        start.wait(timeout=5)
        return service.prepare_import(source)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(reserve) for _ in range(2)]
        first, second = [future.result() for future in futures]
    assert {first.status, second.status} == {"reserved", "in_progress"}
    assert first.operation == second.operation
    assert AssetService(library).pending_imports() == [first.operation]


def test_invalid_image_does_not_create_records(library: Library, tmp_path: Path) -> None:
    service = AssetService(library)
    source = tmp_path / "invalid.png"
    source.write_bytes(b"invalid")
    database = library.root / "library.db"
    before = database.read_bytes()
    with pytest.raises(InvalidImageError):
        service.prepare_import(source)
    assert not service.pending_imports()
    assert database.read_bytes() == before


def test_journal_failure_rolls_back_asset_and_allows_retry(library: Library, source: Path) -> None:
    service = AssetService(library)
    with closing(sqlite3.connect(library.root / "library.db")) as db:
        with db:
            db.execute("BEGIN")
            db.execute(
                """
                CREATE TRIGGER reject_log BEFORE INSERT ON file_operations
                BEGIN SELECT RAISE(ABORT, 'simulated failure'); END
                """
            )
        with pytest.raises(LibraryError):
            service.prepare_import(source)
        assert db.execute("SELECT count(*) FROM assets").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM file_operations").fetchone() == (0,)
        with db:
            db.execute("BEGIN")
            db.execute("DROP TRIGGER reject_log")
    assert service.prepare_import(source).status == "reserved"


def test_invalid_journal_path_cannot_publish_an_external_file(library: Library, source: Path) -> None:
    service = AssetService(library)
    operation = service.prepare_import(source).operation
    with closing(sqlite3.connect(library.root / "library.db")) as db, db:
        db.execute("BEGIN")
        db.execute("UPDATE file_operations SET target_path = ?", (f"../{source.name}",))
    with pytest.raises(LibraryError, match="无效路径"):
        service.complete_import(operation.id)
    assert service.get_asset(operation.asset.id) is None


def test_stale_service_cannot_write_into_replacement_library(library: Library, source: Path) -> None:
    service = AssetService(library)
    library.root.rename(library.root.with_name("移走.irislib"))
    with pytest.raises(LibraryError):
        service.prepare_import(source)
    assert not library.root.exists()
    replacement = LibraryService().create(library.root)
    with pytest.raises(LibraryError):
        service.prepare_import(source)
    assert not AssetService(replacement).pending_imports()


def test_duplicate_does_not_hide_missing_original(library: Library, source: Path) -> None:
    service = AssetService(library)
    operation = service.prepare_import(source).operation
    target = library.root / operation.target_path
    target.parent.mkdir()
    target.write_bytes(source.read_bytes())
    service.complete_import(operation.id)
    target.rename(target.with_suffix(".moved"))
    with pytest.raises(LibraryError, match="原图缺失"):
        service.prepare_import(source)
    assert not service.pending_imports()


def test_failure_code_cannot_leak_source_path(library: Library, source: Path) -> None:
    service = AssetService(library)
    pending = service.prepare_import(source).operation
    with pytest.raises(LibraryError):
        service.fail_import(pending.id, str(source))
    assert service.get_operation(pending.id) == pending
