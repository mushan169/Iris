"""Folder-targeted imports use the ordinary import journal and one copy per digest."""

import os
import subprocess
import sys
from pathlib import Path
from threading import Event
from uuid import UUID

import pytest
from PIL import Image

from iris.domain.assets import ImportOperation
from iris.domain.library import Library
from iris.infrastructure.database.library import transaction
from iris.infrastructure.storage import imports as storage
from iris.services import (
    AssetService, BackupService, FolderService, ImportProgress, ImportResult, ImportService,
    LibraryService, MetadataPatch, MetadataService, TrashService,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "绘画.irislib")


def _image(path: Path, color: str = "purple") -> Path:
    with Image.new("RGB", (36, 24), color) as image:
        image.save(path)
    return path


def _counts(library: Library) -> dict[UUID, int]:
    return {folder.id: folder.asset_count for folder in FolderService(library).list_folders()}


def test_mix_new_and_renamed_duplicate_then_repeat_and_reopen(library: Library, tmp_path: Path) -> None:
    folders = FolderService(library)
    composition = folders.create("构图")
    parent = folders.create("练习")
    lighting = folders.create("光影", parent.id)
    imports = ImportService(library)
    source = _image(tmp_path / "已有.png")
    first = imports.import_file(source, folder_id=composition.id)
    assert first.operation and first.assignment == "added"
    asset = first.operation.asset
    metadata = MetadataService(library)
    metadata.update([asset.id], MetadataPatch(
        rating=4, add_tags=("临摹",), source_url="https://example.invalid/sketch",
    ))
    original = library.root / first.operation.target_path
    before = original.stat()
    saved = metadata.read([asset.id])
    copy = tmp_path / "其他名字.png"
    copy.write_bytes(source.read_bytes())
    new = _image(tmp_path / "新增.png", "teal")

    report = imports.import_paths([new, copy], folder_id=lighting.id)
    assert [(r.status, r.assignment) for r in report.results] == [
        ("imported", "added"), ("duplicate", "added"),
    ]
    assert report.results[1].operation == first.operation
    again = imports.import_paths([new, copy], folder_id=lighting.id)
    assert [(r.status, r.assignment) for r in again.results] == [("duplicate", "existing")] * 2
    assert imports.import_file(copy).assignment is None

    reopened = LibraryService().open(library.root)
    assets = AssetService(reopened)
    assert assets.list_assets().total == 2
    assert assets.list_assets(folder_id=composition.id).items == (asset,)
    assert assets.list_assets(folder_id=lighting.id) == assets.list_assets()
    assert _counts(reopened) == {composition.id: 1, parent.id: 0, lighting.id: 2}
    assert MetadataService(reopened).read([asset.id]) == saved
    assert original.read_bytes() == source.read_bytes() == copy.read_bytes()
    assert os.path.samestat(before, original.stat()) and before.st_mtime_ns == original.stat().st_mtime_ns
    assert len(list((reopened.root / "assets").glob("*/*"))) == 2
    assert not assets.pending_imports() and not assets.unassigned_imports()
    # Finishing the journal must not recreate memberships the user later removes.
    assert FolderService(reopened).remove_assets(lighting.id, [asset.id]) == 1
    assert _counts(LibraryService().open(reopened.root))[lighting.id] == 1


def test_directory_skips_corruption_and_trash_without_losing_valid_members(
    library: Library, tmp_path: Path,
) -> None:
    target = FolderService(library).create("风景")
    tree = tmp_path / "来源"
    nested = tree / "子目录"
    nested.mkdir(parents=True)
    (tree / "a.png").write_bytes(b"broken")
    path = _image(tree / "b.png")
    imports = ImportService(library)
    prior = imports.import_file(path)
    assert prior.operation
    trash = TrashService(library)
    trash.move_to_trash([prior.operation.asset.id])
    _image(tree / "c.png", "blue")
    _image(nested / "d.bmp", "green")
    report = imports.import_paths(tree, folder_id=target.id)
    assert [(r.status, r.error, r.assignment) for r in report.results] == [
        ("failed", "invalid_image", None), ("failed", "in_trash", None),
        ("imported", None, "added"), ("imported", None, "added"),
    ]
    assert _counts(library) == {target.id: 2}
    assert AssetService(library).list_assets(trashed=True).total == 1
    trash.restore([prior.operation.asset.id])
    assert _counts(library) == {target.id: 2}
    assert imports.import_file(path, folder_id=target.id).assignment == "added"
    assert _counts(library) == {target.id: 3}


