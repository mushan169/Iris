"""Try the real Iris palette workflow in a disposable, self-contained library."""

from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from experiments.model_benchmark.scenes import Scene, render
from iris.domain.library import Library
from iris.domain.saved_palettes import NewPalette
from iris.services import (
    FolderService, ImportService, LibraryService, MetadataPatch, MetadataService, PaletteService,
    SavedPaletteService,
)
from iris.ui.desktop_session import DesktopSession
from iris.ui.main_window import MainWindow

SUNSET = (
    ("日光", "#FFF3BA"), ("金帆", "#FDCE76"), ("霞光", "#D9856B"), ("晚霞", "#C76766"),
    ("远山", "#A9666C"), ("暗面", "#663E57"), ("倒影", "#372339"), ("深海", "#23233E"),
)


def _sunset(path: Path) -> None:
    """Five flat colors allow exact matches between the mock-up and the extractor."""
    with Image.new("RGB", (900, 540), "#D9856B") as scene:
        draw = ImageDraw.Draw(scene)
        draw.ellipse((518, 102, 746, 330), "#FFF3BA")
        draw.polygon([(0, 170), (356, 254), (455, 260), (623, 302), (828, 222), (900, 230),
                      (900, 360), (0, 360)], "#C76766")
        draw.rectangle((0, 300, 900, 540), "#FDCE76")
        for i in range(18):
            w, x, y = 145 - i * 5, 628 + 20 * (i % 3 - 1), 313 + i * 13
            draw.rectangle((x - w, y, x + w, y + 6), "#FFF3BA")
        for points in (
            [(0, 225), (127, 255), (324, 304), (0, 318)],
            [(900, 254), (805, 285), (754, 311), (900, 315)],
            [(230, 392), (458, 392), (396, 423), (268, 423)],
            [(352, 108), (352, 380), (249, 380)],
            [(363, 160), (445, 378), (363, 378)],
        ):
            draw.polygon(points, "#372339")
        draw.line((355, 118, 355, 400), "#372339", 6)
        for y in (431, 447, 458, 470):
            draw.line((224 + (y - 424) * 2, y, 441 - (y - 420) * 2, y), "#C76766", 5)
        scene.save(path)


def _create_example(root: Path) -> Library:
    library = LibraryService().create(root / "coast.irislib", "海岸写生 · 临时演示")
    importer = ImportService(library)
    metadata = MetadataService(library)
    folders = FolderService(library)
    beach = folders.create("海岸光影")
    times = [folders.create(name, beach.id) for name in ("晴空", "黄昏", "月夜")]
    for i, (name, subject, light) in enumerate((
        ("月夜灯塔", 2, 2), ("临海松林", 4, 0), ("日落小屋", 5, 1),
        ("碧海扬帆", 3, 0), ("晨跑", 0, 0), ("晚霞松影", 4, 1),
        ("晴日灯塔", 2, 0), ("月下松林", 4, 2), ("海边木屋", 5, 0),
        ("暮色灯塔", 2, 1), ("海上月光", 3, 2), ("临风起舞", 1, 0),
    )):
        path = root / f"{name}.png"
        with render(Scene(subject, light, i % 3, i % 2)) as scene:
            scene.save(path)
        imported = importer.import_file(path).operation.asset
        folders.add_assets(times[light].id, [imported.id])
        if name == "临风起舞":
            metadata.update([imported.id], MetadataPatch(
                author="Iris", note="海风吹起裙摆，留意逆光下的轮廓。", rating=4,
                source_url="https://example.com/art/coast/afternoon?view=illustration&n=2#colors",
                add_tags=("动态", "海岸", "冷暖对比"),
            ))
    source = root / "落日归帆.png"
    _sunset(source)
    asset = importer.import_file(source).operation.asset
    folders.add_assets(times[1].id, [asset.id])
    metadata.update([asset.id], MetadataPatch(
        source_url="https://example.com/coast", rating=5, add_tags=("日落", "海岸"),
    ))
    # Prepare the disposable examples before launching Qt so the palette
    # manager can search all thirteen pictures immediately.
    colors_service = PaletteService(library)
    if any(result.error for result in colors_service.index_pending()):
        raise RuntimeError("无法提取临时演示图的色板。")
    extracted = {color.hex for color in colors_service.ensure(asset.id)}
    palettes = SavedPaletteService(library)
    for group, name, colors in (
        ("未分组", "春日", "EED9C4 B5CEA5 9EBFAD 789188 6D7C6E 566664"),
        ("角色练习", "暖肤色", "FFEBD4 FBC9A2 EF937A C37068 A94E58 9A5051 794B45 513643 31293C"),
        ("角色练习", "蓝灰阴影", "C4D9ED 9BAFCA 667899 2F3A5A 292846"),
        ("海岸光影", "海雾", "F3EFE6 C5D4D8 A0BEC8 6894AD 406681 284762 1E3949"),
    ):
        catalog = palettes.create_palette(NewPalette(name, group))
        for value in colors.split():
            catalog = palettes.add_color(catalog.current, value)

    catalog = palettes.create_palette(NewPalette("黄昏", "海岸光影"))
    for name, value in SUNSET:
        if value in extracted:
            catalog = palettes.collect(asset.id, (value,), catalog.current.id).catalog
            catalog = palettes.rename_color(catalog.current, catalog.swatches[-1].id, name)
        else:
            catalog = palettes.add_color(catalog.current, value, name)
    return library


class _PreviewWindow(MainWindow):
    """Keep both the menu and its shortcuts away from personal libraries."""

    def __init__(self, session: DesktopSession) -> None:
        super().__init__(session=session)
        for action in (self.header.open, self.header.create, self.header.restore):
            action.setEnabled(False)
        self.model.page_loaded.connect(self._start_preview)

    def choose_library(self, create: bool) -> None:
        self._notice("调色盘演示只使用临时素材库。退出后清空演示数据。")

    def _start_preview(self, total: int) -> None:
        self.model.page_loaded.disconnect(self._start_preview)
        if total:
            self._notice("临时演示 · 退出后清空，喜欢的配色请先导出")
            self.grid.setCurrentIndex(self.model.index(0))
            self.folders.palettes.click()


def main() -> int:
    with TemporaryDirectory(prefix="iris-palette-") as folder:
        root = Path(folder)
        library = _create_example(root)
        session = DesktopSession(root / "preview.ini")
        if not session.remember(library):
            raise RuntimeError("无法初始化临时演示设置。")
        app = QApplication([])
        window = _PreviewWindow(session)
        window.show()
        return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
