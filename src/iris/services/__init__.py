"""Application services for Iris."""

from iris.analysis.lightness import LightnessMode, LightnessStats, ToneAreas
from iris.domain.assets import AssetQuery, ImageRegion
from iris.domain.colors import ColorFilter, ColorPairHit, ColorPairPage, ColorRange, ColorSwatch
from iris.domain.embeddings import Embedding, EmbeddingJob, EmbeddingProgress, ModelInfo, SearchHit
from iris.domain.metadata import MetadataPatch, MetadataSelection
from iris.domain.saved_palettes import NewPalette
from iris.services.aco import AcoExportService
from iris.services.assets import AssetService
from iris.services.backup import BackupCancelled, BackupProgress, BackupReport, BackupService
from iris.services.boards import Board, BoardItem, BoardService, BoardSummary
from iris.services.colors import PaletteResult, PaletteService
from iris.services.duplicates import DuplicatePair, DuplicateReport, DuplicateService
from iris.services.embeddings import EmbeddingService
from iris.services.folders import FolderService
from iris.services.images import ImageService, LightnessResult, Raster, ThumbnailSize
from iris.services.imports import DuplicateChoice, DuplicateMatch, ImportProgress, ImportReport, ImportResult, ImportService
from iris.services.library import LibraryService
from iris.services.metadata import MetadataService
from iris.services.saved_palettes import SavedPaletteService
from iris.services.search import RegionQuery, SearchService
from iris.services.smart_folders import SmartFolder, SmartFolderService
from iris.services.suggestions import TagSuggestion, TagSuggestionService
from iris.services.trash import TrashService

__all__ = [
    "AcoExportService",
    "AssetService",
    "AssetQuery",
    "BackupCancelled",
    "BackupProgress",
    "BackupReport",
    "BackupService",
    "Board",
    "BoardItem",
    "BoardService",
    "BoardSummary",
    "ColorFilter",
    "ColorPairHit",
    "ColorPairPage",
    "ColorRange",
    "ColorSwatch",
    "DuplicateChoice",
    "DuplicateMatch",
    "DuplicatePair",
    "DuplicateReport",
    "DuplicateService",
    "Embedding",
    "EmbeddingJob",
    "EmbeddingProgress",
    "EmbeddingService",
    "ModelInfo",
    "FolderService",
    "ImageRegion",
    "ImageService",
    "Raster",
    "ThumbnailSize",
    "ImportProgress",
    "ImportReport",
    "ImportResult",
    "ImportService",
    "LibraryService",
    "LightnessMode",
    "LightnessResult",
    "LightnessStats",
    "MetadataPatch",
    "MetadataSelection",
    "MetadataService",
    "NewPalette",
    "PaletteResult",
    "PaletteService",
    "RegionQuery",
    "SavedPaletteService",
    "SearchHit",
    "SearchService",
    "SmartFolder",
    "SmartFolderService",
    "TagSuggestion",
    "TagSuggestionService",
    "ToneAreas",
    "TrashService",
]
