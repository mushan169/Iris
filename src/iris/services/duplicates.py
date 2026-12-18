"""Find potential near duplicates without changing originals, tags or trash state."""

from collections.abc import Callable
from functools import partial
from threading import Event
from uuid import UUID

from PIL import Image

from iris.analysis.phash import nearest_pairs, phash
from iris.domain.assets import AssetUnavailableError
from iris.domain.duplicates import DuplicatePair, DuplicateReport, DuplicateRepository
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.duplicates import SQLiteDuplicateRepository
from iris.services.assets import AssetService
from iris.services.images import ImageService

__all__ = ["DuplicatePair", "DuplicateReport", "DuplicateService"]


class DuplicateService:
    def __init__(self, library: Library, repository: DuplicateRepository | None = None) -> None:
        self._repository = repository if repository is not None else SQLiteDuplicateRepository(library)
        self._images = ImageService(library)
        self._assets = AssetService(library)

    def _digest(self, asset_id: UUID) -> bytes:
        # Preview always verifies the original, including EXIF orientation. A
        # writable thumbnail cache must never be the basis for a duplicate match.
        raster = self._images.preview(asset_id)
        with Image.frombuffer(
            "RGBA", (raster.width, raster.height), raster.rgba, "raw", "RGBA", 0, 1,
        ) as image:
            return phash(image)

    def scan(
        self, *, threshold: int = 6, limit: int = 200, cancel: Event | None = None,
        on_progress: Callable[[str, int, int], None] | None = None,
    ) -> DuplicateReport:
        """Index missing fingerprints, then compare a snapshot of visible results."""
        if type(threshold) is not int or not 0 <= threshold <= 16:
            raise ValueError("汉明距离上限必须是 0 到 16 的整数。")
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("候选数量上限必须是 1 到 1000 的整数。")
        stop = cancel if cancel is not None else Event()
        failures: list[str] = []
        if stop.is_set():
            return DuplicateReport(cancelled=True)
        pending = self._repository.pending()
        if on_progress:
            on_progress("hash", 0, len(pending))
        for n, asset_id in enumerate(pending, 1):
            if stop.is_set():
                break
            try:
                digest = self._digest(asset_id)
            except LibraryError:
                # A missing original affects just this asset. Database or library
                # failures during the visibility check must still abort the scan.
                asset = self._assets.get_asset(asset_id)
                if asset is not None:
                    failures.append(f"{asset.image.name}    无法计算感知哈希，请检查原图。")
            else:
                try:
                    self._repository.save(asset_id, digest)
                except AssetUnavailableError:
                    # Trashed or purged between verification and publication.
                    pass
            if on_progress:
                on_progress("hash", n, len(pending))
        if stop.is_set():
            return DuplicateReport(cancelled=True, failures=tuple(failures))

        hashes = self._repository.hashes()
        compare_progress = partial(on_progress, "compare") if on_progress else None
        if compare_progress:
            compare_progress(0, len(hashes))
        pairs, total = nearest_pairs(
            hashes, threshold, limit, cancel=stop, on_progress=compare_progress,
        )
        if stop.is_set():
            return DuplicateReport(cancelled=True, failures=tuple(failures))
        return DuplicateReport(pairs, total, len(hashes), tuple(failures))
