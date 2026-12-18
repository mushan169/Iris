from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, get_ident
from uuid import UUID

import pytest
from PIL import Image

from iris.domain.assets import ImportReservation
from iris.domain.library import Library
from iris.infrastructure.storage import imports as storage
from iris.services import AssetService, ImportProgress, ImportService, LibraryService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "临摹 #1.irislib")


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "练习.png"
    Image.new("RGB", (30, 25), "purple").save(path)
    return path


def originals(library: Library) -> list[Path]:
    return list((library.root / "assets").glob("*/*"))


def test_folder_and_files_continue_after_errors_and_deduplicate(
    library: Library, tmp_path: Path
) -> None:
    folder = tmp_path / "绘画"
    nested = folder / "人体"
    nested.mkdir(parents=True)
    (folder / "0.jpg").write_bytes(b"broken")
    files = [folder / "1.png", folder / "2.jpg", nested / "3.webp", nested / "4.bmp"]
    for path in files:
        Image.new("RGB", (12, 8), "red").save(path)
    before = {path: path.read_bytes() for path in files}
    copy = tmp_path / "renamed.dat"
    copy.write_bytes(before[files[0]])
    progress: list[ImportProgress] = []
    report = ImportService(library).import_paths([folder, copy], on_progress=progress.append)

    assert not report.cancelled
    assert report.total == 6
    assert [p.processed for p in progress] == list(range(1, 7))
    assert all(p.total == 6 for p in progress)
    assert tuple(p.result for p in progress) == report.results
    assert [r.status for r in report.results] == ["failed"] + ["imported"] * 4 + ["duplicate"]
    assert report.results[0].error == "invalid_image"
    assert report.results[-1].operation == report.results[1].operation
    assert all(path.read_bytes() == data for path, data in before.items())
    assert not any((library.root / "staging").iterdir())
    assert len(originals(library)) == 4

    moved = library.root.rename(tmp_path / "新位置.irislib")
    assets = AssetService(LibraryService().open(moved))
    assert not assets.pending_imports()
    for item in report.results[1:5]:
        assert item.operation is not None
        assert (moved / item.operation.target_path).read_bytes() == before[item.source]
        assert assets.get_asset(item.operation.asset.id) == item.operation.asset


def test_background_cancel_stops_before_next_file_and_retry_reuses_first(
    library: Library, source: Path
) -> None:
    second = source.with_name("another.bmp")
    Image.new("RGB", (5, 9)).save(second)
    stop = Event()
    callback_threads: list[int] = []

    def cancel_after_first(progress: ImportProgress) -> None:
        callback_threads.append(get_ident())
        assert progress.processed == 1
        stop.set()

    service = ImportService(library)
    job = service.submit([source, second], cancel=stop, on_progress=cancel_after_first)
    report = job.result(timeout=10)
    assert callback_threads and get_ident() not in callback_threads
    assert report.cancelled and report.total == 2
    assert [r.status for r in report.results] == ["imported"]
    assert len(originals(library)) == 1
    retry = service.import_paths([source, second])
    assert [r.status for r in retry.results] == ["duplicate", "imported"]


def test_cancel_during_copy_discards_only_own_partial_file(
    library: Library, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = Event()
    staging = library.root / "staging"
    unrelated = staging / "other.part"
    unrelated.write_bytes(b"keep")
    original = source.read_bytes()
    monkeypatch.setattr(storage, "COPY_BLOCK_SIZE", 10)
    is_set = stop.is_set
    copy_checks = 0

    def interrupt() -> bool:
        nonlocal copy_checks
        if any(p != unrelated for p in staging.glob("*.part")):
            copy_checks += 1
            if copy_checks == 2:
                stop.set()
        return is_set()

    monkeypatch.setattr(stop, "is_set", interrupt)
    result = ImportService(library).import_file(source, cancel=stop)
    assert result.status == "cancelled"
    assert result.operation is not None and result.operation.error == "cancelled"
    assert not originals(library)
    assert list(staging.iterdir()) == [unrelated]
    assert unrelated.read_bytes() == b"keep"
    assert source.read_bytes() == original
    assert not AssetService(library).pending_imports()
    assert ImportService(library).import_file(source).status == "imported"


def test_cancel_after_publication_finishes_current_item(
    library: Library, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = Event()
    publish = storage._publish

    def cancel_after_rename(staged: Path, target: Path) -> None:
        publish(staged, target)
        stop.set()

    monkeypatch.setattr(storage, "_publish", cancel_after_rename)
    report = ImportService(library).import_paths([source, source], cancel=stop)
    assert report.cancelled and report.total == 2
    (result,) = report.results
    assert result.status == "imported"
    assert result.operation is not None and result.operation.state == "completed"
    assert not AssetService(library).pending_imports()
    assert originals(library)[0].read_bytes() == source.read_bytes()


def test_changed_input_cannot_be_published(
    library: Library, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reserve = AssetService.prepare_import

    def change_after_reservation(
        service: AssetService, path: Path, *, folder_id: UUID | None = None,
    ) -> ImportReservation:
        result = reserve(service, path, folder_id=folder_id)
        path.write_bytes(b"changed")
        return result

    monkeypatch.setattr(AssetService, "prepare_import", change_after_reservation)
    result = ImportService(library).import_file(source)
    assert result.error == "source_changed"
    assert not originals(library)
    assert not any((library.root / "staging").iterdir())
    assert not AssetService(library).pending_imports()


def test_parallel_imports_publish_one_original(library: Library, source: Path) -> None:
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(ImportService(library).import_file, source) for _ in range(2)]
        results = [job.result(timeout=10) for job in jobs]
    assert {r.status for r in results} == {"imported", "duplicate"}
    assert results[0].operation == results[1].operation
    assert len(originals(library)) == 1


def test_import_skips_nested_libraries_and_rejects_own_original(
    library: Library, source: Path, tmp_path: Path
) -> None:
    other = LibraryService().create(tmp_path / "another")
    (other.root / "assets" / "user.png").write_bytes(source.read_bytes())
    service = ImportService(library)
    report = service.import_paths(tmp_path)
    assert [item.source for item in report.results] == [source]
    assert service.import_file(originals(library)[0]).error == "invalid_source"
    assert service.import_paths([]).total == 0


def test_empty_and_missing_inputs_do_not_expand_or_abort_the_batch(
    library: Library, source: Path, tmp_path: Path
) -> None:
    report = ImportService(library).import_paths(["", tmp_path / "missing.png", source])
    assert [item.status for item in report.results] == ["failed", "failed", "imported"]
    assert report.results[0].error == report.results[1].error == "invalid_source"


def test_write_failure_preserves_source_and_allows_retry(
    library: Library, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = source.read_bytes()

    def disk_full(fd: int) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "fsync", disk_full)
        result = ImportService(library).import_file(source)
    assert result.error == "copy_failed"
    assert not any((library.root / "staging").iterdir())
    assert not originals(library)
    assert source.read_bytes() == original
    assert ImportService(library).import_file(source).status == "imported"
