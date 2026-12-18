"""Perceptual fingerprints for verified originals, separate from exact SHA-256 identity."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

HASH_ALGORITHM = "iris-phash64-dct32-white-flat-rgb-v1"


@dataclass(frozen=True, slots=True)
class DuplicatePair:
    left: UUID
    right: UUID
    distance: int


@dataclass(frozen=True, slots=True)
class DuplicateReport:
    pairs: tuple[DuplicatePair, ...] = ()
    total: int = 0
    scanned: int = 0
    failures: tuple[str, ...] = ()
    cancelled: bool = False


class DuplicateRepository(Protocol):
    def pending(self) -> tuple[UUID, ...]: ...

    def save(self, asset_id: UUID, digest: bytes) -> None: ...

    def hashes(self) -> tuple[tuple[UUID, bytes], ...]: ...
