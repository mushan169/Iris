"""Image metadata, asset identities and the import journal."""

import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import PurePosixPath
from typing import Literal, Protocol
from uuid import UUID

from iris.domain.colors import ColorFilter, ColorRange, ColorSwatch, validate_color_ranges
from iris.domain.library import LibraryError

SUPPORTED_FORMATS = ("JPEG", "PNG", "WEBP", "BMP")


class InvalidImageError(LibraryError):
    """The input cannot be read as a supported static image."""


class TrashedAssetError(LibraryError):
    """A non-interactive import needs a decision on a matching trash entry."""


class AssetUnavailableError(LibraryError):
    """The requested asset is not visible in the current library."""


@dataclass(frozen=True, slots=True)
class ImageRegion:
    """Pixel boundaries in the EXIF-oriented original, excluding right and bottom."""

    left: int
    top: int
    right: int
    bottom: int

    def __post_init__(self) -> None:
        if (any(type(v) is not int for v in (self.left, self.top, self.right, self.bottom))
                or not 0 <= self.left < self.right or not 0 <= self.top < self.bottom):
            raise ValueError("选区必须是非空的原图像素矩形。")

    def box_for(self, size: tuple[int, int]) -> tuple[int, int, int, int]:
        if self.right > size[0] or self.bottom > size[1]:
            raise ValueError("选区超出转正后的原图范围。")
        return self.left, self.top, self.right, self.bottom


@dataclass(frozen=True, slots=True)
class ImageInfo:
    name: str
    sha256: str
    format: str
    width: int
    height: int
    byte_size: int
    copy_id: UUID | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch("[0-9a-f]{64}", self.sha256):
            raise InvalidImageError("无效的 SHA-256。")
        if self.format not in SUPPORTED_FORMATS:
            raise InvalidImageError("不支持的图片格式。")
        if min(self.width, self.height, self.byte_size) <= 0:
            raise InvalidImageError("图片尺寸或文件大小无效。")
        if self.copy_id is not None and not isinstance(self.copy_id, UUID):
            raise InvalidImageError("无效的副本标识。")
        if not self.name or any(char in self.name for char in ("/", "\\", "\0")):
            raise InvalidImageError("图片名称不能含有路径。")

    @property
    def relative_path(self) -> PurePosixPath:
        extension = "jpg" if self.format == "JPEG" else self.format.lower()
        suffix = f"-{self.copy_id.hex}" if self.copy_id else ""
        return PurePosixPath("assets", self.sha256[:2], f"{self.sha256}{suffix}.{extension}")

    def stored(self, asset_id: UUID, relative_path: str) -> "ImageInfo":
        """Accept only the canonical path or this specific asset's copy path."""
        if self.relative_path.as_posix() == relative_path:
            return self
        copy = replace(self, copy_id=asset_id)
        if copy.relative_path.as_posix() != relative_path:
            raise LibraryError("原图路径与素材指纹不一致。")
        return copy


@dataclass(frozen=True, slots=True)
class Asset:
    id: UUID
    image: ImageInfo
    created_at: datetime
    imported_at: datetime | None
    deleted_at: datetime | None = None
    # Query evidence is transient and does not change the asset's identity.
    matched_colors: tuple[ColorSwatch, ...] = field(default=(), compare=False)


AssetOrder = Literal["newest", "oldest", "name", "size", "rating"]
SearchField = Literal["all", "name", "tag", "author", "note", "source_url"]


