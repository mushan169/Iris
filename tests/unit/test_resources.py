"""The resource directory and link checks work without a GUI or network."""

from dataclasses import FrozenInstanceError
from itertools import groupby
from urllib.parse import parse_qs, urlsplit

import pytest

from iris.services.resources import Resource, catalog, safe_url


def test_local_catalog_groups_categories_and_preserves_distinct_pages() -> None:
    entries = catalog()
    assert isinstance(entries, tuple)
    assert [name for name, _ in groupby(entries, key=lambda site: site.category)] == [
        "人体动态", "手部与表情", "配色", "光影构图", "插画灵感", "摄影场景", "材质", "绘画教程", "CSP 素材",
    ]
    assert len({site.url for site in entries}) == len(entries)
    for site in entries:
        assert site.name and site.purpose and site.language and site.cost and site.domain
        assert safe_url(site.url) == site.url
    with pytest.raises(FrozenInstanceError):
        entries[0].name = "更名"
    csp = [site for site in entries if site.category == "CSP 素材"]
    assert {site.domain for site in csp} == {"assets.clip-studio.com"}
    assert {site.name: parse_qs(urlsplit(site.url).query)["type"] for site in csp} == {
        "CSP 笔刷": ["brush"],
        "CSP 姿势": ["pose"],
        "CSP 3D 模型": ["other_3dmodel,3dhead,3dhand"],
        "CSP 色板": ["color_set"],
    }


@pytest.mark.parametrize(("url", "domain"), [
    ("https://EXAMPLE.org:8080/画画?tag=手部&tag=手指#视图", "example.org"),
    ("https://例子.测试/画师/名字%20作品", "例子.测试"),
    ("https://[2001:db8::1]:443/model", "2001:db8::1"),
    ("http://192.0.2.10/", "192.0.2.10"),
])
def test_preserve_full_link_and_display_domain_only(url: str, domain: str) -> None:
    assert safe_url(url) == url
    entry = Resource("参考", url, "手部与表情", "手部练习")
    assert entry.domain == domain
    assert entry.language == entry.cost == "未知"


@pytest.mark.parametrize("url", [
    "", "example.org", "file:///C:/paint", "https://C:/paint", r"C:\paint", r"\\server\share",
    "//example.org/paint", "javascript:alert(1)", "data:text/plain,test", "ftp://example.org/",
    "https:///paint", "https://.", "https://.bad..example", "https://example..org",
    "https://-example.org", "https://example-.org", "https://bad[::1]", "https://[::1]bad",
    "https://[::1", "https://999.0.0.1", "https://example.org:0/", "https://example.org:65536/",
    "https://user:pw@example.org/", "https://user@example.org", "https://@example.org/",
    "https://example.org/a b", "https://example.org/a\nb", "https://example.org/a\u3000b",
    "https://example.org/%", "https://example.org/%x1", "https://example.org?value=%1",
    "https://" + "a" * 64 + ".test/", "https://example.org/" + "a" * 4096,
])
def test_reject_invalid_urls_before_opening_or_saving(url: str) -> None:
    assert safe_url(url) is None
    assert Resource("示例", url, "材质", "材质参考").domain == ""
