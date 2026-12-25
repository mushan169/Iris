"""Browser toolbar, empty states, and import status."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QMouseEvent, QPainter, QPaintEvent, QPen, QResizeEvent
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton, QSlider, QVBoxLayout, QWidget,
)

from iris.ui.style import icon, illustration
from iris.ui.theme import ui_color


def restore_text(control: QLineEdit, value: str) -> None:
    """Avoid silently narrowing a saved value to Qt's default UTF-16 length."""
    if 2 * len(value) > control.maxLength():
        control.setMaxLength(2 * len(value))
    control.setText(value)


def button(text: str, symbol: str, kind: str = "") -> QPushButton:
    result = QPushButton(icon(symbol, "#201b33" if kind == "primary" else "#d6d6e2"), text)
    result.setIconSize(QSize(17, 17))
    result.setObjectName(kind)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    return result


class SingleClickButton(QPushButton):
    """A second pen tap must not act on the selection left by the first one."""

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        event.accept()


class MenuButton(QPushButton):
    def __init__(self, symbol: str, title: str = "") -> None:
        super().__init__(icon(symbol), title)
        self.setObjectName("flat")
        self.setIconSize(QSize(17, 17))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(ui_color("#babac6"), 1.5))
            x, y = self.width() - 14, self.height() // 2
            p.drawLine(x - 4, y - 2, x, y + 2)
            p.drawLine(x, y + 2, x + 4, y - 2)


class Header(QWidget):
    sort_changed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("header")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar = QHBoxLayout(self)
        bar.setContentsMargins(13, 13, 22, 13)
        bar.setSpacing(10)
        self.menu_button = button("", "menu", "flat")
        self.menu_button.setIconSize(QSize(20, 20))
        self.menu_button.setFixedWidth(38)
        self.menu_button.setAccessibleName("主菜单")
        self.menu_button.setToolTip("主菜单")
        bar.addWidget(self.menu_button)
        self.library = MenuButton("folder")
        self._library_name = ""
        menu = QMenu(self)
        self.create = menu.addAction("新建素材库\tCtrl+N")
        self.open = menu.addAction("打开素材库\tCtrl+O")
        menu.addSeparator()
        self.backup = menu.addAction("备份当前素材库…")
        self.restore = menu.addAction("校验或恢复备份…")
        self.library.setMenu(menu)
        bar.addWidget(self.library)
        bar.addStretch()
        self.reload = button("", "reload", "flat")
        self.reload.setToolTip("刷新素材库 (F5)")
        self.reload.setAccessibleName("刷新素材库")
        self.sort = MenuButton("sort", "最新导入     ")
        self.similarity = QLabel("相似度优先")
        self.similarity.setObjectName("muted")
        self.similarity.setToolTip("按相似度从高到低排列，分数为归一化向量的点积")
        self.similarity.hide()
        sorting = QMenu(self)
        for title, order in [("最新导入", "newest"), ("最早导入", "oldest"),
                             ("文件名称", "name"), ("文件最大", "size"), ("评分最高", "rating")]:
            action = sorting.addAction(title)
            action.setData(order)
        sorting.triggered.connect(self._sort)
        self.sort.setMenu(sorting)
        self.duplicates = button("查重", "compare")
        self.duplicates.setToolTip("扫描全库并逐对核对近似重复图片")
        self.folder = button("导入文件夹", "folder")
        self.files = button("导入图片", "plus", "primary")
        self.files.setToolTip("选择一张或多张图片 (Ctrl+I)")
        for control in (self.reload, self.sort, self.similarity, self.duplicates, self.folder, self.files):
            bar.addWidget(control)
        self.set_library("")

    def _sort(self, action: QAction) -> None:
        self.sort.setText(action.text() + "     ")
        self.sort_changed.emit(action.data())

    def set_library(self, name: str) -> None:
        self.similarity.hide()
        self._library_name = name or "素材库"
        self._fit_name()
        self.library.setToolTip(name or "新建、打开或恢复素材库")
        self.backup.setEnabled(bool(name))
        for control in (self.sort, self.reload, self.duplicates, self.folder, self.files):
            control.setVisible(bool(name))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_name()

    def _fit_name(self) -> None:
        compact = self.width() < 960
        self.layout().setSpacing(6 if compact else 10)
        self.library.setText(self.library.fontMetrics().elidedText(
            self._library_name, Qt.TextElideMode.ElideMiddle, 88 if compact else 155
        ).replace("&", "&&") + "     ")


