"""Image access for published assets only. No Qt dependency."""

from uuid import UUID

from iris.domain.assets import ImageInfo
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.images import decode_verified
from iris.infrastructure.storage.library import check_asset_file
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
