"""Paint the artist directory on demand. No per-artist child widgets or network access."""

from collections import OrderedDict
from collections.abc import Callable
from functools import partial
from html import escape
from urllib.parse import urlsplit
from uuid import UUID

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal, Slot
from PySide6.QtGui import (
    QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton, QListView, QListWidget, QStyle, QStyledItemDelegate, QWidget,
)

from iris.domain.library import Library, LibraryError
from iris.services import ImageService, Raster
from iris.services.artist_matching import profile_identity
from iris.services.artists import Artist, ArtistService
from iris.services.resources import safe_url
from iris.ui.style import icon
from iris.ui.tasks import Tasks, pixmap

_TONES = ("#8781dd", "#438f97", "#b26e94", "#6085b6", "#ad7c59", "#6d997a")
_ROLE = Qt.ItemDataRole.UserRole


def homepage(url: str) -> tuple[str, str]:
    """A short link label and a distinguishing account label for the card."""
    if not safe_url(url):
        return "", ""
    p = urlsplit(url)
    host = (p.hostname or "").removeprefix("www.")
    service, _, account = (profile_identity(url) or "").partition(":")
    if service == "x":
        return "X", "@" + p.path.strip("/").split("/")[0]
    if service == "x_id":
        return "X", "X  /  " + account
    if service == "pixiv":
        return "Pixiv", "Pixiv  /  " + account
    return host, host


def _portrait(service: ArtistService, key: str) -> QImage:
    image = QImage.fromData(service.avatar_bytes(key))
    return image.scaled(164, 164, Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation) if not image.isNull() else image


def _cover(library: Library, ids: tuple[UUID, ...]) -> Raster | None:
    images = ImageService(library)
    for uid in ids:
        try:
            return images.thumbnail(uid, "medium")
        except LibraryError:
            continue
    return None


class ArtCache(QObject):
    """Bounded queue and LRU shared between the cards and the active profile."""

    changed = Signal()

    def __init__(self, parent: QWidget, service: ArtistService, library: Library) -> None:
        super().__init__(parent)
        self.service, self.library = service, library
        self.tasks = Tasks(self, 2)
        self.tasks.finished.connect(self._ready, Qt.ConnectionType.QueuedConnection)
        self._images: OrderedDict[object, QPixmap | None] = OrderedDict()
        self._requests: set[object] = set()
        self._revision = 0

    def reset(self) -> None:
        self.tasks.pool.clear()
        self._revision += 1
        self._requests.clear()
        self._images.clear()

    def _get(self, key: object, read: Callable, priority: int) -> QPixmap | None:
        if key in self._images:
            self._images.move_to_end(key)
            return self._images[key]
        if key not in self._requests and (priority or len(self._requests) < 32):
            self._requests.add(key)
            self.tasks.start((self._revision, key), read, priority)
        return None

    def images(self, artist: Artist, priority: int = 0) -> tuple[QPixmap | None, QPixmap | None]:
        key, ids = artist.avatar, artist.asset_ids[:4]
        portrait = self._get(key, partial(_portrait, self.service, key), priority) if key else None
        cover = self._get(ids, partial(_cover, self.library, ids), priority) if ids else None
        return portrait, cover

    @Slot(object, object, str)
    def _ready(self, key: tuple, value: object, error: str) -> None:
        revision, item = key
        if revision != self._revision:
            return
        self._requests.discard(item)
        image = None
        if isinstance(value, Raster):
            image = pixmap(value)
        elif isinstance(value, QImage) and not value.isNull():
            image = QPixmap.fromImage(value)
        self._images[item] = image
        if len(self._images) > 128:
            self._images.popitem(last=False)
        self.changed.emit()


def _fill(painter: QPainter, rect: QRectF, picture: QPixmap) -> None:
    scale = min(picture.width() / rect.width(), picture.height() / rect.height())
    w, h = rect.width() * scale, rect.height() * scale
    src = QRectF((picture.width() - w) / 2, (picture.height() - h) * 0.36, w, h)
    painter.drawPixmap(rect, picture, src)


