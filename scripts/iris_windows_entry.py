"""Windowed entry point and an opt-in smoke check for the frozen application."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from iris.main import main


def smoke_test() -> None:
    """Use only disposable synthetic data. Run in a fresh process per check."""
    from PIL import Image
    from PySide6.QtCore import QLibraryInfo, QTimer, QTranslator
    from PySide6.QtWidgets import QApplication

    from iris.services import ImportService, LibraryService
    from iris.services.backup import BackupService
    from iris.ui.main_window import MainWindow

    with TemporaryDirectory(prefix="Iris-") as work:
        root = Path(work)
        source = root / "合成图.png"
        with Image.new("RGB", (64, 32), "#4d82a8") as image:
            image.save(source)
        library = LibraryService().create(root / "测试库")
        if ImportService(library).import_file(source).status != "imported":
            raise RuntimeError("Import failed")
        backups = BackupService()
        archive, restored = root / "备份", root / "恢复"
        backups.create(library, archive)
        if backups.verify(archive).count != 1:
            raise RuntimeError("Backup verification failed")
        backups.restore(archive, restored)

        app = QApplication(["Iris", "-platform", "offscreen"])
        translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if not QTranslator().load("qtbase_zh_CN", translations):
            raise RuntimeError("Chinese translations missing")
        window = MainWindow()
        window.show()
        window.open_library(restored)

        def preview() -> None:
            if window.model.rowCount() == 1 and not window.preview.isVisible():
                window.preview.show_row(0)
            if window.preview.isVisible() and window.preview.actual.isEnabled():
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
