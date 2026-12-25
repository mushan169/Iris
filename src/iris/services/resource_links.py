"""Per-user website directory, independent of open libraries and network access."""

import json
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from pathlib import Path
from urllib.parse import urlsplit

from iris.domain.library import LibraryError
from iris.infrastructure.storage.library import unique_fields
from iris.infrastructure.storage.resource_links import read_links, write_links
from iris.services.resources import Resource, catalog, safe_url

MAX_CUSTOM = 1000
MAX_RECENT = 100
_FORMAT = "iris.resource-links"
_INVALID = "网站资料格式无效，请检查文件内容。"
_DUPLICATE = "这个网址已经存在，请编辑已有条目。"


@dataclass(frozen=True, slots=True)
class Link:
    resource: Resource
    tags: tuple[str, ...] = ()
    note: str = ""
    favorite: bool = False
    pinned: bool = False
    custom: bool = False

    @property
    def personal(self) -> bool:
        return bool(self.custom or self.tags or self.note or self.favorite or self.pinned)


class ResourceTopic(StrEnum):
    COLORS = "配色资源"
    POSES = "姿势资源"
    LIGHT = "光影资源"


_TOPIC_TERMS = {
    ResourceTopic.COLORS: ("配色", "色板", "色卡", "色彩", "调色", "色轮", "palette", "color", "colour"),
    ResourceTopic.POSES: ("动态", "姿势", "姿态", "动作", "手势", "pose", "gesture"),
    ResourceTopic.LIGHT: ("光影", "光照", "光源", "明暗", "明度", "布光", "打光", "light", "shadow"),
}


def topic_links(links: list[Link], topic: ResourceTopic, *, prioritize: bool = True) -> list[Link]:
    """Keep pinned order within each tier, or preserve chronology and explicit manual order."""
    terms = _TOPIC_TERMS[topic]

    def matches(value: str) -> bool:
        text = value.casefold()
        return any(term in text for term in terms)

    primary, secondary = [], []
    for link in links:
        site = link.resource
        if matches(site.category) or any(matches(tag) for tag in link.tags):
            primary.append(link)
        elif matches(site.name) or matches(site.purpose):
            (secondary if prioritize else primary).append(link)
    return primary + secondary


@dataclass(frozen=True, slots=True)
class Directory:
    links: tuple[Link, ...]
    recent: tuple[str, ...] = ()

    def find(self, url: str) -> Link:
        for link in self.links:
            if link.resource.url == url:
                return link
        raise LibraryError("此网站已不存在，请刷新资源导航。")


@dataclass(frozen=True, slots=True)
class ImportPreview:
    additions: tuple[Link, ...]
    duplicates: tuple[Link, ...]


def url_key(url: str) -> str:
    """Only normalize scheme, host casing and the implicit root path."""
    parts = urlsplit(url)
    return parts._replace(netloc=parts.netloc.lower(), path=parts.path or "/").geturl()


def _text(value: str, label: str, limit: int, *, required: bool = False, multiline: bool = False) -> str:
    if not isinstance(value, str):
        raise LibraryError(_INVALID)
    value = value.strip()
    if required and not value:
        raise LibraryError(f"请填写{label}。")
    if len(value) > limit:
        raise LibraryError(f"{label}最多 {limit} 个字符。")
    if any(not c.isprintable() and not (multiline and c in "\n\t\r") for c in value):
        raise LibraryError(f"{label}包含无效字符。")
    return value


def validate_link(link: Link) -> Link:
    if (not isinstance(link, Link) or not isinstance(link.resource, Resource)
            or not isinstance(link.tags, tuple)
            or not all(type(flag) is bool for flag in (link.favorite, link.pinned, link.custom))):
        raise LibraryError(_INVALID)
    item = link.resource
    name = _text(item.name, "网站名称", 120, required=True)
    url = safe_url(_text(item.url, "网址", 4096, required=True))
    if not url:
        raise LibraryError("请输入有效的 HTTP 或 HTTPS 网址，不能包含登录凭据或本地路径。")
    item = Resource(
        name, url, _text(item.category, "分类", 40, required=True), _text(item.purpose, "用途", 300),
        _text(item.language, "语言", 40) or "未知", _text(item.cost, "费用", 40) or "未知",
    )
    tags = tuple(dict.fromkeys(_text(t, "标签", 40, required=True) for t in link.tags))
    if len(tags) > 30:
        raise LibraryError("每个网站最多 30 个标签。")
    return replace(link, resource=item, tags=tags, note=_text(link.note, "备注", 2000, multiline=True))


def _encode(links: tuple[Link, ...], recent: tuple[str, ...] | None = None) -> bytes:
    data = {"format": _FORMAT, "version": 1, "links": [asdict(link) for link in links]}
    if recent is not None:
        data["recent"] = recent
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _decode(raw: bytes) -> Directory:
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
        if (not isinstance(data, dict) or data.get("format") != _FORMAT
                or type(data.get("version")) is not int or data["version"] != 1
                or data.keys() - {"format", "version", "links", "recent"}
                or not isinstance(data.get("links"), list)):
            raise LibraryError("请选择有效的 Iris 网站资料文件，当前支持第 1 版。")
        links = []
        for row in data["links"]:
            if not isinstance(row, dict) or not isinstance(row.get("tags"), list):
                raise LibraryError(_INVALID)
            row["resource"] = Resource(**row["resource"])
            row["tags"] = tuple(row["tags"])
            link = validate_link(Link(**row))
            if not link.personal:
                raise LibraryError(_INVALID)
            links.append(link)
        recent = data.get("recent", [])
        if (not isinstance(recent, list) or len(recent) > MAX_RECENT
                or any(not isinstance(url, str) or not safe_url(url) for url in recent)
                or len(set(recent)) != len(recent)):
            raise LibraryError(_INVALID)
        return Directory(tuple(links), tuple(recent))
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        raise LibraryError(_INVALID) from exc


