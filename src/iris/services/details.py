"""Read the current asset without enumerating unrelated tags or decoding images."""

from dataclasses import dataclass
from uuid import UUID

from iris.domain.assets import Asset, AssetUnavailableError
from iris.domain.folders import FolderMembership
from iris.domain.library import Library
from iris.domain.metadata import MetadataSelection
from iris.services.assets import AssetService
from iris.services.folders import FolderService
from iris.services.metadata import MetadataService


@dataclass(frozen=True, slots=True)
class AssetDetails:
    asset: Asset
    metadata: MetadataSelection
    folders: tuple[FolderMembership, ...]


def read_details(library: Library, asset_id: UUID) -> AssetDetails:
    asset = AssetService(library).get_asset(asset_id)
    if asset is None:
        raise AssetUnavailableError("素材已不可用，请刷新后重试。")
    return AssetDetails(
        asset, MetadataService(library).summary(asset_id),
        FolderService(library).membership_paths(asset_id),
    )
