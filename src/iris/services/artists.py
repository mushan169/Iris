"""Personal artist profiles with explicit links scoped to one library at a time."""

import json
import re
from dataclasses import dataclass, replace
from itertools import batched
from pathlib import Path
from uuid import UUID

from iris.domain.assets import AssetPage
from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.artist_avatars import AvatarStore, valid_avatar_key
from iris.infrastructure.storage.library import unique_fields
from iris.infrastructure.storage.resource_links import read_links, write_links
from iris.services.assets import AssetService
from iris.services.resource_links import url_key
from iris.services.resources import safe_url
from iris.services.saved_palettes import SavedPaletteService

_FORMAT = "iris.artists"
_INVALID = "画师资料格式无效，请检查文件内容。"
_MISSING = "这位画师已不在收藏中，请刷新后重试。"


@dataclass(frozen=True, slots=True)
class Artist:
    id: UUID
    name: str
    urls: tuple[str, ...] = ()
    note: str = ""
    asset_ids: tuple[UUID, ...] = ()
    palette_ids: tuple[UUID, ...] = ()
    avatar: str = ""
    x_id: str = ""
    work_urls: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Links:
    asset_ids: tuple[UUID, ...] = ()
    palette_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class _Profile:
    shared: Artist
    libraries: dict[UUID, _Links]

    def for_library(self, library_id: UUID) -> Artist:
        links = self.libraries.get(library_id)
        if links is None:
            return self.shared
        return replace(self.shared, asset_ids=links.asset_ids, palette_ids=links.palette_ids)


def linked_works(library: Library, asset_ids: tuple[UUID, ...]) -> AssetPage:
    """Return visible works in association order, skipping trashed and missing items."""
    assets = AssetService(library)
    items = tuple(item for batch in batched(asset_ids, 500) for item in assets.get_assets(batch))
    return AssetPage(items, len(items))


def _check_ids(ids: tuple[UUID, ...]) -> None:
    if (not isinstance(ids, tuple) or any(not isinstance(key, UUID) for key in ids)
            or len(set(ids)) != len(ids)):
        raise LibraryError("请检查关联的作品和调色盘，不能包含重复或无效的标识。")


def validate_artist(artist: Artist) -> Artist:
    if (not isinstance(artist, Artist) or not isinstance(artist.id, UUID)
            or not isinstance(artist.name, str) or not isinstance(artist.urls, tuple)
            or not isinstance(artist.note, str) or not isinstance(artist.work_urls, tuple)
            or not isinstance(artist.x_id, str) or not isinstance(artist.avatar, str)
            or (artist.avatar and not valid_avatar_key(artist.avatar))
            or (artist.x_id and not re.fullmatch(r"[1-9][0-9]{0,19}", artist.x_id))):
        raise LibraryError(_INVALID)
    name, note = artist.name.strip(), artist.note.strip()
    if not name or not name.isprintable() or len(name) > 120:
        raise LibraryError("请填写有效的画师名称，最多 120 个字符。")
    if len(note) > 2000 or any(not c.isprintable() and c not in "\n\t\r" for c in note):
        raise LibraryError("请检查备注，最多 2000 个字符，不能包含无效字符。")
    urls = []
    seen = set()
    for value in artist.urls:
        url = safe_url(value)
        if not url:
            raise LibraryError("请输入有效的 HTTP 或 HTTPS 主页网址，不能包含登录凭据或本地路径。")
        key = url_key(url)
        if key in seen:
            raise LibraryError("这位画师的主页网址重复，请检查后再保存。")
        urls.append(url)
        seen.add(key)
    _check_ids(artist.asset_ids)
    _check_ids(artist.palette_ids)
    if (any(not isinstance(item, str) or not item or safe_url(item) != item for item in artist.work_urls)
            or len(set(artist.work_urls)) != len(artist.work_urls)):
        raise LibraryError("作品原帖网址无效或重复。")
    return replace(artist, name=name, urls=tuple(urls), note=note)


def _encode(profiles: dict[UUID, _Profile]) -> bytes:
    rows = []
    for entry in profiles.values():
        artist = entry.shared
        rows.append({
            "id": artist.id, "name": artist.name, "urls": artist.urls, "note": artist.note,
            "avatar": artist.avatar, "x_id": artist.x_id, "work_urls": artist.work_urls,
            "libraries": {
                str(key): {"asset_ids": links.asset_ids, "palette_ids": links.palette_ids}
                for key, links in entry.libraries.items()
            },
        })
    payload = {"format": _FORMAT, "version": 2, "artists": rows}
    return (json.dumps(payload, default=str, ensure_ascii=False) + "\n").encode("utf-8")


def _read_ids(values: list[str]) -> tuple[UUID, ...]:
    if not isinstance(values, list):
        raise LibraryError(_INVALID)
    ids = tuple(UUID(value) for value in values)
    _check_ids(ids)
    return ids


