"""Save and reopen reference board layouts without modifying originals."""

from uuid import UUID

from iris.domain.boards import (
    MAX_BOARD_ITEMS, MAX_COORDINATE, MAX_SCALE, MIN_SCALE, Board, BoardItem, BoardRepository, BoardSummary,
)
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.boards import SQLiteBoardRepository
from iris.services.images import ImageService

__all__ = [
    "Board", "BoardItem", "BoardService", "BoardSummary",
    "MAX_BOARD_ITEMS", "MAX_COORDINATE", "MIN_SCALE", "MAX_SCALE",
]


class BoardService:
    def __init__(self, library: Library, repository: BoardRepository | None = None) -> None:
        self._repository = repository if repository is not None else SQLiteBoardRepository(library)
        self._images = ImageService(library)

    def list_boards(self) -> tuple[BoardSummary, ...]:
        return self._repository.list_boards()

    def get(self, board_id: UUID) -> Board:
        if not isinstance(board_id, UUID):
            raise LibraryError("请选择有效的参考板。")
        return self._repository.get(board_id)

    def save(self, board: Board) -> Board:
        """Create at revision zero. Reuse the returned revision for subsequent edits."""
        if not isinstance(board, Board):
            raise LibraryError("参考板无效。")
        board = board.validated()
        if any(item.region and item.status == "active" for item in board.items):
            self._check_new_regions(board)
        return self._repository.save(board)

    def _check_new_regions(self, board: Board) -> None:
        # Decode outside the write transaction. The repository then rechecks the
        # revision, immutable placements and live source states atomically.
        existing = {item.id for item in self.get(board.id).items} if board.revision else set()
        sizes: dict[UUID, tuple[int, int]] = {}
        for item in board.items:
            key = item.asset_id
            if not item.region or item.id in existing or key is None or item.status != "active":
                continue
            if key not in sizes:
                sizes[key] = self._images.oriented_size(key)
            try:
                item.region.box_for(sizes[key])
            except ValueError as exc:
                raise LibraryError("参考板选区超出转正后的原图范围。") from exc

    def delete(self, board_id: UUID, *, revision: int, confirmed: bool = False) -> None:
        if confirmed is not True:
            raise LibraryError("删除参考板必须明确确认。")
        if not isinstance(board_id, UUID) or type(revision) is not int or not 1 <= revision < 2**63:
            raise LibraryError("请选择有效的参考板。")
        self._repository.delete(board_id, revision)
