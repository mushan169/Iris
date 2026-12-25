"""Windowed entry point and an opt-in smoke check for the frozen application."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from iris.main import main


def _round_trip(root: Path) -> Path:
    """Exercise the installed base services before starting the Qt event loop."""
    from PIL import Image

    from iris.domain.library import LibraryError
    from iris.services import (
        AcoExportService, AssetQuery, AssetService, BackupService, Board, BoardItem,
        BoardService, ColorFilter, FolderService, ImageService, ImportService, LibraryService,
        MetadataPatch, MetadataService, NewPalette, PaletteService, SavedPaletteService,
        SmartFolderService, TrashService,
    )

    library = LibraryService().create(root / "测试库")
    folder = FolderService(library).create("光影")
    importer = ImportService(library)
    originals = []
    for name, color in (("合成图.png", "#4D82A8"), ("草稿.jpg", "#458280")):
        source = root / name
        with Image.new("RGB", (64, 32), color) as image:
            image.paste("#F0A060", (48, 0, 64, 32))
            image.save(source)
        result = importer.import_file(source, folder_id=folder.id)
        if result.status != "imported" or result.operation is None:
            raise RuntimeError("Import failed")
        originals.append(result.operation.asset)
    first, second = originals
    metadata = MetadataService(library)
    metadata.update([first.id], MetadataPatch(rating=4, add_tags=("落日",), source_url="合成图"))
    saved = metadata.read([first.id])
    thumbnail = ImageService(library).thumbnail(first.id)
    colors = PaletteService(library).ensure(first.id)
    if [(c.hex, c.weight) for c in colors] != [("#4D82A8", 0.75), ("#F0A060", 0.25)]:
        raise RuntimeError("Palette extraction failed")
    query = AssetQuery(rating=4, tag="落日", color=ColorFilter(colors[0].hex, 0))
    rule = SmartFolderService(library).create("海岸", query, folder_id=folder.id)
    catalog = SavedPaletteService(library).collect(
        first.id, tuple(c.hex for c in colors), NewPalette("海边", "练习"),
    ).catalog
    if catalog.current is None or catalog.current.count != 2:
        raise RuntimeError("Saving swatches failed")
    aco = AcoExportService(library).export(catalog.current, root / "海边.aco").read_bytes()
    if not aco.startswith(b"\x00\x01\x00\x02"):
        raise RuntimeError("ACO export failed")
    board = BoardService(library).save(Board(uuid4(), "构图", 0, (
        BoardItem(uuid4(), first.id, 10, 20, 1, 15, 0, stretch_x=-1.5),
        BoardItem(uuid4(), second.id, 40, 15, 1, 0, 1),
    )))
    TrashService(library).move_to_trash([second.id])
    backups = BackupService()
    archive = root / "备份"
    report = backups.create(library, archive)
    if report.count != 2 or backups.verify(archive) != report:
        raise RuntimeError("Backup verification failed")
    occupied = root / "非空目录"
    occupied.mkdir()
    marker = occupied / "保留.txt"
    marker.write_bytes(b"keep")
    try:
        backups.restore(archive, occupied)
    except LibraryError:
        if list(occupied.iterdir()) != [marker] or marker.read_bytes() != b"keep":
            raise RuntimeError("Non-empty destination changed")
    else:
        raise RuntimeError("Non-empty destination accepted")

    restored = backups.restore(archive, root / "恢复")
    copy = LibraryService().open(restored.root)
    if (copy.id != library.id or MetadataService(copy).read([first.id]) != saved
            or SmartFolderService(copy).list_assets(rule.id).items != (first,)
            or ImageService(copy).thumbnail(first.id) != thumbnail):
        raise RuntimeError("Restored metadata, filter or thumbnail mismatch")
    if (SavedPaletteService(copy).catalog(catalog.current.id) != catalog
            or AcoExportService(copy).export(catalog.current, root / "重导.aco").read_bytes() != aco):
        raise RuntimeError("Restored palette or ACO mismatch")
    if (AssetService(copy).get_asset(second.id, trashed=True) is None
            or BoardService(copy).get(board.id).items[1].status != "trashed"):
        raise RuntimeError("Trash entry or board placeholder missing")
    TrashService(copy).restore([second.id])
    if BoardService(copy).get(board.id) != board:
        raise RuntimeError("Restored board mismatch")
    for asset in originals:
        if (copy.root / asset.image.relative_path).read_bytes() != (root / asset.image.name).read_bytes():
            raise RuntimeError("Restored original differs from source")
    return copy.root


def smoke_test() -> None:
    """Use only disposable synthetic data. Run in a fresh process per check."""
    from PySide6.QtCore import QLibraryInfo, QTimer, QTranslator
    from PySide6.QtWidgets import QApplication

    from iris.ui.main_window import MainWindow

    with TemporaryDirectory(prefix="Iris-") as work:
        restored = _round_trip(Path(work))

        app = QApplication(["Iris", "-platform", "offscreen"])
        translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if not QTranslator().load("qtbase_zh_CN", translations):
            raise RuntimeError("Chinese translations missing")
        window = MainWindow()
        window.show()
        window.open_library(restored)

        def preview() -> None:
            if window.model.rowCount() == 2 and not window.preview.isVisible():
                window.preview.show_row(0)
            if window.preview.isVisible() and window.preview.actual.isEnabled():
                if window.preview.row == 0:
                    window.preview.show_row(1)
                    return
                timer.stop()
                window.close()

        timer = QTimer()
        timer.timeout.connect(preview)
        timer.start(30)
        QTimer.singleShot(15000, lambda: app.exit(1))
        if app.exec() or timer.isActive():
            raise RuntimeError("Opening restored preview failed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--smoke-test"]:
        smoke_test()
    else:
        raise SystemExit(main())
