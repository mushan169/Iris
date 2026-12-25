"""Preview local artist folders and explicitly apply a selected set of profiles."""

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath
from uuid import UUID, uuid4

from iris.domain.library import Library, LibraryError
from iris.infrastructure.storage.artist_avatars import inspect_avatar
from iris.infrastructure.storage.library import check_directory_path, check_file, unique_fields
from iris.infrastructure.thumbnails.cache import Raster
from iris.services.artist_matching import profile_identity
from iris.services.artists import Artist, ArtistService, validate_artist
from iris.services.resource_links import url_key
from iris.services.resources import safe_url

_INVALID = "未识别画师清单，请选含画师资料或 index.json 的资料夹。"
_FILES = ("画师资料_含头像.json", "画师资料.json")
_MAX_MANIFEST = 32 * 1024 * 1024
_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


@dataclass(frozen=True, slots=True)
class ImportRow:
    name: str
    category: str
    handle: str
    artist: Artist | None = None
    action: str = "新增"
    reason: str = ""
    source: Path | None = None
    preview: Raster | None = None

    @property
    def selectable(self) -> bool:
        return self.action in ("新增", "同名新增", "补全")


@dataclass(frozen=True, slots=True)
class ImportPreview:
    manifest: Path
    previous: tuple[Artist, ...]
    rows: tuple[ImportRow, ...]


def _locate(folder: Path) -> tuple[Path, Path]:
    """Only trust the documented disk layout, never a parent path from the JSON."""
    check_directory_path(folder)
    if not folder.is_dir():
        raise LibraryError(_INVALID)
    output = folder if folder.name == "output" else folder / "output"
    check_directory_path(output)
    candidates = [folder]
    if output.is_dir():
        if output != folder:
            candidates.append(output)
        candidates.extend(sorted((p for p in output.iterdir() if re.fullmatch(r"x_\d{8}", p.name)),
                                 reverse=True))
    for parent in candidates:
        check_directory_path(parent)
        for name in _FILES:
            path = parent / name
            if path.is_file():
                if parent.parent.name == "output" and re.fullmatch(r"x_\d{8}", parent.name):
                    return path, parent.parent.parent
                return path, parent.parent if parent.name == "output" else parent
    for parent in (folder, output):
        path = parent / "index.json"
        if path.is_file():
            return path, parent.parent if parent.name == "output" else parent
    raise LibraryError(_INVALID)


def _manifest(folder: Path) -> tuple[Path, Path, list]:
    try:
        path, base = _locate(folder)
        check_file(path)
        with path.open("rb") as stream:
            raw = stream.read(_MAX_MANIFEST + 1)
        if len(raw) > _MAX_MANIFEST:
            raise LibraryError("画师清单超过 32 MiB，请分批导入。")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
        if (not isinstance(data, dict) or data.get("format") not in ("iris.following-review", "artist-inbox")
                or type(data.get("version")) is not int or data["version"] != 1
                or not isinstance(data.get("accounts"), list)):
            raise LibraryError(_INVALID)
        if len(data["accounts"]) > 10_000:
            raise LibraryError("每次最多预览 10,000 个账号，请分批导入。")
        return path, base, data["accounts"]
    except (OSError, ValueError, RecursionError) as exc:
        raise LibraryError(_INVALID) from exc


def _text(row: dict, field: str) -> str:
    value = row.get(field, "")
    if not isinstance(value, str):
        raise LibraryError("资料字段格式不正确。")
    return value.strip()


def _list(row: dict, field: str) -> list:
    items = row.get(field, [])
    if not isinstance(items, list):
        raise LibraryError("资料字段格式不正确。")
    return items


