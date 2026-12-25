"""M3-04 worker-side behaviour, including CPU fallback without a GPU or real weights."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from threading import Event
from uuid import UUID

import pytest
from PIL import Image

from iris.ai import clip
from iris.ai.checkpoints import CHINESE_CLIP, CLIP, QWEN_VL, Checkpoint
from iris.domain.library import Library, LibraryError
from iris.services import (
    AssetQuery, AssetService, Embedding, EmbeddingProgress, EmbeddingService, ImportService,
    LibraryService, ModelInfo, SearchHit, TrashService,
)
from iris.services import ai
from iris.services.ai import AISettings, AISession, DeviceUnavailableError

CPU = AISettings(device="cpu")
AUTO = AISettings()
CUDA = AISettings(device="cuda")
MODEL = ModelInfo(
    provider="test", checkpoint=CHINESE_CLIP.repo, revision="v1", weights_sha256="a" * 64,
    preprocessing_signature="rgba", dimension=2,
)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    lib = LibraryService().create(tmp_path / "测试库")
    for name, color in (("红", "red"), ("绿", "green"), ("黄", "yellow")):
        source = tmp_path / f"{name}.png"
        Image.new("RGB", (16, 16), color).save(source)
        assert ImportService(lib).import_file(source).status == "imported"
    return lib


def _model(snapshot: Checkpoint, root: Path) -> ModelInfo:
    return replace(MODEL, checkpoint=snapshot.repo)


class FakeEncoder:
    fault = ""
    instances: list["FakeEncoder"] = []

    def __init__(self, snapshot: Checkpoint, root: Path, *, device: str) -> None:
        self.info = _model(snapshot, root)
        self.device = device
        self.loaded = False
        self.instances.append(self)

    def load(self) -> None:
        self.loaded = True
        if self.fault == "load":
            raise LibraryError("无法加载") from RuntimeError("CUDA out of memory: private path")
        if self.fault == "mismatch":
            self.info = replace(self.info, revision="changed")

    def unload(self) -> None:
        self.loaded = False

    def model_info(self) -> ModelInfo:
        assert self.loaded
        return self.info

    def encode_images(self, images: Sequence[Image.Image]) -> tuple[Embedding, ...]:
        if self.fault == "index":
            raise RuntimeError("CUDA out of memory: private path")
        return tuple(Embedding.from_values(self.info, "image", i.getpixel((0, 0))[:2]) for i in images)

    def encode_texts(self, texts: Sequence[str]) -> tuple[Embedding, ...]:
        if self.fault == "search":
            raise RuntimeError("CUDA error: private path")
        return (Embedding.from_values(self.info, "text", [1, 0]),)


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> AISession:
    monkeypatch.setattr(FakeEncoder, "instances", [])
    monkeypatch.setattr(ai, "LocalClipEncoder", FakeEncoder)
    monkeypatch.setattr(ai, "local_model_info", _model)
    monkeypatch.setattr(ai, "cuda_available", lambda: True)
    return AISession()


def _index(
    session: AISession, library: Library, settings: AISettings = CPU, *, retry: bool = False,
) -> EmbeddingProgress:
    return session.index(library, settings, retry=retry, cancel=Event(), on_progress=lambda p: None)


def _search(
    session: AISession, library: Library, source: str | Path | UUID, settings: AISettings = CPU,
) -> tuple[SearchHit, ...]:
    return session.search(library, settings, source, query=AssetQuery(), folder_id=None, top_k=2)


def test_missing_snapshot_and_runtime_are_actionable(
    library: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = AISession(tmp_path / "missing")
    with pytest.raises(LibraryError, match="models") as error:
        session.status(library, AUTO)
    assert str(tmp_path) not in str(error.value)
    assert not (tmp_path / "missing").exists()
    monkeypatch.setattr(Checkpoint, "check_files", lambda self, root: root)
    monkeypatch.setattr(clip, "find_spec", lambda name: None)
    with pytest.raises(LibraryError, match="AI 环境"):
        _index(session, library)
    assert EmbeddingService(library).list_models() == ()
    assert AssetService(library).list_assets(query=AssetQuery(text="红")).total == 1


def test_status_metadata_matches_pinned_m3_02_spaces(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setattr(Checkpoint, "check_files", lambda self, root: root)
    monkeypatch.setattr(clip, "find_spec", lambda name: object())
    monkeypatch.setattr(clip, "version", {"transformers": "4.57.6", "pillow": "12.2.0"}.__getitem__)
    for snapshot, expected in (
        (CHINESE_CLIP, "4c14c1146155069c5e06281fbfec1f71f939d3d1cd60b755208e7cf7c79762b0"),
        (CLIP, "91432b0d6154bb1e50db4d11fecfe4b0c46f9c14959663becaa9356d5b8ff2a2"),
    ):
        assert clip.local_model_info(snapshot, tmp_path).id == expected


def test_qwen_requires_local_snapshot_and_uses_its_own_index(
    library: Library, tmp_path: Path, session: AISession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = AISettings(model="qwen")
    assert settings.snapshot == QWEN_VL
    with pytest.raises(LibraryError, match="models/Qwen"):
        AISession(tmp_path / "missing").status(library, settings)
    monkeypatch.setattr(ai, "qwen_model_info", lambda root: _model(QWEN_VL, root))
    monkeypatch.setattr(ai, "LocalQwenEncoder", lambda root, device: FakeEncoder(QWEN_VL, root, device=device))
    assert _index(session, library).completed == 3
    assert session.status(library, settings).unindexed == 3
    assert not FakeEncoder.instances[0].loaded
    assert _index(session, library, settings).completed == 3
    assert _search(session, library, "红色", settings)
    assert session.active_device == "cuda"
    assert session.status(library, CPU).completed == 3
    assert not FakeEncoder.instances[-1].loaded
    assert {m.checkpoint for m in EmbeddingService(library).list_models()} == {CHINESE_CLIP.repo, QWEN_VL.repo}


def test_session_reuses_only_compatible_model_and_reopens(
    library: Library, tmp_path: Path, session: AISession,
) -> None:
    assert session.status(library, CPU) == EmbeddingProgress(unindexed=3)
    assert session.active_device == "" and not FakeEncoder.instances
    assert _index(session, library).completed == 3
    first = FakeEncoder.instances[0]
    assert first.loaded and first.device == session.active_device == "cpu"
    red = AssetService(library).list_assets(query=AssetQuery(text="红")).items[0]
    hits = _search(session, library, "红色")
    assert hits[0].asset_id == red.id
    assert _search(session, library, tmp_path / "红.png") == hits
    assert len(FakeEncoder.instances) == 1
    session.close()
    session.close()
    assert session.active_device == "" and not first.loaded
    assert _search(session, library, red.id)[0] == hits[1]
    assert _index(session, library).completed == 3
    assert len(FakeEncoder.instances) == 1
    assert _search(session, library, "红", AUTO) == hits
    assert session.active_device == "cuda"
    assert session.status(library, AISettings(model="clip")).unindexed == 3
    assert not any(instance.loaded for instance in FakeEncoder.instances)


def test_cancellation_keeps_finished_items_and_only_continues_fresh_work(
    library: Library, session: AISession,
) -> None:
    stop = Event()
    stop.set()
    assert session.index(library, AUTO, retry=False, cancel=stop, on_progress=print).unindexed == 3
    assert not FakeEncoder.instances
    stop.clear()
    updates = []

    def progress(update: EmbeddingProgress) -> None:
        updates.append(update)
        stop.set()

    partial = session.index(library, AUTO, retry=False, cancel=stop, on_progress=progress)
    assert updates == [partial] == [EmbeddingProgress(unindexed=2, completed=1)]
    assert _index(session, library, AUTO).completed == 3


def test_retry_is_scoped_to_visible_selected_model_and_failure_snapshot(
    library: Library, session: AISession,
) -> None:
    service = EmbeddingService(library)
    a, b, c = AssetService(library).list_assets().items
    alternate = replace(MODEL, checkpoint=CLIP.repo)
    other = service.cancel(service.enqueue(a.id, alternate))
    service.cancel(service.enqueue(a.id, MODEL))
    service.cancel(service.enqueue(b.id, MODEL))
    TrashService(library).move_to_trash([b.id])
    queued = service.enqueue(c.id, MODEL)
    assert _index(session, library, retry=True) == EmbeddingProgress(completed=1, queued=1)
    assert service.job(a.id, alternate) == other
    assert service.job(c.id, MODEL) == queued
    TrashService(library).restore([b.id])
    assert service.job(b.id, MODEL).state == "cancelled"
    assert _index(session, library) == EmbeddingProgress(completed=2, cancelled=1)


def test_retry_does_not_revisit_repeated_failure_or_consume_other_jobs(
    library: Library, session: AISession,
) -> None:
    target = AssetService(library).list_assets().items[0]
    path = library.root / target.image.relative_path
    missing = path.rename(path.with_suffix(".missing"))
    service = EmbeddingService(library)
    for attempt in (1, 2, 3):
        assert _index(session, library, retry=attempt > 1) == EmbeddingProgress(failed=1, completed=2)
        assert service.job(target.id, MODEL).attempt == attempt
    missing.rename(path)
    with pytest.raises(LibraryError, match="上限"):
        _index(session, library, retry=True)
    assert service.job(target.id, MODEL).attempt == 3


def test_retry_snapshot_skips_jobs_claimed_after_start(library: Library, session: AISession) -> None:
    service = EmbeddingService(library)
    keys = [asset.id for asset in AssetService(library).list_assets().items]
    for key in keys:
        service.cancel(service.enqueue(key, MODEL))

    def reschedule(update: EmbeddingProgress) -> None:
        if update.completed == 1:
            pending = next(job for key in keys if (job := service.job(key, MODEL)).state == "cancelled")
            service.retry(pending)

    assert session.index(
        library, CPU, retry=True, cancel=Event(), on_progress=reschedule,
    ) == EmbeddingProgress(completed=2, queued=1)


def test_missing_cuda_auto_selects_cpu_or_reports_explicit_failure(
    library: Library, session: AISession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ai, "cuda_available", lambda: False)
    with pytest.raises(DeviceUnavailableError, match="CPU"):
        _index(session, library, CUDA)
    assert session.active_device == "" and not FakeEncoder.instances
    assert _index(session, library, AUTO).completed == 3 and session.active_device == "cpu"


@pytest.mark.parametrize("fault", ["load", "index", "search"])
def test_cuda_failure_releases_model_and_user_can_switch_to_cpu(
    library: Library, session: AISession, monkeypatch: pytest.MonkeyPatch, fault: str,
) -> None:
    monkeypatch.setattr(FakeEncoder, "fault", fault)
    updates = []
    with pytest.raises(DeviceUnavailableError, match="CPU") as error:
        if fault == "search":
            _search(session, library, "红", CUDA)
        else:
            session.index(library, CUDA, retry=False, cancel=Event(), on_progress=updates.append)
    assert "private" not in str(error.value)
    assert not FakeEncoder.instances[0].loaded and session.active_device == ""
    monkeypatch.setattr(FakeEncoder, "fault", "")
    if fault == "index":
        assert updates[-1] == EmbeddingProgress(unindexed=2, failed=1)
        assert _index(session, library, retry=True) == EmbeddingProgress(unindexed=2, completed=1)
    else:
        assert session.status(library, CPU).unindexed == 3
    assert _index(session, library).completed == 3
    assert _search(session, library, "红")
    assert session.active_device == "cpu"


def test_unexpected_runtime_identity_never_registers_jobs(
    library: Library, session: AISession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(FakeEncoder, "fault", "mismatch")
    with pytest.raises(LibraryError, match="版本不匹配"):
        _index(session, library, CUDA)
    assert not FakeEncoder.instances[-1].loaded
    assert EmbeddingService(library).list_models() == ()
