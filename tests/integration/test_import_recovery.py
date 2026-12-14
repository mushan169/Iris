from pathlib import Path
from threading import Event

import pytest
from PIL import Image

from iris.domain.assets import ImportOperation
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage import imports as storage
from iris.services import AssetService, ImportResult, ImportService, LibraryService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "速写.irislib")


@pytest.fixture
def source(tmp_path: Path) -> Path:
    image = tmp_path / "参考.png"
    Image.new("RGB", (16, 17), "orange").save(image)
    return image


@pytest.mark.parametrize("location", ["staged", "published", "both"])
def test_reopen_recovers_verified_bytes_once_after_move(
    library: Library, source: Path, location: str
) -> None:
    pending = AssetService(library).prepare_import(source).operation
    data = source.read_bytes()
    if location in {"staged", "both"}:
        (library.root / pending.staged_path).write_bytes(data)
    if location in {"published", "both"}:
        final = library.root / pending.target_path
        final.parent.mkdir()
        final.write_bytes(data)

    moved = library.root.rename(library.root.with_name("移动后.irislib"))
    recovered: list[ImportResult] = []
    reopened = LibraryService().open(moved, on_recovery=recovered.append)
    assert [item.status for item in recovered] == ["recovered"]
    done = AssetService(reopened).get_operation(pending.id)
    assert done.state == "completed"
    assert AssetService(reopened).get_asset(done.asset.id) == done.asset
    assert (moved / done.target_path).read_bytes() == data
    assert not (moved / done.staged_path).exists()
    assert not ImportService(reopened).recover_pending()
    assert LibraryService().open(moved, on_recovery=recovered.append) == reopened
    assert len(recovered) == 1


@pytest.mark.parametrize("error", ["missing_payload", "staged_mismatch", "target_conflict"])
def test_recovery_preserves_unverified_files_and_records_failure(
    library: Library, source: Path, error: str
) -> None:
    assets = AssetService(library)
    pending = assets.prepare_import(source).operation
    staged = library.root / pending.staged_path
    target = library.root / pending.target_path
    if error == "staged_mismatch":
        staged.write_bytes(b"partial")
    if error == "target_conflict":
        target.parent.mkdir()
        target.write_bytes(b"unrelated")
        staged.write_bytes(source.read_bytes())
    before = {p: p.read_bytes() for p in (target, staged) if p.exists()}
    LibraryService().open(library.root)
    failed = assets.get_operation(pending.id)
    assert failed.state == "failed" and failed.error == error
    assert assets.get_asset(failed.asset.id) is None
    assert {p: p.read_bytes() for p in (target, staged) if p.exists()} == before
    retry = ImportService(library).import_file(source)
    if error == "target_conflict":
        assert retry.error == error
        assert target.read_bytes() == b"unrelated"
    else:
        assert retry.status == "imported"
        assert target.read_bytes() == source.read_bytes()


def test_database_failure_after_rename_is_recovered_on_open(
    library: Library, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(*args: object) -> None:
        raise LibraryError("simulated database outage")

    with monkeypatch.context() as patch:
        patch.setattr(AssetService, "complete_import", interrupt)
        result = ImportService(library).import_file(source)
    assert result.error == "recovery_pending"
    assert result.operation is not None
    assert (library.root / result.operation.target_path).read_bytes() == source.read_bytes()
    assert AssetService(library).get_asset(result.operation.asset.id) is None
    reopened = LibraryService().open(library.root)
    assert AssetService(reopened).get_operation(result.operation.id).state == "completed"
    assert ImportService(reopened).import_file(source).status == "duplicate"


def test_open_during_live_copy_does_not_claim_pending_operation(
    library: Library, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready, release = Event(), Event()
    publish = storage._publish

    def pause(staged: Path, target: Path) -> None:
        ready.set()
        assert release.wait(timeout=10)
        publish(staged, target)

    monkeypatch.setattr(storage, "_publish", pause)
    job = ImportService(library).submit([source])
    try:
        assert ready.wait(timeout=10)
        reopened = LibraryService().open(library.root)
        (pending,) = AssetService(reopened).pending_imports()
        assert (library.root / pending.staged_path).read_bytes() == source.read_bytes()
        assert not (library.root / pending.target_path).exists()
    finally:
        release.set()
    assert job.result(timeout=10).results[0].status == "imported"


def test_unknown_file_at_staging_path_is_never_overwritten(
    library: Library, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = storage._paths

    def collide(current: Library, operation: ImportOperation) -> tuple[Path, Path]:
        staged, target = original(current, operation)
        staged.write_bytes(b"keep")
        return staged, target

    monkeypatch.setattr(storage, "_paths", collide)
    result = ImportService(library).import_file(source)
    assert result.error == "copy_failed" and result.operation is not None
    assert (library.root / result.operation.staged_path).read_bytes() == b"keep"
    assert not (library.root / result.operation.target_path).exists()


def test_publish_cannot_overwrite_a_racing_file(
    library: Library, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish = storage._publish

    def collide(staged: Path, target: Path) -> None:
        target.write_bytes(b"keep")
        publish(staged, target)

    monkeypatch.setattr(storage, "_publish", collide)
    result = ImportService(library).import_file(source)
    assert result.operation is not None
    assert result.error == "recovery_pending"
    (recovered,) = ImportService(library).recover_pending()
    assert recovered.error == "target_conflict"
    assert (library.root / result.operation.target_path).read_bytes() == b"keep"
    assert (library.root / result.operation.staged_path).read_bytes() == source.read_bytes()