def _avatar(row: dict, base: Path, handle: str, x_id: str) -> tuple[str, Path | None, Raster | None]:
    account_keys = set()
    if handle:
        account_keys.add("at_" + handle.casefold())
    if x_id:
        account_keys.add("x_" + x_id)
    if "avatar" in row:
        item = row["avatar"]
        if not isinstance(item, dict) or item.get("state") != "ready":
            return "", None, None
    else:
        choices = _list(row, "avatars")
        if not choices:
            # Legacy sheets may predate the user's manual copy. Never search by display name.
            folder_key = _text(row, "key")
            if folder_key not in account_keys:
                return "", None, None
            folder = base / "artists" / folder_key
            check_directory_path(folder)
            if not folder.is_dir():
                return "", None, None
            choices = [{"file": path.relative_to(base).as_posix()} for path in folder.iterdir()
                       if path.stem.casefold() == "avatar" and path.suffix.lower() in _EXTENSIONS]
            if not choices:
                return "", None, None
        if len(choices) != 1 or not isinstance(choices[0], dict):
            raise LibraryError("头像记录不唯一或格式错误。")
        item = choices[0]
    rel = PureWindowsPath(_text(item, "file"))
    if (rel.anchor or not rel.parts or any(part == ".." or ":" in part or part.endswith((" ", "."))
                                          or PureWindowsPath(part).is_reserved() for part in rel.parts)):
        raise LibraryError("头像路径不安全。")
    top = rel.parts[0].casefold()
    if top not in ("artists", "avatars"):
        raise LibraryError("头像必须位于资料夹的 artists 或 avatars 目录内。")
    if top == "artists" and (len(rel.parts) != 3 or rel.parts[1].casefold() not in account_keys
                             or rel.stem.casefold() != "avatar"):
        raise LibraryError("本地头像目录与账号不符。")
    cached = re.fullmatch(r"(at_[a-z0-9_]+|x_[0-9]+)_([a-f0-9]{12})", rel.stem.casefold())
    if cached and cached[1] not in account_keys:
        raise LibraryError("缓存头像与账号不符。")
    path = base.joinpath(*rel.parts)
    if path.suffix.lower() not in _EXTENSIONS:
        raise LibraryError("头像扩展名不支持。")
    key, _, preview = inspect_avatar(path, expected=_text(item, "sha256"))
    if cached and not key.startswith(cached[2]):
        raise LibraryError("缓存头像校验不一致。")
    return key, path, preview


def _urls(values: list, warnings: list[str]) -> tuple[str, ...]:
    entries = {}
    for value in values:
        if isinstance(value, dict):
            value = value.get("url")
        if isinstance(value, str) and (url := safe_url(value)):
            entries.setdefault(url_key(url), url)
        elif "已略过无效网址。" not in warnings:
            warnings.append("已略过无效网址。")
    return tuple(entries.values())


def _parse(row: dict, base: Path) -> ImportRow:
    handle = _text(row, "handle").removeprefix("@")
    if handle and not re.fullmatch(r"[a-zA-Z0-9_]{1,15}", handle):
        raise LibraryError("X 用户名格式无效。")
    category = _text(row, "category") or _text(row, "status") or "未分类"
    name = (_text(row, "saved_name") or _text(row, "name") or _text(row, "name_suggestion")
            or _text(row, "display_name") or handle)
    warnings = []
    if not name.isprintable():
        name = "".join(char for char in name if char.isprintable())
        warnings.append("已略过署名中的不可见字符。")
    pages = _list(row, "urls") + _list(row, "sites")
    profile = _text(row, "profile")
    if profile:
        pages.insert(0, profile)
    urls = _urls(pages, warnings)
    if handle:
        identities = {profile_identity(url) for url in urls}
        if f"x:{handle.lower()}" not in identities:
            urls = (f"https://x.com/{handle}", *urls)
    candidate = validate_artist(Artist(
        uuid4(), name, urls, _text(row, "note"), x_id=_text(row, "x_id"),
        work_urls=_urls(_list(row, "works"), warnings),
    ))
    source = preview = None
    try:
        avatar, source, preview = _avatar(row, base, handle, candidate.x_id)
        candidate = replace(candidate, avatar=avatar)
    except (OSError, ValueError):
        warnings.append("头像目录不可读，将保留默认头像。")
    except LibraryError as exc:
        warnings.append(f"{exc} 将保留默认头像。")
    return ImportRow(candidate.name, category, handle, candidate, reason=" ".join(warnings),
                     source=source, preview=preview)


def _keys(artist: Artist) -> set[str]:
    keys = {key for url in artist.urls if (key := profile_identity(url))}
    if artist.x_id:
        keys.add("x_id:" + artist.x_id)
    return keys


def _ambiguous(keys: set[str]) -> bool:
    return len({key.split(":", 1)[0] for key in keys}) != len(keys)


