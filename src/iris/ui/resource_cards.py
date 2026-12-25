"""Local, responsive website cards. Only the explicit open button follows a link."""

from html import escape

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from iris.services.resource_links import Link
from iris.services.resource_sources import source_site
from iris.ui.controls import SingleClickButton, button
from iris.ui.resource_icons import ICON_SIZE, site_pixmap
from iris.ui.style import icon
from iris.ui.theme import themed_style

_COLORS = ("#c4b4ff", "#ffb9d4", "#8cddcb", "#f6c985", "#a1c7ff", "#ffaf94")

_STYLE = """
QScrollArea#websites, QWidget#webGrid { background: #17181d; border: none; }
QFrame#webCard { background: #222329; border: 1px solid #35363f; border-radius: 11px; }
QFrame#webCard:hover { background: #26272f; border-color: #54515f; }
QLabel#webName { color: #f4f3fb; font-weight: 600; font-size: 14px; }
QLabel#webText { color: #cccdd7; }
QLabel#webMeta { color: #a6a7b6; font-size: 12px; }
QPushButton#webTool { background: transparent; padding: 0; min-height: 30px; border: 1px solid transparent; }
QPushButton#webTool:hover { background: #3b3a49; }
QPushButton#webSources { color: #a8ded3; background: #253b3a; padding: 0 6px; min-height: 29px;
    font-size: 12px; border: 1px solid transparent; border-radius: 6px; }
QPushButton#webSources:disabled { color: #999baa; background: transparent; }
QPushButton#webSources:hover:enabled { background: #304e4b; }
QPushButton#webSources:focus { border-color: #a8ded3; }
QPushButton#webOpen { color: #d2c6ff; background: #37334a; padding: 0 8px; min-height: 29px;
    font-size: 12px; border: 1px solid #464056; border-radius: 6px; }
QPushButton#webOpen:hover { background: #493f67; }
QPushButton#webOpen:focus, QPushButton#webTool:focus { border-color: #b9a7ff; }
"""


def category_icon(index: int) -> QIcon:
    marker = QPixmap(48, 48)
    marker.fill(Qt.GlobalColor.transparent)
    with QPainter(marker) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_COLORS[index % len(_COLORS)]))
        painter.drawEllipse(12, 12, 24, 24)
    return QIcon(marker)


class _Line(QLabel):
    def __init__(self, text: str, role: str) -> None:
        super().__init__()
        self.full = text
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setObjectName(role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setAccessibleName(text)
        self.setToolTip(escape(text))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width()))


