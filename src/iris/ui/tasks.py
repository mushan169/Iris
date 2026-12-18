"""Dispatch blocking service calls. Deliver their results to Qt receivers."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial

from PySide6.QtCore import QObject, QThreadPool, Signal
from PySide6.QtGui import QImage, QPixmap

from iris.domain.library import LibraryError
from iris.services import Raster


class _TaskQueue(QObject):
    finished = Signal(object, object, str)

    def _run(self, key: object, work: Callable[[], object]) -> None:
        try:
            value = work()
        except LibraryError as error:
            self.finished.emit(key, None, str(error))
        except Exception:
            # Never leak local paths from an exception into the interface.
            self.finished.emit(key, None, "操作失败，请检查素材库后重试。")
        else:
            self.finished.emit(key, value, "")


class Tasks(_TaskQueue):
    def __init__(self, parent: QObject, workers: int = 1) -> None:
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(workers)

    def start(self, key: object, work: Callable[[], object], priority: int = 0) -> None:
        self.pool.start(partial(self._run, key, work), priority)


class ModelTasks(_TaskQueue):
    """Keep Python thread-local state across GPU calls, including after cancellation."""

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="iris-model")
        self._last: Future[None] | None = None

    def start(self, key: object, work: Callable[[], object]) -> None:
        self._last = self._worker.submit(self._run, key, work)

    def idle(self) -> bool:
        return self._last is None or self._last.done()

    def shutdown(self) -> None:
        # The last queued call releases the model. The window waits via a timer.
        self._worker.shutdown(wait=False)


def pixmap(image: Raster) -> QPixmap:
    """Wrap the worker's RGBA buffer only when it reaches the GUI thread."""
    return QPixmap.fromImage(QImage(
        image.rgba, image.width, image.height, image.width * 4, QImage.Format.Format_RGBA8888
    ))
