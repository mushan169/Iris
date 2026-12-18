from pathlib import Path

import pytest

from scripts import package_windows


def test_base_bundle_keeps_only_runtime_payload(tmp_path: Path) -> None:
    for relative in (
        "Iris.exe", "_internal/base_library.zip", "_internal/python312.dll",
        "_internal/PIL/_imaging.cp312-win_amd64.pyd",
        "_internal/PySide6/plugins/platforms/qwindows.dll",
        "_internal/PySide6/translations/qtbase_zh_CN.qm",
    ):
        file = tmp_path / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
    package_windows.check_bundle(tmp_path)


@pytest.mark.parametrize("relative", [
    "extra.exe", "library.db", "_internal/用户库/assets/source.png", "_internal/.env",
    "_internal/models/model.safetensors", "_internal/cache/data.npy",
    "_internal/PySide6/Qt6WebEngineCore.dll", "_internal/torch/lib/torch_cpu.dll",
    "_internal/cudart64_12.dll", "_internal/numpy/extra.pyd",
])
def test_rejects_unexpected_files(tmp_path: Path, relative: str) -> None:
    file = tmp_path / relative
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch()
    with pytest.raises(RuntimeError, match="Unexpected file"):
        package_windows.check_bundle(tmp_path)


def test_existing_candidate_is_untouched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(package_windows, "check_environment", lambda: "1.2.3rc4")
    original = tmp_path / "Iris-1.2.3rc4-windows-x64.zip"
    original.write_bytes(b"old")
    with pytest.raises(FileExistsError):
        package_windows.build(tmp_path)
    assert original.read_bytes() == b"old"


def test_candidate_guide_has_only_local_examples(tmp_path: Path) -> None:
    package_windows.include_guide(tmp_path)
    guide = (tmp_path / "guide.md").read_text(encoding="utf-8")
    examples = list((tmp_path / "benchmarks").iterdir())
    assert len(examples) == 3
    for example in examples:
        assert f"(benchmarks/{example.name})" in guide
        assert example.read_bytes().startswith(b"\x89PNG")