class ResourceCard(QFrame):
    command = Signal(str, object)

    def __init__(self, link: Link) -> None:
        super().__init__()
        self.link = link
        site = link.resource
        self.source_key = source_site(site.url) or ""
        self.setObjectName("webCard")
        self.setFixedHeight(162)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 13, 12, 10)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(10)
        self.site_icon = QLabel()
        self.site_icon.setFixedSize(ICON_SIZE, ICON_SIZE)
        self.site_icon.setPixmap(site_pixmap(self.source_key, site.url))
        self.site_icon.setAccessibleName(f"{site.name} 网站图标")
        self.site_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        header.addWidget(self.site_icon)
        title = QVBoxLayout()
        title.setSpacing(1)
        self.name = _Line(site.name, "webName")
        title.addWidget(self.name)
        title.addWidget(_Line(site.domain, "webMeta"))
        header.addLayout(title, 1)
        self.star = SingleClickButton()
        self.star.setObjectName("webTool")
        self.star.setFixedWidth(32)
        self.star.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star.setIcon(icon("star", "#ffcf82") if link.favorite else icon("starOutline", "#b4b3c2"))
        self.star.setIconSize(QSize(18, 18))
        verb = "取消收藏" if link.favorite else "收藏"
        self.star.setAccessibleName(f"{verb} {site.name}")
        self.star.setToolTip(verb)
        self.star.clicked.connect(lambda: self.command.emit("favorite", link))
        header.addWidget(self.star)
        layout.addLayout(header)
        description = _Line(site.purpose, "webText")
        layout.addWidget(description)
        details = [site.category, "语言未知" if site.language == "未知" else site.language,
                   "费用未知" if site.cost == "未知" else site.cost]
        if link.pinned:
            details.insert(0, "已置顶")
        layout.addWidget(_Line("  ·  ".join(details), "webMeta"))
        layout.addStretch()
        bottom = QHBoxLayout()
        bottom.setSpacing(5)
        self.more = button("", "more", "webTool")
        self.more.setFixedWidth(32)
        self.more.setAccessibleName(f"更多操作 {site.name}")
        self.more.setToolTip("置顶、编辑与整理")
        self.menu = QMenu(self)
        self.more.setMenu(self.menu)
        self._option("取消置顶" if link.pinned else "置顶", "pin")
        self._option("编辑网站…" if link.custom else "编辑标签与备注…", "edit")
        self._option("复制网址", "copy")
        if link.custom:
            self.menu.addSeparator()
            self.up = self._option("上移", "up")
            self.down = self._option("下移", "down")
            self.menu.addSeparator()
            self._option("移除网站…", "remove")
        bottom.addWidget(self.more)
        comment = "   ".join(f"#{tag}" for tag in link.tags)
        bottom.addWidget(_Line(comment or link.note.partition("\n")[0], "webMeta"), 1)
        self.sources = SingleClickButton(icon("image", "#a8ded3"), "")
        self.sources.setObjectName("webSources")
        self.sources.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sources.clicked.connect(lambda: self.command.emit("source", link))
        bottom.addWidget(self.sources)
        self.open = SingleClickButton(icon("external", "#cbbdff"), "打开")
        self.open.setObjectName("webOpen")
        self.open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open.setAccessibleName(f"用默认浏览器打开 {site.name}")
        self.open.setToolTip(escape(site.url))
        self.open.clicked.connect(lambda: self.command.emit("open", link))
        bottom.addWidget(self.open)
        layout.addLayout(bottom)

    def set_sources(self, counts: dict[str, int] | None, error: str) -> None:
        count = counts.get(self.source_key, 0) if counts is not None else None
        self.sources.setEnabled(bool(count))
        if count is None:
            self.sources.setText("—" if error else "…")
            hint = error or "正在统计当前库的来源素材"
        else:
            self.sources.setText(f"{count} 张")
            hint = f"当前库中来自 {self.source_key} 的素材共 {count} 张"
            hint += "，点击查看" if count else "。在素材详情中保存来源网址即可关联"
        self.sources.setToolTip(escape(hint))
        self.sources.setAccessibleName(hint)

    def _option(self, text: str, action: str) -> QAction:
        return self.menu.addAction(text, lambda: self.command.emit(action, self.link))


class CardGrid(QScrollArea):
    PAGE_SIZE = 30
    command = Signal(str, object)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("websites")
        themed_style(self, _STYLE)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.verticalScrollBar().setSingleStep(40)
        body = QWidget()
        body.setObjectName("webGrid")
        self.grid = QGridLayout(body)
        self.grid.setContentsMargins(20, 2, 10, 18)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.cards: list[ResourceCard] = []
        self.columns = 0
        self._cached: dict[Link, ResourceCard] = {}
        self.setWidget(body)

    def populate(self, links: list[Link]) -> None:
        for card in self.cards:
            self.grid.removeWidget(card)
            card.hide()
        self.cards.clear()
        self.columns = 0
        # Retain at most two pages while typing. Immutable links invalidate changed cards.
        for link in links:
            card = self._cached.pop(link, None)
            if card is None:
                card = ResourceCard(link)
                card.command.connect(self.command)
                card.setParent(self.widget())
            self._cached[link] = card
            self.cards.append(card)
        while len(self._cached) > self.PAGE_SIZE * 2:
            self._cached.pop(next(iter(self._cached))).deleteLater()
        self._arrange()
        for card in self.cards:
            card.show()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        columns = max(1, (self.viewport().width() - 18) // 276)
        if columns == self.columns:
            return
        for i in range(max(columns, self.columns, self.grid.columnCount())):
            self.grid.setColumnStretch(i, int(i < columns))
        self.columns = columns
        for index, card in enumerate(self.cards):
            self.grid.addWidget(card, *divmod(index, columns))
