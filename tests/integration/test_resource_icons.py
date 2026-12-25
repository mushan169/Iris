"""Check website identity on the actual Qt cards, with no browser or network."""

import socket
from dataclasses import replace
from urllib.parse import urlsplit

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QSize
from PySide6.QtGui import QDesktopServices, QImage
from PySide6.QtWidgets import QApplication

from iris.services.resource_links import Link
from iris.services.resources import Resource, catalog
from iris.ui import resource_icons
from iris.ui.resource_cards import CardGrid, ResourceCard
from test_desktop import app


@pytest.fixture(autouse=True)
def offline(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("Rendering website cards must not contact or open a site")

    monkeypatch.setattr(socket, "getaddrinfo", unexpected)
    monkeypatch.setattr(socket.socket, "connect", unexpected)
    monkeypatch.setattr(QDesktopServices, "openUrl", unexpected)


def pixels(card: ResourceCard) -> bytes:
    label = card.site_icon
    assert label.size() == QSize(42, 42)
    pixmap = label.pixmap()
    assert pixmap is not None and not pixmap.isNull()
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    for x in (0, image.width() - 1):
        for y in (0, image.height() - 1):
            assert image.pixelColor(x, y).alpha() == 0
    data = bytes(image.constBits())
    # The interior must contain a drawing, not just the rounded background.
    inset = image.width() // 5
    center = image.copy(image.rect().adjusted(inset, inset, -inset, -inset))
    assert len(set(center.constBits().cast("I"))) > 1, card.link.resource.name
    return data


def test_catalog_has_distinct_rounded_icons_including_csp_asset_types(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing(host: str) -> None:
        pytest.fail(f"Missing dedicated website artwork for {host}")

    monkeypatch.setattr(resource_icons, "_mosaic", missing)
    icons = {pixels(ResourceCard(Link(site))) for site in catalog()}
    assert len(icons) == len(catalog())


def test_custom_links_keep_site_icon_by_host_and_csp_type() -> None:
    for site in catalog():
        host = site.domain.removeprefix("www.").upper()
        query = urlsplit(site.url).query
        url = f"https://{host}:8443/other/path?lang=en&{query}#view"
        custom = Link(Resource("我的收藏", url, "练习", "速写"), note="备注", custom=True)
        assert pixels(ResourceCard(custom)) == pixels(ResourceCard(Link(site))), site.name


def test_custom_domain_keeps_its_icon_until_url_changes_in_cached_grid() -> None:
    site = next(item for item in catalog() if item.name == "ArtStation")
    other = replace(site, url="https://www.artstation.com.example.invalid/gallery")
    custom = Link(other, custom=True)
    renamed = replace(other, name="个人参考", category="练习")
    grid = CardGrid()
    try:
        grid.populate([custom])
        original = grid.cards[0]
        fallback = pixels(original)
        grid.populate([replace(custom, resource=renamed, note="速写")])
        assert pixels(grid.cards[0]) == fallback
        grid.populate([custom])
        assert grid.cards[0] is original
        assert pixels(grid.cards[0]) == fallback
        edited = replace(other, url="https://artstation.com/gallery")
        grid.populate([replace(custom, resource=edited)])
        updated = pixels(grid.cards[0])
        assert updated != fallback
        assert updated == pixels(ResourceCard(Link(site)))
    finally:
        grid.deleteLater()
