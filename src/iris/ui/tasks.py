"""Dispatch blocking service calls. Deliver their results to Qt receivers."""

from collections.abc import Callable

from PySide6.QtCore import QObject, QThreadPool, Signal
from PySide6.QtGui import QImage, QPixmap

from iris.domain.library import LibraryError
from iris.services import Raster


class Tasks(QObject):
    finished = Signal(object, object, str)

    def __init__(self, parent: QObject, workers: int = 1) -> None:
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(workers)

    def start(self, key: object, work: Callable[[], object], priority: int = 0) -> None:
        def run() -> None:
            try:
                value = work()
            except LibraryError as error:
                self.finished.emit(key, None, str(error))
            except Exception:
                # Never leak local paths from an exception into the interface.
                self.finished.emit(key, None, "操作失败，请检查素材库后重试。")
            else:
                self.finished.emit(key, value, "")

        self.pool.start(run, priority)


def pixmap(image: Raster) -> QPixmap:
    """Wrap the worker's RGBA buffer only when it reaches the GUI thread."""
    return QPixmap.fromImage(QImage(
        image.rgba, image.width, image.height, image.width * 4, QImage.Format.Format_RGBA8888
    ))
