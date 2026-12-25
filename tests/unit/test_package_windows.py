import os
import re
import stat
from pathlib import Path

import pytest

from iris import __version__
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
    assert guide.splitlines()[0] == f"# Iris 使用手册 · Windows {__version__}"
    links = set(re.findall(r"\]\(([^)]+)\)", guide))
    examples = {path.relative_to(tmp_path).as_posix() for path in (tmp_path / "benchmarks").iterdir()}
    assert links == examples == {f"benchmarks/{name}" for name in package_windows.GUIDE_IMAGES}
    for example in examples:
        assert (tmp_path / example).read_bytes() == (package_windows.ROOT / "docs" / example).read_bytes()


@pytest.fixture
def manual(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "checkout"
    (root / "docs/benchmarks").mkdir(parents=True)
    path = root / "docs/guide-current.md"
    path.write_bytes((package_windows.ROOT / "docs/guide-current.md").read_bytes())
    monkeypatch.setattr(package_windows, "ROOT", root)
    return path


def test_guide_version_must_match_application(tmp_path: Path, manual: Path) -> None:
    text = manual.read_text(encoding="utf-8")
    manual.write_text(text.replace(__version__, "0.0.1", 1), encoding="utf-8")
    with pytest.raises(RuntimeError, match="must match"):
        package_windows.include_guide(tmp_path)


@pytest.mark.parametrize("link", [
    "[说明](../README.md#使用说明)", "[整理](folder_drops.md)", "[菜单][仅开发版]",
    "![未审核](benchmarks/user.png)", "![越界](benchmarks/../../private.png)",
    "![外部图片](https://example.invalid/a.png)", '<img src="file:///C:/private.jpg">',
])
def test_guide_rejects_unbundled_references(tmp_path: Path, manual: Path, link: str) -> None:
    with manual.open("a", encoding="utf-8") as stream:
        stream.write(f"\n{link}\n")
    with pytest.raises(RuntimeError, match="guide (link|images)"):
        package_windows.include_guide(tmp_path)
    assert not (tmp_path / "guide.md").exists()


def test_guide_images_must_exist(tmp_path: Path, manual: Path) -> None:
    with pytest.raises(RuntimeError, match="Missing or unsafe guide file"):
        package_windows.include_guide(tmp_path)


def test_guide_rejects_shared_source(
    tmp_path: Path, manual: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Simulate the second link even when the host disallows creating one.
    read_stat = Path.stat

    def shared(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        result = read_stat(path, follow_symlinks=follow_symlinks)
        if path != manual:
            return result
        fields = list(result)
        fields[stat.ST_NLINK] = 2
        return os.stat_result(fields)

    monkeypatch.setattr(Path, "stat", shared)
    with pytest.raises(RuntimeError, match="unsafe guide file: guide-current.md"):
        package_windows.include_guide(tmp_path)


def test_guide_screenshot_must_be_png(tmp_path: Path, manual: Path) -> None:
    for name in package_windows.GUIDE_IMAGES:
        (manual.parent / "benchmarks" / name).write_bytes(b"not an image")
    with pytest.raises(RuntimeError, match="Invalid guide image"):
        package_windows.include_guide(tmp_path)
    assert not (tmp_path / "guide.md").exists()
