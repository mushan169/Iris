"""Offline website icons. Only local paths and generated geometry reach Qt SVG."""

from functools import lru_cache
from hashlib import blake2s
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtSvg import QSvgRenderer

from iris.ui.resource_brands import BRANDS
from iris.ui.resource_marks import ASSETS, MARKS

ICON_SIZE = 42
_SCALE = 3


def site_pixmap(host: str, url: str) -> QPixmap:
    """Use the same canonical host as the source gallery, never the editable title."""
    if host == "assets.clip-studio.com":
        kind = parse_qs(urlsplit(url).query).get("type", [""])[0]
        return _render(*ASSETS.get(kind, MARKS["tips.clip-studio.com"]))
    if host in BRANDS:
        bg, fg, width, path = BRANDS[host]
        inset = (48 - width) / 2
        return _render(bg, f'<path fill="{fg}" transform="translate({inset} {inset}) '
                       f'scale({width / 24})" d="{path}"/>')
    if host in MARKS:
        return _render(*MARKS[host])
    return _render(*_mosaic(host))


def _mosaic(host: str) -> tuple[str, str]:
    """Stable mirrored tiles for personal links, without retaining their addresses."""
    seed = blake2s(host.encode("ascii"), digest_size=16).digest()
    hue = seed[0] * 360 // 256
    bg = QColor.fromHsv(hue, 100, 84).name()
    inks = (QColor.fromHsv(hue, 130, 252).name(), QColor.fromHsv((hue + 45) % 360, 72, 255).name())
    tiles = []
    for y in range(5):
        for x in range(5):
            value = seed[1 + y * 3 + min(x, 4 - x)]
            if value >= 90 or (x == 2 and y == 2):
                tiles.append(f'<rect x="{7 + 7*x}" y="{7 + 7*y}" width="6" height="6" '
                             f'rx="2" fill="{inks[value % 2]}"/>')
    return bg, "".join(tiles)


@lru_cache(maxsize=96)
def _render(background: str, drawing: str) -> QPixmap:
    # Supersample once so moving the window between displays keeps edges smooth.
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">{drawing}</svg>'
    renderer = QSvgRenderer(svg.encode("ascii"))
    pixmap = QPixmap(ICON_SIZE * _SCALE, ICON_SIZE * _SCALE)
    pixmap.setDevicePixelRatio(_SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    bounds = QRectF(0, 0, ICON_SIZE, ICON_SIZE)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        mask = QPainterPath()
        mask.addRoundedRect(bounds, 10, 10)
        painter.setClipPath(mask)
        painter.fillRect(bounds, QColor(background))
        renderer.render(painter, bounds)
    return pixmap
