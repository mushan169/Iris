"""Save and reopen reference board layouts without modifying originals."""

from uuid import UUID

from iris.domain.boards import (
    MAX_BOARD_ITEMS, MAX_COORDINATE, MAX_SCALE, MIN_SCALE, Board, BoardItem, BoardRepository, BoardSummary,
)
from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.boards import SQLiteBoardRepository

__all__ = [
    "Board", "BoardItem", "BoardService", "BoardSummary",
    "MAX_BOARD_ITEMS", "MAX_COORDINATE", "MIN_SCALE", "MAX_SCALE",
]


class BoardService:
    def __init__(self, library: Library, repository: BoardRepository | None = None) -> None:
        self._repository = repository if repository is not None else SQLiteBoardRepository(library)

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
        return self._repository.save(board.validated())

    def delete(self, board_id: UUID, *, revision: int, confirmed: bool = False) -> None:
        if confirmed is not True:
            raise LibraryError("删除参考板必须明确确认。")
        if not isinstance(board_id, UUID) or type(revision) is not int or not 1 <= revision < 2**63:
            raise LibraryError("请选择有效的参考板。")
        self._repository.delete(board_id, revision)
