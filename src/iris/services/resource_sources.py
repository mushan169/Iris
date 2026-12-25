"""Link resource cards to saved source URLs in one open library."""

from functools import lru_cache
from ipaddress import IPv6Address
from urllib.parse import urlsplit

from iris.domain.assets import AssetPage
from iris.domain.library import Library
from iris.infrastructure.database.assets import SQLiteAssetRepository
from iris.services.resources import safe_url


def source_site(url: str) -> str | None:
    """Match the exact host, treating only the common www prefix as an alias."""
    valid = safe_url(url)
    if not valid:
        return None
    host = urlsplit(valid).hostname
    if not host:
        return None
    if ":" in host:
        return IPv6Address(host).compressed
    return host.encode("idna").decode("ascii").lower().removesuffix(".").removeprefix("www.")


class SourceService:
    def __init__(self, library: Library) -> None:
        self.library = library
        self._repository = SQLiteAssetRepository(library)
        # Cache only URL parsing for this library session. Counts and pages
        # always reflect current metadata, visibility and import status.
        self._cached_site = lru_cache(maxsize=16384)(source_site)

    def _resolve(self, value: str) -> str | None:
        return self._cached_site(value) if len(value) <= 512 else source_site(value)

    def counts(self) -> dict[str, int]:
        return self._repository.source_counts(self._resolve)

    def list_assets(self, url: str, *, offset: int = 0, limit: int = 96) -> AssetPage:
        site = source_site(url)
        if not site:
            raise ValueError("无效的资源网址。")
        return self._repository.source_page(self._resolve, site, offset, limit)
