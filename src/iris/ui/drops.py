"""Resolve drop destinations once per pointer position, without changing navigation."""

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QLabel, QWidget

from iris.domain.folders import Folder
from iris.domain.library import Library, LibraryError
from iris.ui.browser_drop import (
    BrowserLinkDialog, clip_text_format, extension_text, is_web_drop, snapshot, snapshot_clip,
)
from iris.ui.grid import ASSET_MIME

if TYPE_CHECKING:
    from iris.ui.main_window import MainWindow


def local_paths(event: QDropEvent) -> list[Path]:
    paths = []
    for url in event.mimeData().urls():
        # A file:////host/share URL can have an empty host but a UNC path.
        local = url.toLocalFile()
        if not url.isLocalFile() or url.host() or local.startswith(("//", "\\\\")):
            return []
        path = Path(local)
        if not path.is_absolute():
            return []
        paths.append(path)
    return paths


@dataclass(frozen=True, slots=True)
class _Target:
    folder: Folder | None
    rect: QRect
    sidebar: bool = False


class DropController(QObject):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window
        self._tree = window.folders.tree
        self._library: Library | None = None
        self._internal = False
        self._append = False
        self._position = QPoint()
        self._hovered: UUID | None = None
        self._expand = QTimer(self, singleShot=True, interval=600)
        self._expand.timeout.connect(self._expand_row)
        self._scroll = QTimer(self, interval=120)
        self._scroll.timeout.connect(self._scroll_tree)
        self._step = 0

        self.outline = QWidget(window)
        self.outline.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.outline.setStyleSheet(
            "background: rgba(191, 173, 255, 18); border: 2px solid #bfadff; border-radius: 6px;"
        )
        self.hint = QLabel(window)
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setStyleSheet("""
            QLabel { padding: 7px 12px; color: #f3edff; background: #393153;
                     border: 1px solid #bfadff; font-weight: 600; border-radius: 7px; }
            QLabel[blocked="true"] { color: #ffd9cf; background: #462d33; border-color: #de9e8f; }
        """)
        for widget in (self.hint, self.outline):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            widget.hide()
        window.grid.drag_finished.connect(self.clear)
        window.model.modelAboutToBeReset.connect(self.clear)
        self._tree.model().modelAboutToBeReset.connect(self.clear)

    def clear(self) -> None:
        self._library = None
        self._hovered = None
        self._expand.stop()
        self._scroll.stop()
        self.outline.hide()
        self.hint.hide()

    def _valid(self, event: QDropEvent) -> bool:
        window = self.window
        if (window._busy or window.folders.resources.isChecked()
                or not self._library or self._library is not window.model.library
                or not event.possibleActions() & Qt.DropAction.CopyAction):
            return False
        mime = event.mimeData()
        if self._internal:
            drag = window.grid.active_drag
            return (
                event.source() is window.grid and drag is not None and not window.model.trashed
                and drag.library is self._library and mime.data(ASSET_MIME) == drag.token
            )
        return (event.source() is None and not mime.hasFormat(ASSET_MIME)
                and (mime.hasUrls() or bool(clip_text_format(mime)) or is_web_drop(mime)))

    def enter(self, event: QDragEnterEvent) -> None:
        self.clear()
        self._library = self.window.model.library
        self._internal = event.mimeData().hasFormat(ASSET_MIME)
        if not self._valid(event) or (
            not self._internal and not local_paths(event) and not is_web_drop(event.mimeData())
            and extension_text(event.mimeData()) is None
        ):
            self.clear()
            event.ignore()
            return
        # Qt only sends subsequent moves if the top-level window accepts entry.
        # A drag from the grid starts outside any valid folder.
        self._append = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        target = self._show(event.position().toPoint())
        event.setDropAction(Qt.DropAction.CopyAction if target else Qt.DropAction.IgnoreAction)
        event.accept()

    def move(self, event: QDragMoveEvent) -> None:
        self._append = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if not self._valid(event):
            self.clear()
            event.ignore()
        elif self._show(event.position().toPoint()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def leave(self, event: QDragLeaveEvent) -> None:
        self.clear()
        event.accept()

    def drop(self, event: QDropEvent) -> None:
        target = self._target(event.position().toPoint()) if self._valid(event) else None
        self.clear()
        event.ignore()
        if target is None:
            return
        if self._internal:
            drag = self.window.grid.active_drag
            if not drag or not target.folder:
                return
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.window.add_dropped_assets(target.folder.id, drag.ids)
            else:
                self.window.move_assets(target.folder.id, drag.ids)
        else:
            paths = local_paths(event)
            folder_id = target.folder.id if target.folder else None
            mime = event.mimeData()
            clip = extension_text(mime)
            if clip is not None:
                if paths or (mime.hasUrls() and not is_web_drop(mime)):
                    self.window._notice("请单独拖入一张扩展图片。")
                    return
                try:
                    source = snapshot_clip(*clip)
                except LibraryError as exc:
                    self.window._notice(str(exc))
                    return
                self.window.import_web_image(source, None, folder_id)
            elif paths and (len(paths) != 1 or not mime.hasHtml() or paths[0].suffix.lower() == ".irisclip"):
                self.window.import_paths(paths, folder_id=folder_id)
            elif paths or is_web_drop(mime):
                try:
                    image, payload = snapshot(mime, paths[0] if paths else None)
                except LibraryError as exc:
                    self.window._notice(str(exc))
                    return
                if payload is None and not image.inline:
                    name = target.folder.name if target.folder else "全部素材"
                    BrowserLinkDialog(self.window, image, folder_id, name).open()
                elif paths and not image.credit.source_url:
                    self.window.import_paths(paths, folder_id=folder_id)
                else:
                    self.window.import_web_image(image, payload, folder_id)
            else:
                return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def _rect(self, widget: QWidget) -> QRect:
        if not widget.isVisible() or not widget.isEnabled():
            return QRect()
        return QRect(widget.mapTo(self.window, QPoint()), widget.size())

    def _target(self, point: QPoint) -> _Target | None:
        viewport = self._tree.viewport()
        area = self._rect(viewport)
        if area.contains(point):
            item = self._tree.itemAt(point - area.topLeft())
            if not item or item.isDisabled():
                return None
            folder = item.data(0, Qt.ItemDataRole.UserRole)
            if not isinstance(folder, Folder):
                return None
            row = self._tree.visualItemRect(item)
            row.setLeft(0)
            row.setRight(viewport.width() - 1)
            bounds = row.intersected(viewport.rect()).translated(area.topLeft())
            return _Target(folder, bounds, sidebar=True)
        if self._internal:
            return None
        panel = self.window.folders
        all_assets = self._rect(panel.all_assets)
        if all_assets.contains(point):
            return _Target(None, all_assets, sidebar=True)
        area = self._rect(self.window.stack)
        if (
            area.contains(point) and not panel.smart.active and not panel.in_trash
            and not self.window.model.trashed and self.window.model.folder_id == panel.folder_id
            and self.window.stack.currentWidget() != self.window.loading
        ):
            return _Target(self._tree.selected_folder(), area)
        return None

    def _show(self, point: QPoint) -> _Target | None:
        self._position = point
        target = self._target(point)
        self._hover(target)
        if target:
            action = "导入到"
            if self._internal:
                action = "添加到" if self._append else "移动到"
            name = target.folder.name if target.folder else "全部素材"
            text = f"{action} {name}"
            self.outline.setGeometry(target.rect)
            self.outline.show()
            self.outline.raise_()
        else:
            self.outline.hide()
            text = "此处不能放置素材"
        if self.hint.property("blocked") != (target is None):
            self.hint.setProperty("blocked", target is None)
            self.hint.style().unpolish(self.hint)
            self.hint.style().polish(self.hint)
        self.hint.setText(self.hint.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 340))
        self.hint.adjustSize()
        if not target:
            corner = point + QPoint(16, -self.hint.height() - 12)
        elif target.sidebar:
            corner = QPoint(target.rect.right() + 12, target.rect.center().y() - self.hint.height() // 2)
        else:
            corner = QPoint(target.rect.center().x() - self.hint.width() // 2, target.rect.top() + 12)
        self.hint.move(
            min(corner.x(), self.window.width() - self.hint.width() - 8),
            max(8, min(corner.y(), self.window.height() - self.hint.height() - 8)),
        )
        self.hint.show()
        self.hint.raise_()
        return target

    def _hover(self, target: _Target | None) -> None:
        hovered = target.folder.id if target and target.sidebar and target.folder else None
        if hovered != self._hovered:
            self._hovered = hovered
            self._expand.stop()
            item = self._tree.items.get(hovered) if hovered else None
            if item and item.childCount() and not item.isExpanded():
                self._expand.start()
        area = self._rect(self._tree.viewport())
        self._step = 0
        if area.contains(self._position):
            if self._position.y() <= area.top() + 14:
                self._step = -1
            elif self._position.y() >= area.bottom() - 14:
                self._step = 1
        if not self._step:
            self._scroll.stop()
        elif not self._scroll.isActive():
            self._scroll.start()

    def _expand_row(self) -> None:
        item = self._tree.items.get(self._hovered) if self._hovered else None
        if item:
            item.setExpanded(True)
            self._show(self._position)

    def _scroll_tree(self) -> None:
        bar = self._tree.verticalScrollBar()
        before = bar.value()
        bar.setValue(before + self._step * bar.singleStep())
        self._show(self._position)
        if bar.value() == before:
            self._scroll.stop()
