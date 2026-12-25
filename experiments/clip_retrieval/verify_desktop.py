"""Real Qt and model smoke test with a disposable library and generated inputs."""

import argparse
import os
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QApplication, QFileDialog

from iris.services import ImportService, LibraryService
from iris.ui.main_window import MainWindow

from .samples import samples


def wait_for(ready: Callable[[], bool]) -> None:
    if ready():
        return
    loop = QEventLoop()
    tick, timeout = QTimer(), QTimer()
    tick.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    tick.start(10)
    timeout.start(90000)
    loop.exec()
    tick.stop()
    timeout.stop()
    if not ready():
        raise TimeoutError("等待桌面任务超时。")


def verify(device: str, *, include_qwen: bool = False) -> None:
    app = QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        library = LibraryService().create(root / "临时插画库")
        cases = samples()
        for i, case in enumerate(cases):
            path = root / f"{i}.png"
            case.image.save(path)
            result = ImportService(library).import_file(path)
            assert result.status == "imported"

        window = MainWindow()
        ai = window.ai
        window.show()
        try:
            window.open_library(library.root)
            wait_for(lambda: window.model.rowCount() == len(cases))
            window.search.ai.click()
            ai.device.setCurrentIndex(ai.device.findData(device))
            models = ("chinese", "clip", "qwen") if include_qwen else ("chinese", "clip")
            for model in models:
                assert ai.model.findData(model) >= 0
                ai.model.setCurrentIndex(ai.model.findData(model))
                wait_for(ai.tasks.idle)
                app.processEvents()
                assert ai.index.isEnabled(), ai.status.text()
                ai.index.click()
                wait_for(lambda: ai.bar.value() > 0 or ai.tasks.idle())
                ai.cancel.click()
                wait_for(ai.tasks.idle)
                app.processEvents()
                assert ai.index.isEnabled() and "已停止" in ai.status.text(), ai.status.text()
                print(device, model, ai.status.text(), flush=True)
                ai.text.setText(cases[0].en if model == "clip" else cases[0].zh)
                assert ai.submit.isEnabled(), ai.status.text()
                ai.submit.click()
                wait_for(lambda: ai.tasks.idle() and not ai._action)
                wait_for(lambda: window.model.ranked or ai.status.objectName() == "aiError")
                assert window.model.ranked and window.model.rowCount() == len(cases), ai.status.text()
                assert ai.bar.value() == len(cases), ai.status.text()
                assert window.model.asset(0).image.name == "0.png"
                window.grid.setCurrentIndex(window.model.index(0))
                ai.similar.click()
                wait_for(lambda: window.model.rowCount() == len(cases) - 1)
                assert all(window.model.asset(i).image.name != "0.png" for i in range(len(cases) - 1))
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                    ai.file.click()
                wait_for(lambda: window.model.rowCount() == len(cases))
                assert window.model.asset(0).image.name == path.name
                print(device, model, ai.status.text(), "三种查询通过", flush=True)
                ai.clear.click()
                wait_for(lambda: not window.model.ranked and window.model.rowCount() == len(cases))
        finally:
            window.close()
            wait_for(lambda: not window.isVisible())
            app.processEvents()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--include-qwen", action="store_true")
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    verify(args.device, include_qwen=args.include_qwen)