@dataclass(frozen=True, slots=True, kw_only=True)
class AssetQuery:
    """One literal phrase and optional filters, combined by intersection."""

    text: str = ""
    field: SearchField = "all"
    tag: str | None = None
    rating: int | None = None
    format: str | None = None
    orientation: Literal["landscape", "portrait", "square"] | None = None
    color: ColorFilter | None = None
    color_ranges: tuple[ColorRange, ...] = ()
    # A browsing scope, independent of the active search filters.
    include_subfolders: bool = False

    def __post_init__(self) -> None:
        if type(self.include_subfolders) is not bool:
            raise ValueError("无效的子文件夹显示选项。")
        if not isinstance(self.text, str) or "\x00" in self.text:
            raise ValueError("搜索词必须是有效文本。")
        if self.field not in ("all", "name", "tag", "author", "note", "source_url"):
            raise ValueError("无效的搜索范围。")
        if self.tag is not None and (
            not isinstance(self.tag, str) or not self.tag.strip() or "\x00" in self.tag
        ):
            raise ValueError("无效的标签条件。")
        if self.rating is not None and (type(self.rating) is not int or not 0 <= self.rating <= 5):
            raise ValueError("评分必须是 0 到 5 的整数。")
        if self.format is not None and self.format not in SUPPORTED_FORMATS:
            raise ValueError("无效的图片格式。")
        if self.orientation not in (None, "landscape", "portrait", "square"):
            raise ValueError("无效的图片方向。")
        if self.color is not None and not isinstance(self.color, ColorFilter):
            raise ValueError("无效的颜色筛选条件。")
        validate_color_ranges(self.color_ranges)
        if self.color is not None and self.color_ranges:
            raise ValueError("单色和多色筛选不能同时使用。")

    @property
    def active(self) -> bool:
        return self.rating is not None or bool(
            self.text.strip() or self.tag or self.format or self.orientation
            or self.color or self.color_ranges
        )


@dataclass(frozen=True, slots=True)
class AssetPage:
    """For combination searches, pending counts missing palettes within the same scope."""

    items: tuple[Asset, ...]
    total: int
    pending: int = 0


@dataclass(frozen=True, slots=True)
class ImportOperation:
    id: UUID
    asset: Asset
    state: Literal["pending", "completed", "failed"]
    error: str | None
    updated_at: datetime
    folder_id: UUID | None = None

    @property
    def staged_path(self) -> PurePosixPath:
        return PurePosixPath("staging", f"{self.id}.part")

    @property
    def target_path(self) -> PurePosixPath:
        return self.asset.image.relative_path


@dataclass(frozen=True, slots=True)
class ImportReservation:
    status: Literal["reserved", "in_progress", "duplicate"]
    operation: ImportOperation


@dataclass(frozen=True, slots=True)
class ImportCredit:
    """Initial user-visible metadata for one incoming image."""

    source_url: str = ""
    note: str = ""
    name: str = ""

    def named(self, image: ImageInfo) -> ImageInfo:
        """Apply a display name only after decoding, independent of the source and storage paths."""
        if not self.name:
            return image
        suffix = image.relative_path.suffix
        given = PurePosixPath(self.name).suffix
        if given.lower() == suffix or (given.lower() == ".jpeg" and suffix == ".jpg"):
            return replace(image, name=self.name)
        stem = self.name
        if given.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
            stem = stem.removesuffix(given)
        return replace(image, name=stem[:255 - len(suffix)] + suffix)


class AssetRepository(Protocol):
    def list_assets(
        self, order: AssetOrder, offset: int, limit: int, folder_id: UUID | None = None,
        query: AssetQuery = AssetQuery(), *, trashed: bool = False,
    ) -> AssetPage: ...

    def reserve(
        self, image: ImageInfo, folder_id: UUID | None = None, *, credit: ImportCredit = ImportCredit(),
    ) -> ImportReservation: ...

    def get_operation(self, operation_id: UUID) -> ImportOperation: ...

    def pending_imports(self) -> list[ImportOperation]: ...

    def unassigned_imports(self) -> list[ImportOperation]: ...

    def finish(self, operation: ImportOperation, error: str | None) -> ImportOperation: ...

    def get_asset(self, asset_id: UUID, *, trashed: bool = False) -> Asset | None: ...

    def get_assets(
        self, ids: tuple[UUID, ...], *, color_ranges: tuple[ColorRange, ...] = (),
    ) -> tuple[Asset, ...]: ...

    def rename(self, asset_id: UUID, name: str) -> None: ...

    def find_by_sha256(self, sha256: str) -> Asset | None: ...
