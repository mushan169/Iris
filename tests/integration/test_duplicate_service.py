"""Near-duplicate scans write only derived fingerprints in temporary libraries."""

from pathlib import Path
from threading import Event
from uuid import UUID

import pytest
from PIL import Image, ImageDraw

from iris.domain.duplicates import HASH_ALGORITHM
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.duplicates import SQLiteDuplicateRepository
from iris.infrastructure.database.library import transaction
from iris.services import (
    AssetService, ImageService, ImportService, LibraryService, MetadataPatch,
    MetadataService, TrashService,
)
from iris.services.duplicates import DuplicateReport, DuplicateService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "插画.irislib")


def add(library: Library, name: str, *, rotated: bool = False) -> UUID:
    source = library.root.parent / name
    with Image.new("RGB", (180, 120), "skyblue") as image:
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 80, 179, 119), "#306777")
        draw.polygon(((40, 15), (40, 74), (95, 74)), fill="white")
        draw.ellipse((134, 6, 166, 38), "orange")
        if rotated:
            exif = Image.Exif()
            exif[274] = 6  # Rotate 90 degrees clockwise for display.
            image.transpose(Image.Transpose.ROTATE_90).save(source, exif=exif)
        else:
            image.save(source)
    result = ImportService(library).import_file(source)
    assert result.status == "imported" and result.operation
    return result.operation.asset.id


def original(library: Library, key: UUID) -> Path:
    asset = AssetService(library).get_asset(key)
    assert asset is not None
    return library.root / asset.image.relative_path


def test_exif_and_jpeg_candidates_do_not_change_originals_or_manual_tags(
    library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = add(library, "帆船.png")
    rotated = add(library, "转向.png", rotated=True)
    jpeg = add(library, "压缩.jpg")
    ids = (first, rotated, jpeg)
    files = {key: original(library, key).read_bytes() for key in ids}
    metadata = MetadataService(library)
    metadata.update([rotated], MetadataPatch(rating=4, add_tags=("保留",)))
    report = DuplicateService(library).scan()
    assert not report.cancelled and not report.failures
    assert report.scanned == report.total == len(report.pairs) == 3
    assert any({p.left, p.right} == {first, rotated} and p.distance == 0 for p in report.pairs)
    assert all(p.left < p.right and 0 <= p.distance <= 6 for p in report.pairs)
    assert metadata.read([rotated]).tags == ("保留",)
    assert metadata.read([rotated]).rating == 4
    assert all(original(library, key).read_bytes() == data for key, data in files.items())

    def unexpected_read(*args: object) -> None:
        pytest.fail("A current fingerprint should survive a move and be reused")

    monkeypatch.setattr(ImageService, "preview", unexpected_read)
    moved = library.root.rename(library.root.with_name("搬家.irislib"))
    service = DuplicateService(LibraryService().open(moved))
    assert service.scan() == report
    short = service.scan(limit=1)
    assert short.pairs == report.pairs[:1] and short.total == report.total


def test_cancellation_reuses_finished_work_and_hides_partial_results(library: Library) -> None:
    service = DuplicateService(library)
    assert service.scan() == DuplicateReport()
    add(library, "船.png")
    add(library, "其他.bmp")
    add(library, "船.jpg")
    repo = SQLiteDuplicateRepository(library)
    stop = Event()
    events: list[tuple[str, int, int]] = []

    def pause(stage: str, done: int, total: int) -> None:
        events.append((stage, done, total))
        if done == 1:
            stop.set()

    assert service.scan(cancel=stop, on_progress=pause).cancelled
    assert events == [("hash", 0, 3), ("hash", 1, 3)] and len(repo.hashes()) == 1
    assert service.scan(cancel=stop).cancelled and len(repo.pending()) == 2
    stop.clear()
    events.clear()
    report = service.scan(cancel=stop, on_progress=lambda *args: events.append(args))
    assert events[0] == ("hash", 0, 2) and events[-1] == ("compare", 3, 3)
    assert report.scanned == 3 and not repo.pending()
    cancelled = service.scan(cancel=stop, on_progress=pause)
    assert events[-1] == ("compare", 1, 3)
    assert cancelled.cancelled and not cancelled.pairs and not cancelled.total
    assert service.scan() == report


def test_invalid_original_skipped_until_repaired_and_legacy_version_recomputed(library: Library) -> None:
    broken = add(library, "变更.png")
    good = add(library, "正常.bmp")
    path = original(library, broken)
    data = path.read_bytes()
    ImageService(library).thumbnail(broken)
    path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    service = DuplicateService(library)
    report = service.scan()
    assert report.scanned == 1 and not report.pairs
    failure, = report.failures
    assert "变更.png" in failure and str(library.root) not in failure
    repo = SQLiteDuplicateRepository(library)
    assert repo.pending() == (broken,) and repo.hashes()[0][0] == good
    path.write_bytes(data)
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("UPDATE asset_hashes SET algorithm = ?, digest = ?", ("old", bytes(8)))
    assert not repo.hashes() and set(repo.pending()) == {broken, good}
    report = service.scan(threshold=0)
    assert report.total == 1 and not report.failures
    with transaction(library.root / "library.db", write=False) as db:
        assert db.execute("SELECT DISTINCT algorithm FROM asset_hashes").fetchall() == [(HASH_ALGORITHM,)]


def test_unpublished_and_newly_trashed_images_do_not_enter_snapshot(
    library: Library, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = library.root.parent / "未完成.png"
    Image.new("RGB", (1, 1), "red").save(source)
    AssetService(library).prepare_import(source)
    first = add(library, "原图.png")
    second = add(library, "相同.bmp")
    trash = TrashService(library)
    repo = SQLiteDuplicateRepository(library)
    save = repo.save

    def before_save(key: UUID, digest: bytes) -> None:
        if key == first:
            trash.move_to_trash([first])
        save(key, digest)

    monkeypatch.setattr(repo, "save", before_save)
    report = DuplicateService(library, repo).scan()
    assert report.scanned == 1 and not report.failures
    assert [key for key, _ in repo.hashes()] == [second]
    trash.restore([first])
    assert repo.pending() == (first,)
    assert DuplicateService(library).scan().total == 1
    trash.move_to_trash([first])
    assert DuplicateService(library).scan().scanned == 1
    trash.restore([first])
    assert not repo.pending()
    trash.move_to_trash([first])
    trash.delete_permanently([first], confirmed=True)
    with transaction(library.root / "library.db", write=False) as db:
        assert db.execute("SELECT asset_id FROM asset_hashes").fetchall() == [(str(second),)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_failed_write_aborts_and_leaves_fingerprint_pending(library: Library) -> None:
    key = add(library, "测试.png")
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("""
            CREATE TRIGGER reject_hash BEFORE INSERT ON asset_hashes
            BEGIN SELECT RAISE(ABORT, 'simulated write error'); END
        """)
    with pytest.raises(LibraryError):
        DuplicateService(library).scan()
    assert SQLiteDuplicateRepository(library).pending() == (key,)


@pytest.mark.parametrize("threshold, limit", [(-1, 1), (17, 2), (1.0, 2), (False, 1), (1, 0), (1, 1001)])
def test_invalid_options_do_not_start_scan(library: Library, threshold: int, limit: int) -> None:
    with pytest.raises(ValueError):
        DuplicateService(library).scan(threshold=threshold, limit=limit)
