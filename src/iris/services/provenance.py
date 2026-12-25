"""Read an optional source credit without decoding pixels or following links."""

import os
import struct
from urllib.parse import urlsplit
from xml.etree import ElementTree

from PIL import Image

from iris.domain.assets import Asset
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.trash import verify_original

_XMP_SOURCES = (
    "{http://purl.org/dc/elements/1.1/}source",
    "{http://ns.adobe.com/photoshop/1.0/}Source",
)
_RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"


def _credit(value: object, *, url_only: bool = False) -> str | None:
    if not isinstance(value, str) or len(value) > 4096:
        return None
    value = value.strip()
    if not value or not value.isprintable() or any(c in value for c in "\\<>"):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme in ("http", "https") and parts.hostname:
            if parts.port == 0 or " " in value or "@" in parts.netloc:
                return None
            return value
    except ValueError:
        return None
    # A source can also name a publication. Never suggest a local path or URI.
    if url_only or parts.scheme or "/" in value:
        return None
    return value


def source_web_url(value: str) -> str | None:
    """Apply the same explicit HTTP(S) rules to saved and embedded credits."""
    return _credit(value, url_only=True)


class _XmpTree(ElementTree.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ElementTree.ParseError("XMP cannot declare a DTD")


def _xmp_source(packet: object) -> str | None:
    if not isinstance(packet, (bytes, str)) or len(packet) > 256 * 1024:
        return None
    parser = ElementTree.XMLParser(target=_XmpTree())
    root = ElementTree.fromstring(packet, parser)
    for description in root.iter(_RDF + "Description"):
        for tag in _XMP_SOURCES:
            if credit := _credit(description.get(tag)):
                return credit
            for child in description.findall(tag):
                if credit := _credit(child.get(_RDF + "resource") or child.text):
                    return credit
    return None


def _source(image: Image.Image) -> str | None:
    if image.format == "PNG":
        fields = {key.casefold(): value for key, value in image.info.items()}
        for key in ("source url", "source_url", "sourceurl", "url", "source"):
            if credit := _credit(fields.get(key), url_only=key != "source"):
                return credit
        return _xmp_source(fields.get("xmp") or fields.get("xml:com.adobe.xmp"))
    return _xmp_source(image.info.get("xmp"))


def embedded_source(library: Library, asset: Asset) -> str | None:
    """Return a suggestion for a visible asset. The caller decides whether to save it."""
    info = asset.image
    if not asset.imported_at or asset.deleted_at or info.format == "BMP":
        return None
    try:
        verified = verify_original(library, asset)
        with (library.root / info.relative_path).open("rb") as stream:
            if not os.path.samestat(verified, os.fstat(stream.fileno())):
                return None
            with Image.open(stream, formats=(info.format,)) as image:
                return _source(image)
    except (LibraryError, OSError, ValueError, SyntaxError, LookupError, EOFError, OverflowError,
            struct.error, Image.DecompressionBombError, Image.DecompressionBombWarning):
        # A missing original or malformed metadata must not hide saved user information.
        return None
