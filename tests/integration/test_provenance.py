"""The details panel can suggest a credit without guessing or changing the asset."""

from pathlib import Path

import pytest
from PIL import Image, PngImagePlugin

from iris.domain.assets import Asset
from iris.domain.library import Library
from iris.services import ImportService, LibraryService, MetadataService
from iris.services.provenance import embedded_source


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "画集.irislib")


def add(library: Library, suffix: str = "png", *, xmp: str = "", **fields: str) -> Asset:
    path = library.root.parent / f"example.org.{suffix}"
    with Image.new("RGB", (24, 18), "coral") as image:
        if suffix == "png":
            info = PngImagePlugin.PngInfo()
            for key, value in fields.items():
                info.add_text(key, value)
            if xmp:
                info.add_itxt("XML:com.adobe.xmp", xmp)
            image.save(path, pnginfo=info)
        else:
            image.save(path, xmp=xmp.encode())
    result = ImportService(library).import_file(path)
    assert result.status == "imported" and result.operation
    return result.operation.asset


@pytest.mark.parametrize(("key", "value"), [
    ("Source", " 画集《海》第七页 "),
    ("URL", "https://example.org/画?ref=a&b=2"),
    ("Source URL", "https://example.org/123"),
    ("source_url", "http://example.org/123"),
])
def test_png_header_is_only_a_suggestion(
    library: Library, monkeypatch: pytest.MonkeyPatch, key: str, value: str,
) -> None:
    asset = add(library, **{key: value})
    original = library.root / asset.image.relative_path
    before = original.read_bytes()

    def unexpected_decode(image: Image.Image) -> None:
        pytest.fail("Reading a PNG source should not decode pixels")

    monkeypatch.setattr(PngImagePlugin.PngImageFile, "load", unexpected_decode)
    assert embedded_source(library, asset) == value.strip()
    assert MetadataService(library).read([asset.id]).source_url == ""
    assert before == original.read_bytes() == (library.root.parent / asset.image.name).read_bytes()


@pytest.mark.parametrize("source", [
    "", r"C:\Users\Painter\work.jpg", "D:/images/work.jpg", "/home/painter/work.jpg",
    r"\\server\share\work.jpg", "file:///Users/painter/work.png", "javascript:alert(1)",
    "https://name:secret@example.org", "https://[", "https://example.org\nother",
    "a" * 4097,
])
def test_no_path_disclosure_or_guessing(library: Library, source: str) -> None:
    asset = add(
        library, Source=source, Comment="https://example.org", Author="画师",
        Copyright="https://example.org/copyright", Description="https://example.org/description",
    )
    assert embedded_source(library, asset) is None


def packet(description: str) -> str:
    return (
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/">'
        f'<rdf:Description {description}</rdf:RDF>'
    )


@pytest.mark.parametrize(("suffix", "description", "credit"), [
    ("jpg", 'photoshop:Source="画集"/>', "画集"),
    ("webp", '><dc:source>https://example.org/?a&amp;b</dc:source></rdf:Description>',
     "https://example.org/?a&b"),
    ("png", '><dc:source rdf:resource="https://example.org/a"/></rdf:Description>',
     "https://example.org/a"),
])
def test_explicit_xmp_credit(library: Library, suffix: str, description: str, credit: str) -> None:
    asset = add(library, suffix, xmp=packet(description))
    assert embedded_source(library, asset) == credit


@pytest.mark.parametrize("xmp", [
    "<incomplete",
    packet('dc:description="https://example.org"/>'),
    '<!DOCTYPE rdf:RDF [<!ENTITY credit "expanded">]>' + packet('dc:source="&credit;"/>'),
    packet('dc:source="画集"/>') + " " * (256 * 1024),
])
def test_unusable_xmp_is_optional(library: Library, xmp: str) -> None:
    assert embedded_source(library, add(library, xmp=xmp)) is None


def test_changed_or_missing_original_has_no_candidate(library: Library) -> None:
    asset = add(library, Source="画集")
    original = library.root / asset.image.relative_path
    original.write_bytes(original.read_bytes()[:-1] + b"!")
    assert embedded_source(library, asset) is None
    original.unlink()
    assert embedded_source(library, asset) is None


def test_shared_original_is_rejected(library: Library) -> None:
    asset = add(library, Source="画集")
    try:
        (library.root.parent / "shared.png").hardlink_to(library.root / asset.image.relative_path)
    except PermissionError:
        pytest.skip("Hard links are disabled in the temporary directory")
    assert embedded_source(library, asset) is None
