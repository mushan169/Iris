"""Image access for published assets only. No Qt dependency."""

from concurrent.futures import CancelledError
from dataclasses import dataclass
from threading import Event
from uuid import UUID

from PIL import Image

from iris.analysis.lightness import LightnessMode, LightnessStats, analyze_lightness
from iris.domain.assets import AssetUnavailableError, ImageInfo, ImageRegion, InvalidImageError
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.images import decode_verified
from iris.infrastructure.storage.library import check_asset_file
from iris.infrastructure.thumbnails.cache import Raster, ThumbnailSize, render, render_region
from iris.services.assets import AssetService


@dataclass(frozen=True, slots=True)
class LightnessResult:
    image: Raster
    stats: LightnessStats


class ImageService:
    def __init__(self, library: Library, *, trashed: bool = False) -> None:
        self._library = library
        self._trashed = trashed
        self._assets = AssetService(library)

    def _info(self, asset_id: UUID) -> ImageInfo:
        asset = self._assets.get_asset(asset_id, trashed=self._trashed)
        if asset is None:
            raise AssetUnavailableError("素材不存在或尚未完成导入。")
        return asset.image

    def thumbnail(self, asset_id: UUID, size: ThumbnailSize = "small") -> Raster:
        return render(self._library, self._info(asset_id), size)

    def preview(self, asset_id: UUID) -> Raster:
        return render(self._library, self._info(asset_id), None)

    def _upright(self, asset_id: UUID) -> Image.Image:
        info = self._info(asset_id)
        path = self._library.root / info.relative_path
        try:
            check_asset_file(path)
            if path.stat().st_size != info.byte_size:
                raise InvalidImageError("原图大小与记录不一致。")
            return decode_verified(path, info)
        except (OSError, LibraryError) as exc:
            raise InvalidImageError("无法读取图片，请检查库内原图。") from exc

    def oriented_size(self, asset_id: UUID) -> tuple[int, int]:
        """Verify one source before committing any new placements referring to it."""
        with self._upright(asset_id) as image:
            return image.size

    def region(self, asset_id: UUID, region: ImageRegion) -> Image.Image:
        """Return an independent RGBA crop for analysis, after verifying and orienting the original."""
        if not isinstance(region, ImageRegion):
            raise ValueError("请指定原图选区。")
        with self._upright(asset_id) as image:
            return image.crop(region.box_for(image.size))

    def region_thumbnail(
        self, asset_id: UUID, region: ImageRegion, size: ThumbnailSize = "medium",
    ) -> Raster:
        with self.region(asset_id, region) as crop:
            return render_region(crop, size)

    def lightness(
        self, asset_id: UUID, mode: LightnessMode = "gray", *, region: ImageRegion | None = None,
        cancel: Event | None = None,
    ) -> LightnessResult:
        """Analyze the verified original or its upright crop on a worker, without writing caches."""
        if cancel is not None and cancel.is_set():
            raise CancelledError
        source = self._upright(asset_id) if region is None else self.region(asset_id, region)
        with source as original:
            rendered, stats = analyze_lightness(original, mode, cancel=cancel)
        with rendered:
            if cancel is not None and cancel.is_set():
                raise CancelledError
            return LightnessResult(Raster(rendered.width, rendered.height, rendered.tobytes()), stats)

    def comparison(self, asset_id: UUID, *, edge: int = 1440) -> Raster:
        """Read a verified original, limiting memory for side-by-side review."""
        info = self._info(asset_id)
        path = self._library.root / info.relative_path
        try:
            check_asset_file(path)
            with decode_verified(path, info, edge=edge) as image:
                return Raster(image.width, image.height, image.tobytes())
        except OSError as exc:
            raise LibraryError("无法读取对比图片，请检查原图。") from exc
