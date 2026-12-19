"""Application services for Iris."""

from iris.domain.assets import AssetQuery
from iris.domain.colors import ColorFilter, ColorSwatch
from iris.domain.embeddings import Embedding, EmbeddingJob, EmbeddingProgress, ModelInfo, SearchHit
from iris.domain.metadata import MetadataPatch, MetadataSelection
from iris.services.assets import AssetService
from iris.services.backup import BackupCancelled, BackupProgress, BackupReport, BackupService
from iris.services.boards import Board, BoardItem, BoardService, BoardSummary
from iris.services.colors import PaletteResult, PaletteService
from iris.services.duplicates import DuplicatePair, DuplicateReport, DuplicateService
from iris.services.embeddings import EmbeddingService
from iris.services.folders import FolderService
from iris.services.images import ImageService, Raster, ThumbnailSize
from iris.services.imports import DuplicateChoice, DuplicateMatch, ImportProgress, ImportReport, ImportResult, ImportService
from iris.services.library import LibraryService
from iris.services.metadata import MetadataService
from iris.services.search import SearchService
from iris.services.smart_folders import SmartFolder, SmartFolderService
from iris.services.suggestions import TagSuggestion, TagSuggestionService
from iris.services.trash import TrashService

__all__ = [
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
    "ImageService",
    "Raster",
    "ThumbnailSize",
    "ImportProgress",
    "ImportReport",
    "ImportResult",
    "ImportService",
    "LibraryService",
    "MetadataPatch",
    "MetadataSelection",
    "MetadataService",
    "PaletteResult",
    "PaletteService",
    "SearchHit",
    "SearchService",
    "SmartFolder",
    "SmartFolderService",
    "TagSuggestion",
    "TagSuggestionService",
    "TrashService",
]
