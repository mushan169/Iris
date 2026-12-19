"""Validate grid and file drops on the board viewport, in viewport coordinates."""

from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QLabel

from iris.domain.library import Library
from iris.services.boards import MAX_BOARD_ITEMS
from iris.ui.drops import local_paths
from iris.ui.grid import ASSET_MIME

if TYPE_CHECKING:
    from iris.ui.boards import BoardDialog
    from iris.ui.main_window import MainWindow


class BoardDrops(QObject):
    def __init__(self, window: "MainWindow", dialog: "BoardDialog", library: Library) -> None:
        super().__init__(dialog)
        self.window = window
        self.dialog = dialog
        self.library = library
        canvas = dialog.canvas
        self.hint = QLabel(canvas)
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hint.setStyleSheet("""
            background: #393153; color: #f3edff; border: 1px solid #bfadff;
            padding: 7px 12px; font-weight: 600; border-radius: 7px;
        """)
        self.hint.hide()
        canvas.setAcceptDrops(True)
        canvas.viewport().setAcceptDrops(True)
        canvas.viewport().installEventFilter(self)
        canvas.installEventFilter(self)
        dialog.setAcceptDrops(True)
        dialog.installEventFilter(self)
        window.grid.drag_finished.connect(self.hint.hide)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.DragLeave:
            self.hint.hide()
            event.accept()
            return True
        if not isinstance(event, QDropEvent):
            return False
        event.ignore()
        if not self._receive(watched, event) or event.type() == QEvent.Type.Drop:
            self.hint.hide()
        return True

    def _receive(self, watched: QObject, event: QDropEvent) -> bool:
        board, window = self.dialog, self.window
        if (window._busy or window.boards is not board or window.model.library is not self.library
                or board.busy or not board.board or not board.isEnabled()
                or not event.possibleActions() & Qt.DropAction.CopyAction):
            return False
        grid = window.grid
        ids: tuple[UUID, ...] = ()
        paths: list[Path] = []
        if event.mimeData().hasFormat(ASSET_MIME):
            drag = grid.active_drag
            if (event.source() is not grid or not drag or drag.library is not self.library
                    or window.model.trashed or event.mimeData().data(ASSET_MIME) != drag.token):
                return False
            ids = drag.ids
        elif event.source() is None and event.mimeData().hasUrls():
            paths = local_paths(event)
        count = len(ids) + len(paths)
        if not count:
            return False
        canvas = board.canvas
        point = event.position().toPoint()
        if watched is not canvas.viewport():
            point = canvas.viewport().mapFrom(watched, point)
        if not canvas.viewport().rect().contains(point):
            return False
        full = len(canvas.pieces) + count > MAX_BOARD_ITEMS
        if event.type() != QEvent.Type.Drop:
            label = "放到参考板" if ids else "导入当前库并放到参考板"
            self.hint.setText(f"每块参考板最多 {MAX_BOARD_ITEMS} 张" if full else f"{label}  ·  {count} 张")
            self.hint.adjustSize()
            self.hint.move((canvas.width() - self.hint.width()) // 2, 12)
            self.hint.show()
            self.hint.raise_()
        elif not full:
            center = canvas.mapToScene(point)
            if ids:
                board.place(ids, center)
            else:
                window.import_paths(paths, board_point=center)
        if not full:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        elif event.type() == QEvent.Type.DragEnter:
            # Keep receiving leave events to remove the capacity hint.
            event.setDropAction(Qt.DropAction.IgnoreAction)
            event.accept()
        return True