def test_cancel_while_verifying_existing_image_skips_link_and_preserves_journal(
    library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _image(tmp_path / "已有.png")
    imports = ImportService(library)
    previous = imports.import_file(source).operation
    target = FolderService(library).create("练习")
    stop = Event()
    verify = AssetService._verify_original

    def interrupt(service: AssetService, operation: ImportOperation) -> None:
        verify(service, operation)
        stop.set()

    monkeypatch.setattr(AssetService, "_verify_original", interrupt)
    report = imports.import_paths([source], folder_id=target.id, cancel=stop)
    assert report.cancelled and report.results[0].status == "cancelled"
    assert _counts(library)[target.id] == 0
    assert previous and AssetService(library).get_operation(previous.id) == previous


def test_background_batch_cancel_then_retry_keeps_finished_members(library: Library, tmp_path: Path) -> None:
    folder = FolderService(library).create("头像")
    files = [_image(tmp_path / "a.png"), _image(tmp_path / "b.png", "orange")]
    stop = Event()

    def cancel(progress: ImportProgress) -> None:
        assert progress.processed == 1 and progress.result.assignment == "added"
        stop.set()

    imports = ImportService(library)
    batch = imports.submit(files, folder_id=folder.id, on_progress=cancel, cancel=stop).result(timeout=10)
    assert batch.cancelled and batch.total == 2 and len(batch.results) == 1
    assert _counts(LibraryService().open(library.root)) == {folder.id: 1}
    retry = imports.import_paths(files, folder_id=folder.id)
    assert [r.assignment for r in retry.results] == ["existing", "added"]
    assert _counts(library) == {folder.id: 2}


def test_concurrent_drops_to_two_folders_reuse_one_original(library: Library, tmp_path: Path) -> None:
    folders = FolderService(library)
    ids = [folders.create(name).id for name in ("光影", "构图")]
    path = _image(tmp_path / "练习.png")
    jobs = [ImportService(library).submit(path, folder_id=key) for key in ids]
    results = [job.result(timeout=10).results[0] for job in jobs]
    assert {r.status for r in results} == {"imported", "duplicate"}
    assert all(r.assignment == "added" for r in results)
    assert _counts(library) == dict.fromkeys(ids, 1)
    assert AssetService(library).list_assets().total == 1
    assert len(list((library.root / "assets").glob("*/*"))) == 1


def test_duplicate_requires_an_intact_original_before_linking(library: Library, tmp_path: Path) -> None:
    target = FolderService(library).create("构图")
    source = _image(tmp_path / "样例.png")
    service = ImportService(library)
    first = service.import_file(source)
    assert first.operation
    original = library.root / first.operation.target_path
    damaged = _image(original, "orange").read_bytes()
    duplicate = service.import_file(source, folder_id=target.id)
    assert duplicate.status == "failed" and duplicate.assignment is None
    assert _counts(library) == {target.id: 0} and original.read_bytes() == damaged


def test_in_progress_reservation_keeps_target_and_failed_retry_uses_new_one(
    library: Library, tmp_path: Path,
) -> None:
    folders = FolderService(library)
    first, second = folders.create("构图"), folders.create("光影")
    source = _image(tmp_path / "未暂存.png")
    assets = AssetService(library)
    pending = assets.prepare_import(source, folder_id=first.id).operation
    other = ImportService(library).import_file(source, folder_id=second.id)
    assert other.status == "in_progress" and other.assignment is None
    assert assets.get_operation(pending.id) == pending and pending.folder_id == first.id
    failed, = ImportService(library).recover_pending()
    assert failed.error == "missing_payload" and failed.operation and failed.operation.folder_id is None
    retry = ImportService(library).import_file(source, folder_id=second.id)
    assert retry.assignment == "added" and retry.operation and retry.operation.asset.id == pending.asset.id
    assert _counts(LibraryService().open(library.root)) == {first.id: 0, second.id: 1}


def test_missing_target_blocks_new_import_and_reports_reused_original(
    library: Library, tmp_path: Path,
) -> None:
    folders = FolderService(library)
    gone = folders.create("临时")
    service = ImportService(library)
    old = _image(tmp_path / "已有.png")
    assert service.import_file(old).status == "imported"
    folders.delete(gone.id)
    replacement = folders.create(gone.name)
    new = _image(tmp_path / "新图.png", "green")
    fresh, reused = service.import_paths([new, old], folder_id=gone.id).results
    assert (fresh.status, fresh.error, fresh.operation) == ("failed", "folder_missing", None)
    assert (reused.status, reused.error, reused.assignment) == ("duplicate", "folder_missing", "unassigned")
    assert _counts(library) == {replacement.id: 0}
    assert AssetService(library).list_assets().total == 1
    assert not AssetService(library).pending_imports()
    assert len(list((library.root / "assets").glob("*/*"))) == 1


def test_target_deleted_during_copy_survives_backup_for_explicit_retry(
    library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folders = FolderService(library)
    old = folders.create("人物")
    source = _image(tmp_path / "头像.png")
    publish = storage._publish

    def remove_target(staged: Path, target: Path) -> None:
        folders.delete(old.id)
        publish(staged, target)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_publish", remove_target)
        result = ImportService(library).import_file(source, folder_id=old.id)
    assert (result.status, result.assignment, result.error) == ("imported", "unassigned", "folder_missing")
    assert result.operation and result.operation.folder_id == old.id
    source.unlink()
    replacement = folders.create(old.name)
    service = BackupService()
    backup = service.create(library, tmp_path / "备份")
    restored = service.restore(backup.root, tmp_path / "副本")
    notices: list[ImportResult] = []
    opened = LibraryService().open(restored.root, on_recovery=notices.append)
    assert [(n.status, n.assignment) for n in notices] == [("unassigned", "unassigned")]
    assert notices[0].operation == result.operation
    assert _counts(opened) == {replacement.id: 0}
    original = opened.root / result.operation.target_path
    before = original.stat()
    assert FolderService(opened).add_assets(replacement.id, [result.operation.asset.id]) == 1
    assert os.path.samestat(before, original.stat())
    assert _counts(LibraryService().open(opened.root, on_recovery=notices.append)) == {replacement.id: 1}
    assert len(notices) == 1 and not AssetService(opened).unassigned_imports()
    assert _counts(library) == {replacement.id: 0}

    # The original library still has its own unresolved entry. Trash hides it,
    # restoring revives it, and purging must not transfer it to a future import.
    asset_id = result.operation.asset.id
    trash = TrashService(library)
    trash.move_to_trash([asset_id])
    assert not AssetService(library).unassigned_imports()
    trash.restore([asset_id])
    assert AssetService(library).unassigned_imports() == [result.operation]
    trash.move_to_trash([asset_id])
    trash.delete_permanently([asset_id], confirmed=True)
    reimport = ImportService(library).import_file(_image(source))
    assert reimport.operation and reimport.operation.asset.id != asset_id and reimport.assignment is None
    assert not AssetService(LibraryService().open(library.root)).unassigned_imports()


@pytest.mark.parametrize("change", ["rename", "replace"])
def test_interrupted_staged_import_tracks_uuid_not_name(
    library: Library, tmp_path: Path, change: str,
) -> None:
    folders = FolderService(library)
    target = folders.create("原目标")
    source = _image(tmp_path / "待恢复.png")
    pending = AssetService(library).prepare_import(source, folder_id=target.id).operation
    assert pending.folder_id == target.id
    (library.root / pending.staged_path).write_bytes(source.read_bytes())
    if change == "rename":
        folders.rename(target.id, "改名")
    else:
        folders.delete(target.id)
    replacement = folders.create(target.name)
    moved = library.root.rename(tmp_path / "新位置.irislib")
    reports: list[ImportResult] = []
    reopened = LibraryService().open(moved, on_recovery=reports.append)
    result, = reports
    assert result.status == "recovered" and result.operation and result.operation.asset.id == pending.asset.id
    assert AssetService(reopened).list_assets().total == 1
    assert _counts(reopened)[replacement.id] == 0
    if change == "rename":
        assert result.assignment == "added" and _counts(reopened)[target.id] == 1
    else:
        assert result.assignment == "unassigned" and result.error == "folder_missing"
        assert result.operation.folder_id == target.id
        reminders: list[ImportResult] = []
        LibraryService().open(moved, on_recovery=reminders.append)
        assert [item.status for item in reminders] == ["unassigned"]
        retry = ImportService(reopened).import_file(source, folder_id=replacement.id)
        assert (retry.status, retry.assignment) == ("duplicate", "added")
        assert retry.operation == AssetService(reopened).get_operation(pending.id)
        assert retry.operation and retry.operation.folder_id is None
        assert _counts(LibraryService().open(moved, on_recovery=reminders.append)) == {replacement.id: 1}
        assert len(reminders) == 1


def test_rejected_assignment_rolls_back_publication_then_recovers(library: Library, tmp_path: Path) -> None:
    target = FolderService(library).create("线稿")
    source = _image(tmp_path / "参考.png")
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("""
            CREATE TRIGGER simulate_failure BEFORE INSERT ON asset_folders
            BEGIN SELECT RAISE(ABORT, 'write failure'); END
        """)
    result = ImportService(library).import_file(source, folder_id=target.id)
    assert result.error == "recovery_pending" and result.operation
    assert (library.root / result.operation.target_path).read_bytes() == source.read_bytes()
    assert AssetService(library).list_assets().total == 0
    assert AssetService(library).pending_imports() == [result.operation]
    assert _counts(library) == {target.id: 0}
    with transaction(library.root / "library.db", write=True) as db:
        db.execute("DROP TRIGGER simulate_failure")
    assert _counts(LibraryService().open(library.root)) == {target.id: 1}


def test_process_exit_after_rename_recovers_membership_once(library: Library, tmp_path: Path) -> None:
    target = FolderService(library).create("速写")
    source = _image(tmp_path / "练习.png")
    script = """
import os, sys
from uuid import UUID
from iris.infrastructure.storage import imports
from iris.services import ImportService, LibraryService

publish = imports._publish
def interrupt(staged, target):
    publish(staged, target)
    os._exit(73)

imports._publish = interrupt
library = LibraryService().open(sys.argv[1])
ImportService(library).import_file(sys.argv[2], folder_id=UUID(sys.argv[3]))
"""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src"))
    child = subprocess.run(
        [sys.executable, "-c", script, str(library.root), str(source), str(target.id)],
        env=env, timeout=30, check=False,
    )
    assert child.returncode == 73
    pending, = AssetService(library).pending_imports()
    assert pending.folder_id == target.id and (library.root / pending.target_path).is_file()
    assert _counts(library) == {target.id: 0}
    reports: list[ImportResult] = []
    for _ in range(2):
        library = LibraryService().open(library.root, on_recovery=reports.append)
    assert [(r.status, r.assignment) for r in reports] == [("recovered", "added")]
    assert _counts(library) == {target.id: 1}
    assert not AssetService(library).pending_imports()
    assert (library.root / pending.target_path).read_bytes() == source.read_bytes()
