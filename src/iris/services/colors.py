"""Derive rebuildable palettes from verified originals, outside write transactions."""

from collections.abc import Iterator
from dataclasses import dataclass
from threading import Event
from uuid import UUID

from iris.analysis.colors import extract_palette
from iris.domain.assets import Asset, AssetUnavailableError, ImageRegion, InvalidImageError
from iris.domain.colors import (
    ColorPairPage, ColorRange, ColorSwatch, InvalidPaletteError, PaletteRepository,
    validate_color_ranges,
)
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.colors import SQLitePaletteRepository
from iris.infrastructure.storage.images import decode_verified
from iris.infrastructure.storage.library import check_asset_file
from iris.services.assets import AssetService
from iris.services.images import ImageService


@dataclass(frozen=True, slots=True)
class PaletteResult:
    asset_id: UUID
    name: str
    error: str | None = None


class PaletteService:
    def __init__(self, library: Library, repository: PaletteRepository | None = None) -> None:
        self._library = library
        self._assets = AssetService(library)
        self._repository = repository if repository is not None else SQLitePaletteRepository(library)

    def counts(self) -> tuple[int, int]:
        """Return the number of completed palettes and total visible assets."""
        return self._repository.counts()

    def get(self, asset_id: UUID) -> tuple[ColorSwatch, ...] | None:
        """None means pending. A transparent original has an empty palette."""
        return self._repository.get(asset_id)

    def search_pair(
        self, first: ColorRange, second: ColorRange, *, offset: int = 0, limit: int = 100,
    ) -> ColorPairPage:
        """Find two distinct cached swatches in query order, newest assets first."""
        validate_color_ranges((first, second))
        if (
            type(offset) is not int or not 0 <= offset <= 2**63 - 1
            or type(limit) is not int or not 1 <= limit <= 500
        ):
            raise ValueError("无效的素材分页参数。")
        return self._repository.search_pair(first, second, offset=offset, limit=limit)

    def ensure(self, asset_id: UUID) -> tuple[ColorSwatch, ...]:
        """Reuse a valid palette, or rebuild it from the verified original."""
        try:
            palette = self.get(asset_id)
        except InvalidPaletteError:
            palette = None
        return self.extract(asset_id) if palette is None else palette

    def extract(self, asset_id: UUID) -> tuple[ColorSwatch, ...]:
        """Recompute one palette. Keep the previous result if any step fails."""
        asset = self._assets.get_asset(asset_id)
        if asset is None:
            raise AssetUnavailableError("素材不可用。")
        return self._extract(asset)

    def extract_region(self, asset_id: UUID, region: ImageRegion) -> tuple[ColorSwatch, ...]:
        """Analyze only the selection. Never read or publish the whole-image palette."""
        with ImageService(self._library).region(asset_id, region) as crop:
            return extract_palette(crop)

    def _extract(self, asset: Asset) -> tuple[ColorSwatch, ...]:
        original = self._library.root / asset.image.relative_path
        try:
            check_asset_file(original)
            if original.stat().st_size != asset.image.byte_size:
                raise InvalidImageError("原图大小与记录不一致。")
            with decode_verified(original, asset.image) as image:
                colors = extract_palette(image)
        except (OSError, LibraryError) as exc:
            raise InvalidImageError("无法提取色板，请检查库内原图。") from exc
        self._repository.save(asset.id, colors)
        return colors

    def index_pending(self, *, cancel: Event | None = None) -> Iterator[PaletteResult]:
        """Process one snapshot. Skip hidden assets and retry bad originals on the next run."""
        for asset_id in self._repository.pending():
            if cancel is not None and cancel.is_set():
                return
            asset = self._assets.get_asset(asset_id)
            if asset is None:
                continue
            try:
                self._extract(asset)
            except AssetUnavailableError:
                # Moved to the trash between decoding and publication.
                continue
            except InvalidImageError as exc:
                yield PaletteResult(asset_id, asset.image.name, str(exc))
            else:
                yield PaletteResult(asset_id, asset.image.name)