def _merge(before: Artist, incoming: Artist) -> Artist:
    urls = list(before.urls)
    known = {profile_identity(url) or url_key(url) for url in urls}
    for url in incoming.urls:
        key = profile_identity(url) or url_key(url)
        if key not in known:
            urls.append(url)
            known.add(key)
    return replace(
        before, urls=tuple(urls), avatar=before.avatar or incoming.avatar,
        x_id=before.x_id or incoming.x_id, note=before.note or incoming.note,
        work_urls=tuple(dict.fromkeys((*before.work_urls, *incoming.work_urls))),
    )


def _review(rows: list[ImportRow], previous: tuple[Artist, ...]) -> tuple[ImportRow, ...]:
    """Only suggest a fill-in for exactly one unambiguous platform identity."""
    known: dict[str, set[Artist]] = defaultdict(set)
    names = Counter(a.name.casefold() for a in previous)
    for old in previous:
        for key in _keys(old):
            known[key].add(old)
    batch = Counter()
    targets = Counter()
    matches = []
    for row in rows:
        keys = _keys(row.artist) if row.artist else set()
        batch.update(keys)
        names[row.name.casefold()] += 1
        found = {artist for key in keys for artist in known[key]}
        targets.update(a.id for a in found)
        matches.append((keys, found))

    results = []
    for row, (keys, found) in zip(rows, matches):
        if not row.artist:
            results.append(row)
            continue
        before = next(iter(found), None)
        if not keys:
            row = replace(row, action="需核对", reason="缺少可核对的 X 或 Pixiv 账号，不按署名合并。")
        elif _ambiguous(keys) or len(found) > 1:
            row = replace(row, action="需核对", reason="同一平台有多个身份，或账号对应多位已收藏画师。")
        elif any(batch[key] > 1 for key in keys) or (before and targets[before.id] > 1):
            row = replace(row, action="需核对", reason="清单中存在重复账号，或多行指向同一位画师。")
        elif before:
            if _ambiguous(keys | _keys(before)):
                row = replace(row, action="需核对", reason="账号与原有画师的其他身份存在冲突。")
            else:
                merged = _merge(before, row.artist)
                action = "补全" if merged != before else "已存在"
                detail = f"保留原署名「{before.name}」和已填资料。"
                if before.avatar:
                    row = replace(row, source=None, preview=None)
                row = replace(row, artist=merged, action=action, reason=detail + row.reason)
        elif names[row.name.casefold()] > 1:
            row = replace(row, action="同名新增", reason="同名但账号不同，将单独新建。" + row.reason)
        results.append(row)
    return tuple(results)


def preview_import(folder: Path, current: tuple[Artist, ...]) -> ImportPreview:
    path, base, records = _manifest(folder)
    rows = []
    for i, record in enumerate(records, 1):
        try:
            if not isinstance(record, dict):
                raise LibraryError("账号资料格式无效。")
            rows.append(_parse(record, base))
        except LibraryError as exc:
            rows.append(ImportRow(f"第 {i} 行", "待核对", "", action="需核对", reason=str(exc)))
    return ImportPreview(path, current, _review(rows, current))


def apply_import(
    library: Library, service: ArtistService, plan: ImportPreview, selected: tuple[int, ...],
) -> tuple[UUID, ...]:
    """Recheck selected files and the previous snapshot before committing a batch."""
    if not selected or len(set(selected)) != len(selected):
        raise LibraryError("请勾选要导入的画师。")
    if service.snapshot(library) != plan.previous:
        raise LibraryError("画师资料已发生变化，请重新预览。")
    edits = []
    new = set()
    for index in selected:
        if type(index) is not int or not 0 <= index < len(plan.rows):
            raise LibraryError("所选行无效，请重新预览。")
        row = plan.rows[index]
        if not row.selectable or not row.artist:
            raise LibraryError("请先排除重复或冲突的账号。")
        if row.action != "补全":
            new.add(row.artist.id)
        edits.append(row.artist)
    for index in selected:
        row = plan.rows[index]
        if row.source and row.artist:
            service.store_avatar(row.source, expected=row.artist.avatar[:64])
    service.save_many(library, tuple(edits), new_ids=frozenset(new))
    return tuple(artist.id for artist in edits)
