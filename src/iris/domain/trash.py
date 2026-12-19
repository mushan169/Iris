"""Contracts for reversible trash entries and confirmed permanent deletion."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from iris.domain.assets import Asset


@dataclass(frozen=True, slots=True)
class PurgeRecovery:
    finished: int = 0
    retained: int = 0


class TrashRepository(Protocol):
    def move_to_trash(self, ids: tuple[UUID, ...]) -> None: ...

    def trashed_assets(self, ids: tuple[UUID, ...]) -> tuple[Asset, ...]: ...

    def restore(
        self, assets: tuple[Asset, ...], folder_id: UUID | None = None, *, source_id: UUID | None = None,
    ) -> int: ...

    def record_purge(self, asset: Asset) -> None: ...

    def pending_purges(self) -> tuple[Asset, ...]: ...

    def resolve_purge(self, asset: Asset, *, removed: bool) -> None: ...
