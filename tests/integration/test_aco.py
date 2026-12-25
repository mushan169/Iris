"""Read back exported swatches without using the writer's structs or color conversions."""

import os
from dataclasses import replace
from io import BytesIO
from pathlib import Path, PureWindowsPath
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.domain.saved_palettes import NewPalette, PaletteChanged, PaletteTarget, SavedSwatch
from iris.services import ImportService, LibraryService, PaletteService, SavedPaletteService
from iris.services.aco import AcoExistsError, AcoExportService, _encode, aco_filename

SUNSET = (
    ("#FFF3BA", "日光"), ("#FDCE76", "金帆"), ("#D9856B", "霞光"), ("#C76766", "晚霞"),
    ("#A9666C", "远山"), ("#663E57", "暗面"), ("#372339", "倒影"), ("#23233E", "深海"),
)


def _read_aco(path: Path) -> tuple[tuple[str, str], ...]:
    source = BytesIO(path.read_bytes())

    def number(size: int = 2) -> int:
        data = source.read(size)
        assert len(data) == size
        return int.from_bytes(data, "big")

    def rgb() -> str:
        assert number() == 0  # RGB color space
        components = source.read(6)
        assert len(components) == 6 and components[0::2] == components[1::2]
        assert number() == 0  # Unused fourth channel
        return "#" + components[0::2].hex().upper()

    assert number() == 1
    count = number()
    colors = [rgb() for _ in range(count)]
    assert number() == 2 and number() == count
    result = []
    for value in colors:
        assert rgb() == value
        size = number(4) * 2
        label = source.read(size)
        assert len(label) == size and label.endswith(b"\0\0")
        result.append((value, label[:-2].decode("utf-16-be")))
    assert not source.read()
    return tuple(result)


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "练习")


@pytest.fixture
def palette(library: Library) -> PaletteTarget:
    service = SavedPaletteService(library)
    empty = service.create_palette(NewPalette("海边")).current
    return service.add_color(empty, "#00FF80", "海 🌊").current


def test_design_eight_colors_reordered_reopened_and_exported(library: Library, tmp_path: Path) -> None:
    palettes = SavedPaletteService(library)
    catalog = palettes.create_palette(NewPalette("黄昏", "海岸光影"))
    for value, name in SUNSET[1:] + SUNSET[:1]:
        catalog = palettes.add_color(catalog.current, value, name)
    saved = palettes.move_color(catalog.current, catalog.swatches[-1].id, 0)
    reopened = LibraryService().open(library.root)
    path = tmp_path / aco_filename(saved.current.name)
    assert AcoExportService(reopened).export(saved.current, path) == path
    assert _read_aco(path) == SUNSET
    assert path.stat().st_size == 248
    assert SavedPaletteService(reopened).catalog() == saved


def test_source_is_private_unnamed_uses_hex_and_non_bmp_label_survives(
    library: Library, palette: PaletteTarget, tmp_path: Path,
) -> None:
    source = tmp_path / "保密图片.png"
    with Image.new("RGB", (10, 10), "#FF0100") as image:
        image.save(source)
    asset = ImportService(library).import_file(source).operation.asset
    colors = PaletteService(library).ensure(asset.id)
    current = SavedPaletteService(library).collect(asset.id, (colors[0].hex,), palette.id).catalog.current
    path = AcoExportService(library).export(current, tmp_path / "练习集")
    assert path == tmp_path / "练习集.aco"
    assert _read_aco(path) == (("#00FF80", "海 🌊"), ("#FF0100", "#FF0100"))
    assert source.name.encode("utf-16-be") not in path.read_bytes()
    assert str(asset.id).encode() not in path.read_bytes()


def test_confirmed_overwrite_empty_and_stale_export(
    library: Library, palette: PaletteTarget, tmp_path: Path,
) -> None:
    service = AcoExportService(library)
    target = tmp_path / "旧版.ACO"
    target.write_bytes(b"original")
    with pytest.raises(AcoExistsError):
        service.export(palette, target)
    with pytest.raises(PaletteChanged):
        service.export(replace(palette, revision=0), target, overwrite=True)
    empty = SavedPaletteService(library).create_palette(NewPalette("空盘")).current
    with pytest.raises(LibraryError, match="空"):
        service.export(empty, target, overwrite=True)
    assert target.read_bytes() == b"original"
    assert service.export(palette, target, overwrite=True) == target
    assert _read_aco(target) == (("#00FF80", "海 🌊"),)
    assert not list(tmp_path.glob(".iris-*.tmp"))


