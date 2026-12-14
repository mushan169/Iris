"""Iris desktop startup window."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QVBoxLayout, QWidget

from iris import __version__


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"Iris {__version__}")
        self.resize(1000, 640)
        central = QWidget()
        layout = QVBoxLayout(central)
        label = QLabel(
            "Iris · 智能视觉资产管理系统\n\n"
            "M1 · 基础素材管理\n"
            "目前可通过 Python 接口创建素材库和批量导入图片"
        )
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        self.setCentralWidget(central)
        self.statusBar().showMessage("开发版本 · v0.0.1")


def run_gui() -> int:
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    return app.exec()
