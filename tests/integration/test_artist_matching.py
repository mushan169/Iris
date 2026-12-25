"""Attribution requires a distinct identity, a user selection and a fresh snapshot."""

from dataclasses import replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.services import ImportService, LibraryService, MetadataPatch, MetadataService, TrashService
from iris.services.artist_matching import link_matches, post_identity, profile_identity, review_matches
from iris.services.artists import Artist, ArtistService


@pytest.mark.parametrize(("url", "identity"), [
    ("https://X.com/Sea_Salt/?lang=ja", "x:sea_salt"),
    ("https://mobile.twitter.com/SEA_SALT/media", "x:sea_salt"),
    ("http://twitter.com/i/user/19120", "x_id:19120"),
    ("https://www.pixiv.net/zh-TW/users/12834728/artworks", "pixiv:12834728"),
    ("https://pixiv.net/member.php?id=12834728", "pixiv:12834728"),
    ("https://www.pixiv.net/artworks/12834728", None),
    ("https://www.pixiv.net/users/12834728/bookmarks/artworks", None),
    ("https://www.pixiv.net/member.php?id=1&id=2", None),
    ("https://www.pixiv.net/users/12834728a", None),
    ("https://www.pixiv.net/users/12834728。", None),
    ("https://x.com/sea_salt/status/1", None),
    ("https://x.com/sea_salt/following", None),
    ("https://x.com/home", None),
    ("https://x.com/search?q=sea_salt", None),
    ("https://x.com:123/sea_salt", None),
    ("https://x.com.evil.test/sea_salt", None),
    ("https://a@x.com/sea_salt", None),
    ("https://x.com/sea_salt%2fmedia", None),
    ("https://pbs.twimg.com/profile_images/12834728/a_normal.jpg", None),
    ("https://i.pximg.net/img-original/img/2026/12/01/12/00/00/12834728_p0.png", None),
])
def test_profile_identity(url: str, identity: str | None) -> None:
    assert profile_identity(url) == identity


def test_post_identities_are_platform_scoped() -> None:
    for url in ("https://x.com/i/web/status/42", "https://mobile.twitter.com/a/status/42/photo/1?s=2"):
        assert post_identity(url) == "x_post:42"
    assert post_identity("https://pixiv.net/en/artworks/42") == "pixiv_work:42"
    assert post_identity("https://www.pixiv.net/member_illust.php?mode=medium&illust_id=42") == "pixiv_work:42"
    assert post_identity("https://x.com/handle/status/42/new") is None
    assert post_identity("https://pbs.twimg.com/media/42.jpg") is None


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return LibraryService().create(tmp_path / "画册.irislib")


def new_work(library: Library, width: int, url: str = "", author: str = "") -> UUID:
    path = library.root.parent / f"原图-{width}.png"
    with Image.new("RGB", (width, 12), "teal") as image:
        image.save(path)
    work = ImportService(library).import_file(path).operation.asset.id
    MetadataService(library).update((work,), MetadataPatch(source_url=url, author=author))
    return work


def test_selected_batch_retains_profiles_and_other_libraries(tmp_path: Path, library: Library) -> None:
    other = LibraryService().create(tmp_path / "另一本.irislib")
    path = tmp_path / "artists.json"
    service = ArtistService(path)
    left = Artist(uuid4(), "汐音", ("https://x.com/Sio",), x_id="7231")
    right = Artist(uuid4(), "汐音", ("https://www.pixiv.net/users/82",),
                   work_urls=("https://pixiv.net/artworks/67",))
    service.save(other, replace(left, asset_ids=(new_work(other, 9),)), new=True)
    service.save(library, right, new=True)
    elsewhere = service.load(other)
    first = new_work(library, 10, "https://twitter.com/sio/status/83/photo/1", "@Sio")
    second = new_work(library, 11, "https://www.pixiv.net/en/users/82/illustrations")
    third = new_work(library, 12, "https://www.pixiv.net/artworks/67?ref=a")
    fourth = new_work(library, 13, "https://x.com/i/user/7231")
    skipped = new_work(library, 14, "https://x.com/sio_2/status/10")
    unknown = new_work(library, 15, "https://pixiv.net/artworks/82")
    no_credit = new_work(library, 16, "", "汐音")
    trashed = new_work(library, 17, "https://x.com/sio/status/83")
    TrashService(library).move_to_trash([trashed])
    assert not review_matches(library, service, ()).rows
    preview = review_matches(library, service, (
        first, fourth, second, third, skipped, unknown, no_credit, first, trashed, *(uuid4() for _ in range(501)),
    ))
    assert [row.artist_id for row in preview.rows] == [left.id, left.id, right.id, right.id, None, None, None]
    assert len(review_matches(library, service).rows) == 7
    with pytest.raises(LibraryError):
        link_matches(other, service, preview, frozenset([first]))
    with pytest.raises(LibraryError):
        link_matches(library, service, preview, frozenset([first, unknown]))
    assert service.snapshot(library) == (left, right)
    changed = link_matches(library, service, preview, frozenset((first, second, third)))
    assert changed == (replace(left, asset_ids=(first,)), replace(right, asset_ids=(second, third)))
    assert ArtistService(path).load(other) == elsewhere
    assert MetadataService(library).summary(first).author == "@Sio"
    assert MetadataService(library).summary(second).author == ""
    assert review_matches(library, service, (first,)).rows[0].status == "linked"
    with pytest.raises(LibraryError, match="重新扫描"):
        link_matches(library, service, preview, frozenset([first]))


