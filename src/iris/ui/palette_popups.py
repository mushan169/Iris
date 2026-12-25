"""Rounded popups shared by the palette manager and the inspector."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import QComboBox, QListView, QMenu, QStyledItemDelegate, QWidget

from iris.ui.style import icon
from iris.ui.theme import themed_style


def _transparent_window(widget: QWidget) -> None:
    # Qt uses separate native windows for menus and for the combo's list.
    # Leave the area outside the styled border transparent on Windows too.
    widget.setWindowFlag(Qt.WindowType.FramelessWindowHint)
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)


class PaletteMenu(QMenu):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        _transparent_window(self)
        self.setObjectName("palettePopup")
        themed_style(self, """
            QMenu#palettePopup {
                background: #292a32; border: 1px solid #494a56; border-radius: 12px;
                padding: 6px; color: #f3f3f7;
            }
            QMenu#palettePopup::item { padding: 9px 26px; border-radius: 7px; }
            QMenu#palettePopup::item:selected { background: #48425e; }
            QMenu#palettePopup::item:disabled { color: #858795; }
            QMenu#palettePopup::separator { margin: 4px 8px; height: 1px; background: #40414c; }
        """)


class PaletteGroupBox(QComboBox):
    def __init__(self) -> None:
        super().__init__()
        self._arrow = icon("down", "#c6c3da")
        view = QListView()
        view.setItemDelegate(QStyledItemDelegate(view))
        self.setView(view)
        popup = view.window()
        _transparent_window(popup)
        popup.setObjectName("paletteGroupPopup")
        # Fusion draws the popup frame separately from the styled list view.
        popup.setStyleSheet("QFrame#paletteGroupPopup { background: transparent; border: none; }")
        themed_style(self, """
            QComboBox::drop-down { background: transparent; border: none; width: 26px; }
            QComboBox::down-arrow { image: none; }
            QComboBox QListView {
                background: #292a32; border: 1px solid #494a56; border-radius: 11px;
                padding: 5px; outline: none;
            }
            QComboBox QListView::item { padding: 5px 8px; min-height: 24px; border-radius: 6px; }
            QComboBox QListView::item:selected, QComboBox QListView::item:hover {
                background: #48425e; color: #f3f3f7;
            }
        """)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        with QPainter(self) as painter:
            self._arrow.paint(painter, self.width() - 24, (self.height() - 16) // 2, 16, 16)
