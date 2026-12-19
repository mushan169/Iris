"""User-editable metadata is independent of the immutable import record."""

from dataclasses import dataclass
from typing import Protocol
from unicodedata import normalize
from uuid import UUID

from iris.domain.library import LibraryError


@dataclass(frozen=True, slots=True)
class TagUsage:
    name: str
    count: int  # Number of selected assets with this tag, including zero.


@dataclass(frozen=True, slots=True)
class MetadataSelection:
    """A field is None only when the selected assets have different values."""

    asset_ids: tuple[UUID, ...]
    rating: int | None
    author: str | None
    source_url: str | None
    note: str | None
    tag_usage: tuple[TagUsage, ...]

    @property
    def tags(self) -> tuple[str, ...]:
        """Tags shared by every asset in this selection."""
        return tuple(tag.name for tag in self.tag_usage if tag.count == len(self.asset_ids))


def _tag_names(names: tuple[str, ...]) -> dict[str, str]:
    if not isinstance(names, (tuple, list)):
        raise LibraryError("请以列表或元组传入标签。")
    result = {}
    for name in names:
        if not isinstance(name, str) or not name.strip() or any(ord(c) < 32 for c in name):
            raise LibraryError("标签不能为空或包含控制字符。")
        name = normalize("NFC", name.strip())
        result.setdefault(name.casefold(), name)
    return result


@dataclass(frozen=True, slots=True, kw_only=True)
class MetadataPatch:
    """None preserves each original field. Zero or an empty string clears it."""

    rating: int | None = None
    author: str | None = None
    source_url: str | None = None
    note: str | None = None
    add_tags: tuple[str, ...] = ()
    remove_tags: tuple[str, ...] = ()

    def validated(self) -> "MetadataPatch":
        if self.rating is not None and (type(self.rating) is not int or not 0 <= self.rating <= 5):
            raise LibraryError("评分必须是 0 到 5 的整数。")
        for text in (self.author, self.source_url, self.note):
            if text is not None and (not isinstance(text, str) or "\x00" in text):
                raise LibraryError("素材信息必须是有效文本。")
        for text in (self.author, self.source_url):
            if text is not None and any(ord(c) < 32 for c in text):
                raise LibraryError("作者和来源请使用单行文本。")
        add = _tag_names(self.add_tags)
        remove = _tag_names(self.remove_tags)
        if add.keys() & remove.keys():
            raise LibraryError("同一标签不能同时添加和移除。")
        return MetadataPatch(
            rating=self.rating, note=self.note,
            author=self.author.strip() if self.author is not None else None,
            source_url=self.source_url.strip() if self.source_url is not None else None,
            add_tags=tuple(add.values()), remove_tags=tuple(remove.values()),
        )


class MetadataRepository(Protocol):
    def list_tags(self) -> tuple[str, ...]: ...

    def read(self, asset_ids: tuple[UUID, ...], *, assigned_only: bool = False) -> MetadataSelection: ...

    def update(
        self, asset_ids: tuple[UUID, ...], patch: MetadataPatch, *, require_empty_source: bool = False,
    ) -> None: ...

    def add_suggested_tags(self, asset_id: UUID, names: tuple[str, ...]) -> int: ...