def _tone(artist: Artist) -> QColor:
    return QColor(_TONES[artist.id.int % len(_TONES)])


def _font(painter: QPainter, size: int, weight: QFont.Weight = QFont.Weight.Normal) -> None:
    font = painter.font()
    font.setPixelSize(size)
    font.setWeight(weight)
    painter.setFont(font)


def _avatar(painter: QPainter, rect: QRectF, artist: Artist, image: QPixmap | None) -> None:
    painter.save()
    painter.setBrush(_tone(artist).darker(148))
    painter.setPen(QPen(QColor(255, 255, 255, 185), 2))
    painter.drawEllipse(rect.adjusted(-1, -1, 1, 1))
    if image:
        path = QPainterPath()
        path.addEllipse(rect)
        painter.setClipPath(path, Qt.ClipOperation.IntersectClip)
        _fill(painter, rect, image)
    else:
        initial = next((c for c in artist.name if c.isalnum()), artist.name[:1] or "+")
        painter.setPen(QColor("#ffffff"))
        _font(painter, round(rect.height() * .43), QFont.Weight.DemiBold)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, initial.upper()[:1])
    painter.restore()


def _backdrop(painter: QPainter, r: QRectF, artist: Artist, cover: QPixmap | None, *, hero: bool) -> None:
    path = QPainterPath()
    path.addRoundedRect(r, 13, 13)
    painter.setClipPath(path)
    color = _tone(artist)
    gradient = QLinearGradient(r.topLeft(), r.bottomRight())
    gradient.setColorAt(0, color.darker(216))
    gradient.setColorAt(1, QColor("#21232c"))
    painter.fillRect(r, gradient)
    if cover:
        _fill(painter, r.adjusted(r.width() * .30 if hero else 0, 0, 0, 0), cover)
        if hero:
            shade = QLinearGradient(r.topLeft(), r.topRight())
            shade.setColorAt(0, QColor("#20222b"))
            shade.setColorAt(.31, QColor("#20222b"))
            shade.setColorAt(.72, QColor(26, 27, 34, 65))
        else:
            shade = QLinearGradient(r.topLeft(), r.bottomLeft())
            shade.setColorAt(0, QColor(10, 11, 18, 4))
            shade.setColorAt(.33, QColor(14, 14, 24, 18))
            shade.setColorAt(.76, QColor(14, 14, 24, 195))
            shade.setColorAt(1, QColor(14, 14, 24, 238))
        if hero:
            shade.setColorAt(1, QColor(0, 0, 0, 5))
        painter.fillRect(r, shade)
    else:
        # Keep the empty state distinguishable from a work by the artist.
        painter.save()
        painter.translate(r.right() - r.height() * .34, r.top() + r.height() * .24)
        painter.rotate(-26 + artist.id.int % 45)
        painter.setPen(QPen(QColor(245, 243, 255, 24), 1.2))
        color.setAlpha(29)
        painter.setBrush(color)
        for i in range(3):
            painter.drawEllipse(QRectF(-110, -46, 220, 92))
            painter.rotate(36)
        painter.restore()


