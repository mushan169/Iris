"""Review exact profile and post identities without inferring authors from hostnames."""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Literal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from iris.domain.library import Library, LibraryError
from iris.infrastructure.database.artist_matching import WorkCredit, WorkCredits
from iris.services.artists import Artist, ArtistService
from iris.services.resources import safe_url

_X_HOSTS = {"x.com", "www.x.com", "mobile.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
_PIXIV_HOSTS = {"pixiv.net", "www.pixiv.net"}
_X_ROUTES = {
    "about", "account", "compose", "download", "explore", "hashtag", "help", "home", "i",
    "intent", "jobs", "login", "logout", "messages", "notifications", "privacy", "search",
    "settings", "share", "signup", "status", "statuses", "tos", "user", "users", "web",
}
_ID = r"[1-9][0-9]{0,19}"
_HANDLE = r"[a-zA-Z0-9_]{1,15}"
_STALE = "作品来源或画师资料已变更，请重新扫描后再关联。"


@dataclass(frozen=True, slots=True)
class _Evidence:
    profile: str = ""
    post: str = ""


def _evidence(url: str) -> _Evidence:
    valid = safe_url(url)
    if not valid:
        return _Evidence()
    parts = urlsplit(valid)
    if parts.port not in (None, 443 if parts.scheme == "https" else 80):
        return _Evidence()
    path = parts.path.removesuffix("/")
    if parts.hostname in _X_HOSTS:
        if match := re.fullmatch(rf"/i/user/({_ID})", path):
            return _Evidence("x_id:" + match[1])
        if match := re.fullmatch(rf"/i/(?:web/)?status/({_ID})(?:/(?:photo|video)/[1-4])?", path):
            return _Evidence(post="x_post:" + match[1])
        match = re.fullmatch(
            rf"/({_HANDLE})(?:/media|/status(?:es)?/({_ID})(?:/(?:photo|video)/[1-4])?)?", path,
        )
        if match and match[1].lower() not in _X_ROUTES:
            return _Evidence("x:" + match[1].lower(), "x_post:" + match[2] if match[2] else "")
    if parts.hostname in _PIXIV_HOSTS:
        path = re.sub(r"^/(?:en|ja|zh|zh-tw|zh-cn|ko|fr|es|ru|th|de|id|it|pt-br)(?=/)", "", path, flags=re.I)
        if match := re.fullmatch(rf"/users/({_ID})(?:/artworks|/illustrations|/manga|/novels)?", path):
            return _Evidence("pixiv:" + match[1])
        if match := re.fullmatch(rf"/artworks/({_ID})", path):
            return _Evidence(post="pixiv_work:" + match[1])
        if path in {"/member.php", "/member_illust.php"}:
            query = parse_qs(parts.query, keep_blank_values=True)
            key = "id" if path == "/member.php" else "illust_id"
            values = query.get(key, [])
            if len(values) == 1 and re.fullmatch(_ID, values[0]):
                if key == "id" and "illust_id" not in query:
                    return _Evidence("pixiv:" + values[0])
                if key == "illust_id":
                    return _Evidence(post="pixiv_work:" + values[0])
    return _Evidence()


def profile_identity(url: str) -> str | None:
    """Return only a profile key; a post URL is not an official account link."""
    evidence = _evidence(url)
    return evidence.profile if evidence.profile and not evidence.post else None


def post_identity(url: str) -> str | None:
    """Normalize only public work links, preserving the platform namespace."""
    return _evidence(url).post or None


def _profile_label(key: str) -> str:
    if key.startswith("x:"):
        return "X @" + key[2:]
    if key.startswith("x_id:"):
        return "X 用户编号 " + key[5:]
    return "Pixiv 用户编号 " + key[6:]


def _platform_conflict(source: str, hint: str) -> bool:
    # A CDN can rule out a contradictory platform, never identify a person.
    host = urlsplit(safe_url(source) or "").hostname
    if hint.startswith("pixiv:"):
        return host in _X_HOSTS or host == "pbs.twimg.com"
    return host in _PIXIV_HOSTS or host == "i.pximg.net"


def browser_artist_name(
    library: Library, service: ArtistService | None, source_url: str, profile_url: str, display_name: str,
) -> str:
    """Suggest a label from an exact account only, without creating or linking a profile."""
    source = _evidence(source_url).profile
    profile = profile_identity(profile_url) if profile_url else None
    if profile and (_platform_conflict(source_url, profile) or (source and source != profile)):
        return ""
    key = profile or source
    if not key:
        return ""
    kind, _, account = key.partition(":")
    if kind == "x":
        # The matching key is folded, but keep the spelling on the original post or profile.
        account = urlsplit(profile_url if profile else source_url).path.split("/")[1]
        label = "@" + account
    else:
        label = ("Pixiv " if kind == "pixiv" else "X ") + account

    nickname = display_name if profile else ""
    if not nickname and service is not None:
        try:
            matches = [
                artist for artist in service.snapshot(library)
                if (kind == "x_id" and artist.x_id == account)
                or any(profile_identity(url) == key for url in artist.urls)
            ]
        except (OSError, LibraryError):
            # An unavailable personal profile file must not block importing an image.
            matches = []
        if len(matches) == 1:
            nickname = matches[0].name
    if nickname.casefold() in (account.casefold(), label.casefold()):
        return label
    return f"{label} {nickname}".rstrip()


@dataclass(frozen=True, slots=True)
class ArtistMatch:
    work: WorkCredit
    status: Literal["suggested", "linked", "conflict", "unmatched"]
    name: str
    reason: str
    artist_id: UUID | None = None


class _Attribution:
    def __init__(self, artists: tuple[Artist, ...]) -> None:
        self.artists = {a.id: a for a in artists}
        self.keys: dict[str, set[UUID]] = defaultdict(set)
        self.linked: dict[UUID, set[UUID]] = defaultdict(set)
        self.handles: dict[UUID, set[str]] = defaultdict(set)
        self.inconsistent: set[str] = set()
        for artist in artists:
            for uid in artist.asset_ids:
                self.linked[uid].add(artist.id)
            if artist.x_id:
                self.keys["x_id:" + artist.x_id].add(artist.id)
            for url in artist.urls:
                if key := profile_identity(url):
                    self.keys[key].add(artist.id)
                    if key.startswith("x:"):
                        self.handles[artist.id].add(key)
            for url in artist.work_urls:
                work = _evidence(url)
                if work.post:
                    self.keys[work.post].add(artist.id)
                    if work.profile and self._wrong_handle(artist.id, work.profile):
                        self.inconsistent.add(work.post)

    def _wrong_handle(self, uid: UUID, key: str) -> bool:
        handles = self.handles.get(uid)
        return bool(handles and key.startswith("x:") and key not in handles)

    def _names(self, ids: set[UUID]) -> str:
        names = sorted(self.artists[uid].name for uid in ids)
        return "、".join(names[:3]) + (f" 等 {len(ids)} 位" if len(ids) > 3 else "")

    def match(self, work: WorkCredit) -> ArtistMatch:
        info = _evidence(work.source_url)
        profiles = self.keys.get(info.profile, set())
        posts = self.keys.get(info.post, set())
        owners = self.linked.get(work.id, set())
        candidates = profiles | posts
        hint = profile_identity(work.profile_url) if work.profile_url else None
        if hint:
            hinted = self.keys.get(hint, set())
            candidates.update(hinted)
            if _platform_conflict(work.source_url, hint):
                return ArtistMatch(work, "conflict", self._names(candidates), "来源与备注主页属于不同平台")
            # A handle and a numeric X ID can agree, but only through a known
            # profile. An unknown handle must not mask a contradictory post.
            if info.profile and info.profile != hint:
                same_kind = info.profile.partition(":")[0] == hint.partition(":")[0]
                if same_kind or not profiles.intersection(hinted):
                    return ArtistMatch(work, "conflict", self._names(candidates), "来源账号与备注主页不一致")
            if posts and not hinted:
                return ArtistMatch(work, "conflict", self._names(candidates), "无法核对已收录原帖与备注主页")
        if len(candidates) > 1 or info.post in self.inconsistent:
            return ArtistMatch(work, "conflict", self._names(candidates), "账号或原帖归属冲突")
        if owners:
            if candidates and owners != candidates:
                return ArtistMatch(work, "conflict", self._names(candidates), "已关联 " + self._names(owners))
            return ArtistMatch(work, "linked", self._names(owners), "保留已有作品关联")
        if not candidates:
            if hint:
                reason = "未收录备注中的画师主页"
            elif info.post.startswith("pixiv_work:"):
                reason = "作品编号未收录，无法推断 Pixiv 作者"
            elif info.profile or info.post:
                reason = "未收录对应主页或原帖"
            else:
                reason = "无可识别的作者信息" if work.source_url else "未填写来源"
            return ArtistMatch(work, "unmatched", "", reason)
        uid, = candidates
        artist = self.artists[uid]
        if self._wrong_handle(uid, info.profile):
            return ArtistMatch(work, "conflict", artist.name, "原帖与当前账号不一致")
        credit = work.author.strip().casefold()
        if (credit and credit != artist.name.casefold()
                and "x:" + credit.removeprefix("@") not in self.handles.get(uid, ())):
            return ArtistMatch(work, "conflict", artist.name, "已有署名 " + work.author)
        if posts:
            reason = "已收录原帖 " + info.post.split(":")[1]
        elif hint and not profiles:
            reason = "备注主页 · " + _profile_label(hint)
        else:
            reason = _profile_label(info.profile)
        return ArtistMatch(work, "suggested", artist.name, reason, uid)


@dataclass(frozen=True, slots=True)
class MatchReview:
    library_id: UUID
    rows: tuple[ArtistMatch, ...]


def review_matches(
    library: Library, service: ArtistService, selection: tuple[UUID, ...] | None = None,
) -> MatchReview:
    index = _Attribution(service.snapshot(library))
    works = WorkCredits(library).read(selection)
    return MatchReview(library.id, tuple(index.match(work) for work in works))


def link_matches(
    library: Library, service: ArtistService, review: MatchReview, checked: frozenset[UUID],
) -> tuple[Artist, ...]:
    """Recheck the exact rows displayed to the user, then commit all accepted additions once."""
    if not checked or library.id != review.library_id:
        raise LibraryError("请勾选当前库中要关联的作品。")
    selected = {row.work.id: row for row in review.rows if row.work.id in checked}
    if len(selected) != len(checked) or any(row.status != "suggested" for row in selected.values()):
        raise LibraryError("仅可勾选无冲突的待关联作品。")
    artists = service.snapshot(library)
    index = _Attribution(artists)
    current = WorkCredits(library).read(tuple(selected))
    if len(current) != len(checked):
        raise LibraryError(_STALE)
    additions: dict[UUID, list[UUID]] = defaultdict(list)
    for work in current:
        row = index.match(work)
        if row != selected[work.id] or row.artist_id is None:
            raise LibraryError(_STALE)
        additions[row.artist_id].append(work.id)
    changed = tuple(
        replace(a, asset_ids=a.asset_ids + tuple(additions[a.id]))
        for a in artists if a.id in additions
    )
    return service.save_many(library, changed)