def _combine(base: Directory, additions: tuple[Link, ...]) -> Directory:
    """Refresh built-in descriptions while keeping user annotations and custom order."""
    links = {url_key(link.resource.url): link for link in base.links}
    seen = set()
    for link in additions:
        key = url_key(link.resource.url)
        if key in seen:
            raise LibraryError(_DUPLICATE)
        seen.add(key)
        current = links.get(key)
        if current is None:
            # A retired built-in with personal notes remains available as a personal link.
            links[key] = replace(link, custom=True)
        elif current.personal:
            raise LibraryError(_DUPLICATE)
        else:
            links[key] = replace(link, resource=current.resource, custom=False)
    return Directory(tuple(links.values()), base.recent)


class LinkService:
    """Call from a serialized worker queue. A missing path keeps the session in memory."""

    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._raw: bytes | None = None
        self._state: Directory | None = None

    def load(self) -> Directory:
        if self._path is None and self._state is not None:
            return self._state
        self._state = None
        base = Directory(tuple(Link(resource) for resource in catalog()))
        raw = read_links(self._path, missing_ok=True) if self._path is not None else None
        if raw is not None:
            saved = _decode(raw)
            base = _combine(base, saved.links)
            urls = {url_key(link.resource.url): link.resource.url for link in base.links}
            recent = (urls[k] for k in map(url_key, saved.recent) if k in urls)
            base = replace(base, recent=tuple(dict.fromkeys(recent)))
        self._state, self._raw = base, raw
        return base

    @property
    def _directory(self) -> Directory:
        return self._state if self._state is not None else self.load()

    def _commit(self, state: Directory) -> Directory:
        if sum(link.custom for link in state.links) > MAX_CUSTOM:
            raise LibraryError(f"最多保存 {MAX_CUSTOM} 个自定义网站。")
        if self._path is not None:
            raw = _encode(tuple(link for link in state.links if link.personal), state.recent)
            write_links(self._path, raw, previous=self._raw)
            self._raw = raw
        self._state = state
        return state

    def _change(self, original: str, new: Link | None) -> Directory:
        state = self._directory
        if new is None:
            links = tuple(link for link in state.links if link.resource.url != original)
        else:
            links = tuple(new if link.resource.url == original else link for link in state.links)
        # A changed address has not been opened just because its predecessor was.
        if new is not None and url_key(new.resource.url) == url_key(original):
            recent = tuple(new.resource.url if url == original else url for url in state.recent)
        else:
            recent = tuple(url for url in state.recent if url != original)
        return self._commit(Directory(links, recent))

    def favorite(self, url: str) -> Directory:
        link = self._directory.find(url)
        return self._change(url, replace(link, favorite=not link.favorite))

    def pin(self, url: str) -> Directory:
        link = self._directory.find(url)
        return self._change(url, replace(link, pinned=not link.pinned))

    def visit(self, url: str) -> Directory:
        state = self._directory
        state.find(url)
        recent = (url, *(item for item in state.recent if item != url))
        return self._commit(replace(state, recent=recent[:MAX_RECENT]))

    def clear_recent(self) -> Directory:
        return self._commit(replace(self._directory, recent=()))

    def save(self, link: Link, original: str | None = None) -> Directory:
        link = validate_link(link)
        state = self._directory
        key = url_key(link.resource.url)
        if any(it.resource.url != original and url_key(it.resource.url) == key for it in state.links):
            raise LibraryError(_DUPLICATE)
        if original is None:
            return self._commit(replace(state, links=(*state.links, replace(link, custom=True))))
        old = state.find(original)
        if not old.custom and link.resource != old.resource:
            raise LibraryError("内置网站只能编辑标签和备注。")
        return self._change(original, replace(link, favorite=old.favorite, pinned=old.pinned, custom=old.custom))

    def remove(self, url: str) -> Directory:
        if not self._directory.find(url).custom:
            raise LibraryError("无法移除内置网站。")
        return self._change(url, None)

    def move(self, url: str, delta: int) -> Directory:
        state = self._directory
        link = state.find(url)
        if not link.custom or type(delta) is not int or delta not in (-1, 1):
            raise LibraryError("只能向前或向后移动自定义网站。")
        links = list(state.links)
        index = links.index(link)
        other = index + delta
        if 0 <= other < len(links) and links[other].custom:
            links[index], links[other] = links[other], links[index]
            return self._commit(replace(state, links=tuple(links)))
        return state

    def export_file(self, path: Path) -> int:
        if self._path and path in (self._path, self._path.with_name("artists.json")):
            raise LibraryError("请选择个人网站和画师资料以外的新文件。")
        links = tuple(link for link in self._directory.links if link.personal)
        write_links(path, _encode(links), export=True)
        return len(links)

    def preview(self, path: Path) -> ImportPreview:
        raw = read_links(path)
        assert raw is not None  # missing_ok=False
        incoming = _decode(raw)
        existing = {url_key(link.resource.url): link for link in self._directory.links}
        additions, duplicates = [], []
        for link in incoming.links:
            key = url_key(link.resource.url)
            current = existing.get(key)
            if current is not None and (current.personal or link.custom):
                duplicates.append(link)
            else:
                additions.append(link)
                existing[key] = link
        return ImportPreview(tuple(additions), tuple(duplicates))

    def merge(self, preview: ImportPreview) -> Directory:
        if not preview.additions:
            return self._directory
        links = tuple(validate_link(link) for link in preview.additions)
        return self._commit(_combine(self._directory, links))
