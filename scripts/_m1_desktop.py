"""Exercise the actual desktop import, pagination and preview paths in one fresh process."""

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from math import ceil
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QEventLoop, QModelIndex, Qt, QTimer
from PySide6.QtWidgets import QApplication, QListView

from iris.domain.assets import Asset
from iris.domain.library import Library
from iris.services import ImportProgress, ImportReport
from iris.ui.main_window import MainWindow


@dataclass
class Session:
    library: Library
    assets: list[Asset]
    report: ImportReport | None
    metrics: dict[str, float | int]


def wait_for(ready: Callable[[], bool], label: str, seconds: int = 30) -> None:
    """Keep Qt processing events. Raise timeouts outside the Qt callback."""
    loop = QEventLoop()
    poll, timeout = QTimer(), QTimer()
    poll.setTimerType(Qt.TimerType.PreciseTimer)
    poll.timeout.connect(lambda: loop.quit() if ready() else None)
    timeout.timeout.connect(loop.quit)
    poll.start(5)
    timeout.start(seconds * 1000)
    loop.exec()
    poll.stop()
    timeout.stop()
    if not ready():
        raise TimeoutError(f"Timed out waiting for {label}")


def import_batch(
    window: MainWindow, source: Path, metrics: dict[str, float | int]
) -> tuple[ImportReport, float]:
    progress: list[ImportProgress] = []
    finished: list[tuple[object, str, float]] = []
    ticks: list[float] = []

    def record(key: str, result: object, error: str) -> None:
        if key == "import":
            finished.append((result, error, perf_counter()))

    def observe(item: ImportProgress) -> None:
        progress.append(item)
        if item.processed % 250 == 0:
            print(f"Processed {item.processed}/{item.total}", file=sys.stderr, flush=True)

    window.tasks.finished.connect(record, Qt.ConnectionType.QueuedConnection)
    window.progress.connect(observe, Qt.ConnectionType.QueuedConnection)
    heartbeat = QTimer()
    heartbeat.setTimerType(Qt.TimerType.PreciseTimer)
    heartbeat.timeout.connect(lambda: ticks.append(perf_counter()))
    start = perf_counter()
    heartbeat.start(20)
    # Answer the first duplicate prompt as a user would, for this batch only.
    def reuse_duplicates(_: object) -> None:
        if window.import_dialog:
            window.import_dialog.repeat.setChecked(True)
            window.import_dialog.confirm.click()

    window.conflict.connect(reuse_duplicates, Qt.ConnectionType.QueuedConnection)
    window.import_paths([source])
    wait_for(lambda: bool(finished), "batch completion", seconds=900)
    heartbeat.stop()
    report, error, end = finished[0]
    if not isinstance(report, ImportReport) or report.cancelled:
        raise RuntimeError(f"Import did not finish: {error}")
    if len(progress) != report.total or len(report.results) != report.total or any(
        item.processed != i or item.total != report.total or item.result != report.results[i - 1]
        for i, item in enumerate(progress, 1)
    ):
        raise RuntimeError("Progress and final import report disagree")
    times = [start, *(t for t in ticks if t <= end), end]
    intervals = sorted(1000 * (b - a) for a, b in zip(times, times[1:]))
    metrics.update(
        import_s=round(end - start, 4),
        progress_events=len(progress),
        timer_ticks=len(times) - 2,
        timer_gap_p95_ms=round(intervals[ceil(0.95 * len(intervals)) - 1], 2),
        timer_gap_max_ms=round(intervals[-1], 2),
    )
    return report, end


def _visible_end(grid: QListView, first: int) -> int:
    """Count complete cells in display order, using the view's actual layout."""
    viewport = grid.viewport().rect()
    model = grid.model()
    for row in range(first, model.rowCount()):
        rect = grid.visualRect(model.index(row))
        if not viewport.contains(rect):
            # Even a cell taller than the viewport must be visited.
            return row + 1 if row == first and viewport.intersects(rect) else row
    return model.rowCount()