class EmptyState(QWidget):
    def __init__(self) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addStretch(4)
        self.art = QLabel()
        self.art.setPixmap(illustration())
        self.title = QLabel()
        self.title.setObjectName("title")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("muted")
        for item in (self.art, self.title, self.subtitle):
            layout.addWidget(item, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(11)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.primary = button("新建素材库", "plus", "primary")
        self.secondary = button("打开素材库", "folder")
        for control in (self.primary, self.secondary):
            control.setMinimumSize(138, 40)
            actions.addWidget(control)
        layout.addLayout(actions)
        actions.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(6)
        self.set_library(False)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.art.setVisible(event.size().height() >= 320)

    def set_library(self, opened: bool) -> None:
        self.secondary.show()
        self.primary.setIcon(icon("plus", "#201b33"))
        self.title.setText("素材库还是空的" if opened else "从素材库开始")
        self.subtitle.setText(
            "将图片或文件夹拖到这里，原文件会保留在原处。"
            if opened else "选择一个空文件夹新建素材库，或打开已有的 Iris 素材库。"
        )
        self.primary.setText("导入图片" if opened else "新建素材库")
        self.secondary.setText("导入文件夹" if opened else "打开素材库")

    def set_empty_folder(self) -> None:
        self.title.setText("此文件夹中还没有素材")
        self.subtitle.setText("拖入图片或目录，或从全部素材拖到左栏的文件夹。")
        self.primary.setText("浏览全部素材")
        self.primary.setIcon(icon("image", "#201b33"))
        self.secondary.hide()

    def set_empty_trash(self) -> None:
        self.title.setText("回收站是空的")
        self.subtitle.setText("移到这里的素材可以恢复，永久删除前会请你确认。")
        self.primary.setText("浏览全部素材")
        self.primary.setIcon(icon("image", "#201b33"))
        self.secondary.hide()

    def set_empty_query(self) -> None:
        self.title.setText("没有匹配的素材")
        self.subtitle.setText("试试更短的关键词，或清除筛选条件。")
        self.primary.setText("清除搜索和筛选")
        self.primary.setIcon(icon("reload", "#201b33"))
        self.secondary.hide()


class Footer(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("footer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(22, 6, 22, 6)
        layout.setSpacing(12)
        self.count = QLabel()
        self.message = QLabel()
        self.message.setObjectName("muted")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setMinimumWidth(0)
        self.detail = QPushButton("详情")
        self.detail.setObjectName("flat")
        self.detail.hide()
        self.progress = QProgressBar()
        self.progress.setFixedSize(106, 6)
        self.progress.setTextVisible(False)
        self.cancel = QPushButton("取消")
        self.cancel.setObjectName("flat")
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setRange(136, 344)
        self.zoom.setValue(216)
        self.zoom.setFixedWidth(136)
        self.zoom.setAccessibleName("缩略图大小")
        self.zoom.setToolTip("缩略图大小")
        layout.addWidget(self.count)
        layout.addSpacing(4)
        layout.addWidget(self.message)
        layout.addWidget(self.detail)
        layout.addWidget(self.progress)
        layout.addWidget(self.cancel)
        layout.addStretch()
        self.small = button("", "minus", "flat")
        self.large = button("", "plus", "flat")
        self.small.setToolTip("缩小缩略图")
        self.large.setToolTip("放大缩略图")
        self.small.clicked.connect(lambda: self.zoom.setValue(self.zoom.value() - 28))
        self.large.clicked.connect(lambda: self.zoom.setValue(self.zoom.value() + 28))
        for control in (self.small, self.zoom, self.large):
            layout.addWidget(control)
        self.inspector = button("素材详情", "inspector", "colorSwitch")
        self.inspector.setCheckable(True)
        self.inspector.setToolTip("展开或收起右侧素材详情")
        self.inspector.hide()
        layout.addWidget(self.inspector)
        self.busy(False)

    def busy(self, importing: bool) -> None:
        self.cancel.setVisible(importing)
        self.cancel.setEnabled(importing)
        self.progress.setVisible(importing)
        self.progress.setRange(0, 0)
