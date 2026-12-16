"""Image metadata, asset identities and the import journal."""

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from typing import Literal, Protocol
from uuid import UUID

from iris.domain.library import LibraryError

SUPPORTED_FORMATS = ("JPEG", "PNG", "WEBP", "BMP")


class InvalidImageError(LibraryError):
    """The input cannot be read as a supported static image."""


@dataclass(frozen=True, slots=True)
class ImageInfo:
    name: str
    sha256: str
    format: str
    width: int
    height: int
    byte_size: int

    def __post_init__(self) -> None:
        if not re.fullmatch("[0-9a-f]{64}", self.sha256):
            raise InvalidImageError("无效的 SHA-256。")
        if self.format not in SUPPORTED_FORMATS:
            raise InvalidImageError("不支持的图片格式。")
        if min(self.width, self.height, self.byte_size) <= 0:
            raise InvalidImageError("图片尺寸或文件大小无效。")
        if not self.name or any(char in self.name for char in ("/", "\\", "\0")):
            raise InvalidImageError("图片名称不能含有路径。")

    @property
    def relative_path(self) -> PurePosixPath:
        extension = "jpg" if self.format == "JPEG" else self.format.lower()
        return PurePosixPath("assets", self.sha256[:2], f"{self.sha256}.{extension}")


@dataclass(frozen=True, slots=True)
class Asset:
    id: UUID
    image: ImageInfo
    created_at: datetime
    imported_at: datetime | None


AssetOrder = Literal["newest", "oldest", "name", "size"]


@dataclass(frozen=True, slots=True)
class AssetPage:
    items: tuple[Asset, ...]
    total: int


@dataclass(frozen=True, slots=True)
class ImportOperation:
    id: UUID
    asset: Asset
    state: Literal["pending", "completed", "failed"]
    error: str | None
    updated_at: datetime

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


class AssetRepository(Protocol):
    def list_assets(
        self, order: AssetOrder, offset: int, limit: int, folder_id: UUID | None = None
    ) -> AssetPage: ...

    def reserve(self, image: ImageInfo) -> ImportReservation: ...

    def get_operation(self, operation_id: UUID) -> ImportOperation: ...

    def pending_imports(self) -> list[ImportOperation]: ...

    def finish(self, operation: ImportOperation, error: str | None) -> ImportOperation: ...

    def get_asset(self, asset_id: UUID) -> Asset | None: ...

    def find_by_sha256(self, sha256: str) -> Asset | None: ...
