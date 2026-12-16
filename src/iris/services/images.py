"""Image access for published assets only. No Qt dependency."""

from uuid import UUID

from iris.domain.assets import ImageInfo
from iris.domain.library import Library, LibraryError
from iris.infrastructure.thumbnails.cache import Raster, ThumbnailSize, render
from iris.services.assets import AssetService


class ImageService:
    def __init__(self, library: Library, *, trashed: bool = False) -> None:
        self._library = library
        self._trashed = trashed
        self._assets = AssetService(library)

    def _info(self, asset_id: UUID) -> ImageInfo:
        asset = self._assets.get_asset(asset_id, trashed=self._trashed)
        if asset is None:
            raise LibraryError("素材不存在或尚未完成导入。")
        return asset.image

    def thumbnail(self, asset_id: UUID, size: ThumbnailSize = "small") -> Raster:
        return render(self._library, self._info(asset_id), size)

    def preview(self, asset_id: UUID) -> Raster:
        return render(self._library, self._info(asset_id), None)