def test_overwrite_confirmation_requires_the_same_destination(
    library: Library, palette: PaletteTarget, tmp_path: Path,
) -> None:
    service = AcoExportService(library)
    target = tmp_path / "原盘.aco"
    target.write_bytes(b"original")
    with pytest.raises(AcoExistsError) as prompt:
        service.export(palette, target.with_suffix(""))
    with pytest.raises(AcoExistsError):
        service.export(palette, target, existing=prompt.value)
    other = tmp_path / "另一个.aco"
    target.rename(other)
    with pytest.raises(LibraryError, match="已变化"):
        service.export(palette, other, overwrite=True, existing=prompt.value)
    assert other.read_bytes() == b"original"
    with pytest.raises(LibraryError, match="已变化"):
        service.export(palette, target, overwrite=True, existing=prompt.value)
    assert not target.exists()
    other.rename(target)
    assert service.export(palette, target, overwrite=True, existing=prompt.value) == target
    assert _read_aco(target) == (("#00FF80", "海 🌊"),)


@pytest.mark.parametrize("replace_file", [False, True])
def test_changed_file_during_confirmation_is_preserved_even_with_same_size_and_time(
    library: Library, palette: PaletteTarget, tmp_path: Path, replace_file: bool,
) -> None:
    service = AcoExportService(library)
    target = tmp_path / "外部修改.aco"
    target.write_bytes(b"original")
    info = target.stat()
    with pytest.raises(AcoExistsError) as prompt:
        service.export(palette, target)
    if replace_file:
        other = tmp_path / "替换.aco"
        other.write_bytes(b"original")
        other.replace(target)
    else:
        target.write_bytes(b"modified")
    os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
    with pytest.raises(LibraryError, match="已变化"):
        service.export(palette, target, overwrite=True, existing=prompt.value)
    assert target.read_bytes() == (b"original" if replace_file else b"modified")
    assert not list(tmp_path.glob(".iris-*.tmp"))


@pytest.mark.parametrize("fault", ["fsync", "replace", "concurrent-new", "concurrent-replace"])
def test_write_failures_and_races_preserve_destination(
    library: Library, palette: PaletteTarget, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str,
) -> None:
    target = tmp_path / "试色.aco"
    if fault != "concurrent-new":
        target.write_bytes(b"original")

    def fail(*args: object) -> None:
        raise OSError("injected")

    def intervene(fd: int) -> None:
        target.write_bytes(b"changed by another application")

    if fault.startswith("concurrent"):
        monkeypatch.setattr(os, "fsync", intervene)
    else:
        monkeypatch.setattr(os, fault, fail)
    with pytest.raises(LibraryError):
        AcoExportService(library).export(palette, target, overwrite=fault != "concurrent-new")
    assert target.read_bytes() == (b"changed by another application" if fault.startswith("concurrent") else b"original")
    assert not list(tmp_path.glob(".iris-*.tmp"))


def test_reject_library_backup_and_unsafe_paths(library: Library, palette: PaletteTarget, tmp_path: Path) -> None:
    other = LibraryService().create(tmp_path / "另一个库")
    backup = tmp_path / "备份"
    backup.mkdir()
    (backup / "backup.json").write_text("{}", encoding="utf-8")
    eagle = tmp_path / "模拟.library"
    eagle.mkdir()
    targets = (
        library.root / "试色.aco", other.root / "assets" / "试色.aco",
        backup / "试色.aco", eagle / "试色.aco", tmp_path / "missing" / "试色.aco",
        tmp_path / "子目录" / ".." / "试色.aco", tmp_path / "error.txt",
        tmp_path / "CON.aco", tmp_path / "name:stream.aco", Path("relative.aco"),
    )
    for target in targets:
        with pytest.raises(LibraryError):
            AcoExportService(library).export(palette, target, overwrite=True)
    assert not list(tmp_path.rglob("*.aco"))
    assert not list(tmp_path.rglob(".iris-*.tmp"))


def test_reject_links(library: Library, palette: PaletteTarget, tmp_path: Path) -> None:
    real = tmp_path / "原始文件"
    real.write_bytes(b"keep")
    linked = tmp_path / "linked.aco"
    linked.hardlink_to(real)
    with pytest.raises(LibraryError):
        AcoExportService(library).export(palette, linked, overwrite=True)
    assert linked.read_bytes() == real.read_bytes() == b"keep"
    outside = tmp_path / "外部"
    outside.mkdir()
    alias = tmp_path / "链接"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(alias))
    else:
        alias.symlink_to(outside, target_is_directory=True)
    with pytest.raises(LibraryError):
        AcoExportService(library).export(palette, alias / "escape.aco")
    assert not list(outside.iterdir())


def test_filename_and_aco_bounds() -> None:
    assert aco_filename(" 黄昏.ACO ") == "黄昏.aco"
    for name in ("", "...", "..\\..\\越界", "NUL.xyz", "A:B|*?<>", "云🎨" * 500):
        filename = aco_filename(name)
        path = PureWindowsPath(filename)
        assert path.name == filename and not path.is_reserved() and path.suffix == ".aco"
        assert len(filename.encode("utf-8")) <= 255
    swatch = SavedSwatch(uuid4(), "#FFFFFF", "浅色", None)
    with pytest.raises(LibraryError, match="65,535"):
        _encode((swatch,) * 65536)
    with pytest.raises(LibraryError, match="名称"):
        _encode((replace(swatch, name="不合\0法"),))