class _Card(QStyledItemDelegate):
    def __init__(self, view: QListWidget, cache: ArtCache) -> None:
        super().__init__(view)
        self.cache = cache

    def sizeHint(self, option, index) -> QSize:
        return self.parent().gridSize()

    def paint(self, painter: QPainter, option, index) -> None:
        artist, subtitle = index.data(_ROLE)
        avatar, cover = self.cache.images(artist)
        box = QRectF(option.rect).adjusted(6, 6, -6, -6)
        if box.width() < 80 or box.height() < 72:
            return
        painter.save()
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        _backdrop(painter, box, artist, cover, hero=False)
        left, bottom = box.left() + 16, box.bottom()
        _avatar(painter, QRectF(left, bottom - 64, 46, 46), artist, avatar)
        width = int(box.width() - 91)
        for text, y, size, col in ((artist.name, -67, 17, "#ffffff"), (subtitle, -40, 12, "#d0d0dc")):
            _font(painter, size, QFont.Weight.DemiBold if size == 17 else QFont.Weight.Normal)
            painter.setPen(QColor(col))
            painter.drawText(QRectF(left + 60, bottom + y, width, 24), Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width))
        _font(painter, 12, QFont.Weight.Medium)
        count = f"{len(artist.asset_ids)} 张作品" if artist.asset_ids else "未关联作品"
        badge = QRectF(left - 3, box.top() + 13, painter.fontMetrics().horizontalAdvance(count) + 18, 23)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(14, 15, 23, 150 if cover else 68))
        painter.drawRoundedRect(badge, 7, 7)
        painter.setPen(QColor("#f0eff6" if cover else "#c8c9d6"))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, count)
        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_HasFocus):
            painter.setPen(QPen(QColor("#c6b7ff"), 2))
        else:
            painter.setPen(QPen(QColor(235, 231, 252, 29), 1))
        painter.drawRoundedRect(box, 13, 13)
        painter.restore()


class ArtistCards(QListWidget):
    """Keep the column widths responsive while retaining the scroll position on return."""

    def __init__(self, cache: ArtCache) -> None:
        super().__init__()
        self.setObjectName("artistCards")
        self.setAccessibleName("画师收藏")
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setGridSize(QSize(242, 176))
        self.setItemDelegate(_Card(self, cache))
        cache.changed.connect(self.viewport().update)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Keep the same column count while Qt decides whether the last row
        # needs a scrollbar. Otherwise one column can wrap into an extra row.
        width = self.contentsRect().width() - self.verticalScrollBar().sizeHint().width()
        if width < 200:
            return
        # Qt reserves an extra pixel at the end of an icon-mode row.
        cell = (width - 4) // max(1, (width - 4) // 222)
        self.setGridSize(QSize(cell, min(214, round(cell * .70))))

    def add_artist(self, artist: Artist, title: str, distinguish: bool) -> None:
        self.addItem(title)
        item = self.item(self.count() - 1)
        links = (homepage(u) for u in artist.urls)
        handle = next((caption for platform, caption in links if platform in {"X", "Pixiv"}), "")
        caption = handle or (homepage(artist.urls[0])[1] if artist.urls else "")
        if not caption:
            caption = str(artist.id)[:8] if distinguish else "未填写主页"
        item.setData(_ROLE, (artist, caption))
        item.setData(Qt.ItemDataRole.AccessibleTextRole, f"{title}，{len(artist.asset_ids)} 张作品")
        item.setToolTip(escape("\n".join((artist.name, *artist.urls))))


class ProfileCover(QWidget):
    def __init__(self, cache: ArtCache) -> None:
        super().__init__()
        self.cache = cache
        self.artist: Artist | None = None
        self.setFixedHeight(132)
        cache.changed.connect(self.update)

    def paintEvent(self, event) -> None:
        if not self.artist:
            return
        with QPainter(self) as painter:
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            _, cover = self.cache.images(self.artist, 1)
            _backdrop(painter, QRectF(self.rect()), self.artist, cover, hero=True)


class PortraitButton(QAbstractButton):
    def __init__(self, cover: ProfileCover) -> None:
        super().__init__(cover)
        self.cover = cover
        self.setFixedSize(90, 90)
        self.setAccessibleName("更换画师头像")
        self.setToolTip("选择本地图片作为头像")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit = icon("edit", "#242032")
        cover.cache.changed.connect(self.update)

    def paintEvent(self, event) -> None:
        artist = self.cover.artist
        if not artist:
            return
        with QPainter(self) as painter:
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            image, _ = self.cover.cache.images(artist, 1)
            _avatar(painter, QRectF(4, 4, 80, 80), artist, image)
            painter.setBrush(QColor("#efeaff" if self.underMouse() or self.hasFocus() else "#c7b8ff"))
            painter.setPen(QPen(QColor("#272733"), 2))
            painter.drawEllipse(60, 60, 27, 27)
            self.edit.paint(painter, 66, 66, 15, 15)