def test_ambiguous_accounts_and_existing_credits_are_conflicts(library: Library) -> None:
    service = ArtistService(None)
    duplicate = new_work(library, 10, "https://twitter.com/known/status/42")
    foreign = new_work(library, 11, "https://x.com/other/status/52")
    mismatch = new_work(library, 12, "https://x.com/other/status/53", "不同署名")
    wrong_handle = new_work(library, 13, "https://x.com/stranger/status/54")
    first = Artist(uuid4(), "海", ("https://x.com/known",), asset_ids=(foreign,))
    second = Artist(uuid4(), "山", ("https://twitter.com/KNOWN/media",))
    third = Artist(uuid4(), "月", ("https://x.com/other",), work_urls=("https://x.com/other/status/54",))
    for artist in first, second, third:
        service.save(library, artist, new=True)
    review = review_matches(library, service)
    assert len(review.rows) == 4 and all(row.status == "conflict" for row in review.rows)
    for uid in (duplicate, foreign, mismatch, wrong_handle):
        with pytest.raises(LibraryError, match="无冲突"):
            link_matches(library, service, review, frozenset([uid]))


def test_sources_rechecked_before_any_writes(library: Library) -> None:
    service = ArtistService(None)
    artist = Artist(uuid4(), "海", ("https://x.com/sio",))
    service.save(library, artist, new=True)
    first = new_work(library, 10, "https://x.com/sio/status/44")
    second = new_work(library, 11, "https://x.com/sio/status/45")
    preview = review_matches(library, service)
    MetadataService(library).update((second,), MetadataPatch(source_url="https://x.com/other/status/45"))
    with pytest.raises(LibraryError, match="重新扫描"):
        link_matches(library, service, preview, frozenset([first, second]))
    TrashService(library).move_to_trash([first])
    with pytest.raises(LibraryError, match="重新扫描"):
        link_matches(library, service, preview, frozenset([first]))
    assert service.snapshot(library) == (artist,)


def test_clip_profile_identifies_unregistered_posts_and_survives_note_edits(library: Library) -> None:
    service = ArtistService(None)
    artist = Artist(uuid4(), "汐音", ("https://pixiv.net/users/123", "https://x.com/sio"), x_id="72")
    service.save(library, artist, new=True)
    pixiv = new_work(library, 10, "https://pixiv.net/artworks/456")
    tweet = new_work(library, 11, "https://x.com/i/status/48")
    by_id = new_work(library, 12, "https://x.com/i/user/72")
    metadata = MetadataService(library)
    homepage = "https://www.pixiv.net/users/123"
    metadata.update((pixiv,), MetadataPatch(note=f"画师主页  {homepage}\r\n图注  插画"))
    metadata.update((tweet, by_id), MetadataPatch(note="画师主页  https://twitter.com/Sio"))
    selection = (pixiv, tweet, by_id)
    review = review_matches(library, service, selection)
    assert all(row.status == "suggested" and row.artist_id == artist.id for row in review.rows)
    assert review.rows[0].work.profile_url == homepage
    assert review.rows[0].reason == "备注主页 · Pixiv 用户编号 123"
    assert review.rows[1].reason == "备注主页 · X @sio"
    assert set(review_matches(library, service).rows) == set(review.rows)
    metadata.update((pixiv,), MetadataPatch(note=f"画师主页  {homepage}\n新备注"))
    linked, = link_matches(library, service, review, frozenset(selection))
    assert linked.asset_ids == selection
    assert not linked.work_urls
    assert metadata.summary(pixiv).source_url == "https://pixiv.net/artworks/456"
    assert metadata.summary(pixiv).note == f"画师主页  {homepage}\n新备注"
    assert metadata.summary(pixiv).author == ""