def _decode(raw: bytes) -> dict[UUID, _Profile]:
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
        if (not isinstance(data, dict) or data.keys() != {"format", "version", "artists"}
                or data["format"] != _FORMAT or type(data["version"]) is not int
                or data["version"] not in (1, 2) or not isinstance(data["artists"], list)):
            raise LibraryError("请选择有效的 Iris 画师资料文件，当前支持第 1、2 版。")
        fields = {"id", "name", "urls", "note", "libraries"}
        if data["version"] == 2:
            fields.update(("avatar", "x_id", "work_urls"))
        profiles = {}
        for row in data["artists"]:
            if (not isinstance(row, dict) or row.keys() != fields or not isinstance(row["urls"], list)
                    or not isinstance(row["libraries"], dict) or not isinstance(row.get("work_urls", []), list)):
                raise LibraryError(_INVALID)
            artist = validate_artist(Artist(
                UUID(row["id"]), row["name"], tuple(row["urls"]), row["note"],
                avatar=row.get("avatar", ""), x_id=row.get("x_id", ""),
                work_urls=tuple(row.get("work_urls", [])),
            ))
            if artist.id in profiles:
                raise LibraryError(_INVALID)
            libraries = {}
            for key, links in row["libraries"].items():
                uid = UUID(key)
                if (uid in libraries or not isinstance(links, dict)
                        or links.keys() != {"asset_ids", "palette_ids"}):
                    raise LibraryError(_INVALID)
                libraries[uid] = _Links(_read_ids(links["asset_ids"]), _read_ids(links["palette_ids"]))
            profiles[artist.id] = _Profile(artist, libraries)
        return profiles
    except (ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise LibraryError(_INVALID) from exc


def _check_additions(library: Library, artist: Artist, previous: _Links) -> None:
    # Keep old references across trash/restore and offline library copies.
    added = set(artist.asset_ids).difference(previous.asset_ids)
    if added and linked_works(library, tuple(added)).total != len(added):
        raise LibraryError("新增关联的作品在当前库中不可用，请重新选择。")
    palettes = set(artist.palette_ids).difference(previous.palette_ids)
    if palettes and palettes.difference(p.id for p in SavedPaletteService(library).catalog().targets):
        raise LibraryError("新增关联的调色盘在当前库中不可用，请重新选择。")


class ArtistService:
    """Use a serialized worker queue and refresh explicitly after a concurrent edit."""

    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._avatars = AvatarStore(path)
        self._raw: bytes | None = None
        self._profiles: dict[UUID, _Profile] | None = None

    def load(self, library: Library) -> tuple[Artist, ...]:
        if self._path is not None:
            # A failed refresh leaves the editor on its old snapshot. Its next
            # save must compare against those bytes, even if the file has recovered.
            raw = read_links(self._path, missing_ok=True)
            self._profiles = _decode(raw) if raw is not None else {}
            self._raw = raw
        elif self._profiles is None:
            self._profiles = {}
        return tuple(entry.for_library(library.id) for entry in self._profiles.values())

    def _copy(self, library: Library) -> dict[UUID, _Profile]:
        if self._profiles is None:
            self.load(library)
        assert self._profiles is not None
        return self._profiles.copy()

    def snapshot(self, library: Library) -> tuple[Artist, ...]:
        """A preview must not advance the editor's concurrent-write guard."""
        return tuple(entry.for_library(library.id) for entry in self._copy(library).values())

    def avatar_bytes(self, key: str) -> bytes:
        return self._avatars.read(key)

    def store_avatar(self, path: Path, *, expected: str = "") -> str:
        return self._avatars.copy(path, expected=expected)

    def _commit(self, library: Library, profiles: dict[UUID, _Profile]) -> tuple[Artist, ...]:
        if self._path is not None:
            raw = _encode(profiles)
            write_links(self._path, raw, previous=self._raw)
            self._raw = raw
        self._profiles = profiles
        return tuple(entry.for_library(library.id) for entry in profiles.values())

    def save(self, library: Library, artist: Artist, *, new: bool) -> tuple[Artist, ...]:
        if type(new) is not bool or not isinstance(artist, Artist) or not isinstance(artist.id, UUID):
            raise LibraryError(_INVALID)
        return self.save_many(library, (artist,), new_ids=frozenset((artist.id,)) if new else frozenset())

    def save_many(
        self, library: Library, artists: tuple[Artist, ...], *, new_ids: frozenset[UUID] = frozenset(),
    ) -> tuple[Artist, ...]:
        """Stage all edits first. One guarded atomic replacement publishes the batch."""
        if not isinstance(artists, tuple) or not artists:
            raise LibraryError("请至少选择一位画师。")
        profiles = self._copy(library)
        seen = set()
        for draft in artists:
            artist = validate_artist(draft)
            existing = profiles.get(artist.id)
            if artist.id in seen or (artist.id in new_ids and existing is not None):
                raise LibraryError("画师标识已存在，请刷新后重试。")
            if artist.id not in new_ids and existing is None:
                raise LibraryError(_MISSING)
            seen.add(artist.id)
            libraries = existing.libraries.copy() if existing else {}
            _check_additions(library, artist, libraries.get(library.id, _Links()))
            if artist.asset_ids or artist.palette_ids:
                libraries[library.id] = _Links(artist.asset_ids, artist.palette_ids)
            else:
                libraries.pop(library.id, None)
            shared = replace(artist, asset_ids=(), palette_ids=())
            profiles[artist.id] = _Profile(shared, libraries)
        if new_ids.difference(seen):
            raise LibraryError(_INVALID)
        return self._commit(library, profiles)

    def remove(
        self, library: Library, artist_id: UUID, *, confirmed: bool = False,
    ) -> tuple[Artist, ...]:
        if confirmed is not True:
            raise LibraryError("移除画师及所有库中的关联需要明确确认。")
        profiles = self._copy(library)
        if not isinstance(artist_id, UUID) or artist_id not in profiles:
            raise LibraryError(_MISSING)
        del profiles[artist_id]
        return self._commit(library, profiles)