def run_desktop(root: Path, count: int, source: Path | None) -> Session:
    os.environ["QT_SCALE_FACTOR"] = "1"
    app = QApplication(["Iris", "-platform", "offscreen"])
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow()
    # A temporary benchmark library should never occupy the user's extension port.
    window.chrome_drop.port = 0
    model, grid = window.model, window.grid
    ready: set[int] = set()
    errors: list[str] = []
    pages: list[int] = []
    metrics: dict[str, float | int] = {}

    def image_ready(first: QModelIndex, last: QModelIndex) -> None:
        for row in range(first.row(), last.row() + 1):
            reason = model.index(row).data(Qt.ItemDataRole.UserRole)
            if reason:
                errors.append(reason)
            ready.add(row)

    model.dataChanged.connect(image_ready)
    model.failed.connect(errors.append)
    model.page_loaded.connect(pages.append)
    window.show()
    try:
        start = perf_counter()
        window.open_library(root, create=source is not None)
        wait_for(window.header.isEnabled, "library")
        if not model.library:
            raise RuntimeError(window.footer.message.text())
        if not pages:
            wait_for(lambda: bool(pages or errors), "first page")
        metrics["open_page_ms"] = round(1000 * (perf_counter() - start), 2)
        report = None
        if source is not None:
            pages.clear()
            report, start = import_batch(window, source, metrics)
            if not pages:
                wait_for(lambda: bool(pages or errors), "first page after import")
        if errors or model.total != count:
            raise RuntimeError(f"Expected {count} assets, got {model.total}: {errors[:1]}")

        # Only painting should request thumbnails. Each screen may have a different capacity.
        first = 0
        while first < count:
            if first >= model.rowCount():
                grid.scrollToBottom()
                wait_for(lambda: model.rowCount() > first or bool(errors), f"page containing {first}")
                if errors:
                    raise RuntimeError(errors[0])
            grid.scrollTo(model.index(first), QListView.ScrollHint.PositionAtTop)
            loaded = model.rowCount()
            stop = _visible_end(grid, first)
            if stop == first:
                raise RuntimeError(f"Grid failed to reveal item {first}")
            wait_for(lambda: ready.issuperset(range(first, stop)) or model.rowCount() != loaded or bool(errors),
                     f"thumbnails {first}..{stop - 1}")
            if errors:
                raise RuntimeError(errors[0])
            if model.rowCount() != loaded:
                # An incoming page can reflow the last row. Measure this screen again.
                continue
            if first == 0:
                metrics["first_tiles"] = stop
                metrics["first_tiles_ms"] = round(1000 * (perf_counter() - start), 2)
            first = stop
        metrics.update(grid_s=round(perf_counter() - start, 4), pages=len(pages), tiles=len(ready))
        if any(total != count for total in pages) or model.rowCount() != count:
            raise RuntimeError("Page count changed while browsing")
        assets = [model.asset(i) for i in range(count)]
        preview_rows = {asset.image.format: i for i, asset in enumerate(assets)}
        if set(preview_rows) != {"JPEG", "PNG", "WEBP", "BMP"}:
            raise RuntimeError("Expected all four supported formats")
        # Keep the M1 read-only preview check independent of the inspector's
        # delayed palette writes. The full database signature must stay identical.
        window.footer.inspector.setChecked(False)
        window.preview.inspector.setChecked(False)
        for row in preview_rows.values():
            window.preview.show_row(row)
            wait_for(window.preview.actual.isEnabled, f"preview {row}")
            rect = window.preview.canvas.sceneRect()
            info = assets[row].image
            if (rect.width(), rect.height()) != (info.width, info.height):
                raise RuntimeError("Original preview size mismatch")
        metrics["previews"] = len(preview_rows)
        window.preview.reject()
        return Session(model.library, assets, report, metrics)
    finally:
        window.close()
        wait_for(lambda: not window.isVisible(), "desktop shutdown")
        app.processEvents()