def test_clip_profile_requires_exact_first_line_and_valid_account(library: Library) -> None:
    service = ArtistService(None)
    service.save(library, Artist(uuid4(), "汐音", ("https://pixiv.net/users/123",)), new=True)
    uid = new_work(library, 10, "https://pixiv.net/artworks/123")
    profile = "https://www.pixiv.net/users/123"
    for note in (
        profile, f"图注  画师主页  {profile}", f"图注  foo\n画师主页  {profile}",
        f"画师主页 {profile}", f"画师主页   {profile}", f"画师主页  {profile} ",
        "画师主页  https://pixiv.net/artworks/123", "画师主页  https://pixiv.net.evil.test/users/123",
        "画师主页  https://user@pixiv.net/users/123", "画师主页  https://pixiv.net/users/999",
        f"画师主页  {profile}?{'a' * 4096}", f"画师主页  {profile}\t任意备注",
    ):
        MetadataService(library).update((uid,), MetadataPatch(note=note))
        row, = review_matches(library, service).rows
        assert row.status == "unmatched", note


def test_clip_conflicts_cannot_override_posts_accounts_credits_or_existing_links(library: Library) -> None:
    service = ArtistService(None)
    metadata = MetadataService(library)
    cases = (
        ("https://pixiv.net/artworks/81", "https://pixiv.net/users/22", ""),
        ("https://pixiv.net/artworks/81", "https://pixiv.net/users/999", ""),
        ("https://pixiv.net/artworks/82", "https://x.com/sio", ""),
        ("https://x.com/i/status/21", "https://pixiv.net/users/11", ""),
        ("https://x.com/sio", "https://pixiv.net/users/11", ""),
        ("https://i.pximg.net/img-original/12_p0.png", "https://x.com/sio", ""),
        ("https://pbs.twimg.com/media/xx.png", "https://pixiv.net/users/11", ""),
        ("https://x.com/unknown/status/5", "https://x.com/sio", ""),
        ("https://x.com/sio/status/6", "https://x.com/unknown", ""),
        ("https://pixiv.net/users/11", "https://pixiv.net/users/22", ""),
        ("https://pixiv.net/artworks/83", "https://pixiv.net/users/22", "手写署名"),
        ("https://pixiv.net/artworks/84", "https://pixiv.net/users/22", ""),
    )
    ids = []
    for i, (url, hint, author) in enumerate(cases):
        uid = new_work(library, 10 + i, url, author)
        metadata.update((uid,), MetadataPatch(note=f"画师主页  {hint}"))
        ids.append(uid)
    left = Artist(uuid4(), "甲", ("https://pixiv.net/users/11", "https://x.com/sio"),
                  asset_ids=(ids[-1],), work_urls=("https://www.pixiv.net/artworks/81",))
    right = Artist(uuid4(), "乙", ("https://pixiv.net/users/22",))
    for artist in left, right:
        service.save(library, artist, new=True)
    review = review_matches(library, service)
    assert len(review.rows) == len(cases) and all(row.status == "conflict" for row in review.rows)
    with pytest.raises(LibraryError, match="无冲突"):
        link_matches(library, service, review, frozenset(ids))
    assert service.snapshot(library) == (left, right)


def test_clip_profile_is_rechecked_even_if_registered_post_resolves_to_same_artist(library: Library) -> None:
    service = ArtistService(None)
    url = "https://pixiv.net/artworks/123"
    artist = Artist(uuid4(), "画师", ("https://pixiv.net/users/11", "https://pixiv.net/users/22"),
                    work_urls=(url,))
    service.save(library, artist, new=True)
    uid = new_work(library, 10, url)
    metadata = MetadataService(library)
    metadata.update((uid,), MetadataPatch(note="画师主页  https://pixiv.net/users/11"))
    review = review_matches(library, service)
    assert review.rows[0].status == "suggested"
    metadata.update((uid,), MetadataPatch(note="画师主页  https://pixiv.net/users/22"))
    with pytest.raises(LibraryError, match="重新扫描"):
        link_matches(library, service, review, frozenset([uid]))
    assert service.snapshot(library) == (artist,)
