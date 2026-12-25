"""Reference board snapshots. A placement has an identity of its own."""

from dataclasses import dataclass, replace
from typing import Literal, Protocol
from unicodedata import category, normalize
from uuid import UUID

from iris.domain.assets import ImageRegion
from iris.domain.library import LibraryError

MAX_BOARD_ITEMS = 500
MAX_COORDINATE = 1_000_000
MIN_SCALE = 0.05
MAX_SCALE = 20.0


@dataclass(frozen=True, slots=True)
class BoardSummary:
    id: UUID
    name: str
    revision: int
    count: int


@dataclass(frozen=True, slots=True)
class BoardItem:
    id: UUID
    asset_id: UUID | None
    x: float
    y: float
    scale: float
    rotation: float
    z_order: int
    status: Literal["active", "trashed", "missing"] = "active"
    # Signed factors in image-local axes, independent of the uniform scale.
    stretch_x: float = 1.0
    stretch_y: float = 1.0
    region: ImageRegion | None = None

    def validate(self) -> None:
        if not isinstance(self.id, UUID) or self.status not in ("active", "trashed", "missing"):
            raise LibraryError("参考板图项标识或状态无效。")
        if self.status == "missing":
            if self.asset_id is not None:
                raise LibraryError("已删除的占位图项不能指定素材。")
        elif not isinstance(self.asset_id, UUID):
            raise LibraryError("参考板素材标识无效。")
        if self.region is not None and (
            not isinstance(self.region, ImageRegion) or max(self.region.right, self.region.bottom) >= 2**31
        ):
            raise LibraryError("参考板图块的原图选区无效。")
        if (
            any(type(v) not in (int, float) for v in (self.x, self.y, self.scale, self.rotation))
            or not -MAX_COORDINATE <= self.x <= MAX_COORDINATE
            or not -MAX_COORDINATE <= self.y <= MAX_COORDINATE
            or not MIN_SCALE <= self.scale <= MAX_SCALE
            or any(type(v) not in (int, float) or not MIN_SCALE <= abs(v) <= MAX_SCALE
                   for v in (self.stretch_x, self.stretch_y))
            or not -360 <= self.rotation <= 360
            or type(self.z_order) is not int
        ):
            raise LibraryError("参考板坐标、缩放、拉伸、旋转角度或层级无效。")


@dataclass(frozen=True, slots=True)
class Board:
    id: UUID
    name: str
    revision: int
    items: tuple[BoardItem, ...]

    def validated(self) -> "Board":
        if not isinstance(self.id, UUID) or type(self.revision) is not int or not 0 <= self.revision < 2**63:
            raise LibraryError("参考板标识或版本无效。")
        if (not isinstance(self.name, str) or not self.name.strip()
                or any(category(c) in ("Cc", "Cs") for c in self.name)):
            raise LibraryError("请输入非空参考板名称，且不要包含控制字符。")
        if not isinstance(self.items, tuple) or len(self.items) > MAX_BOARD_ITEMS:
            raise LibraryError(f"每块参考板最多放置 {MAX_BOARD_ITEMS} 张图。")
        for item in self.items:
            if not isinstance(item, BoardItem):
                raise LibraryError("参考板图项无效。")
            item.validate()
        if len({item.id for item in self.items}) != len(self.items):
            raise LibraryError("同一参考板内的图项标识不可重复。")
        items = tuple(sorted(self.items, key=lambda item: item.z_order))
        if any(i != item.z_order for i, item in enumerate(items)):
            raise LibraryError("参考板图层必须从 0 开始连续排列。")
        return replace(self, name=normalize("NFC", self.name.strip()), items=items)


class BoardRepository(Protocol):
    def list_boards(self) -> tuple[BoardSummary, ...]: ...

    def get(self, board_id: UUID) -> Board: ...

    def save(self, board: Board) -> Board: ...

    def delete(self, board_id: UUID, revision: int) -> None: ...
