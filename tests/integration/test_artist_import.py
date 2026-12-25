"""Read-only profile review, copy-on-confirm and safe repeated import."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from iris.domain.library import Library, LibraryError
from iris.services.artist_import import apply_import, preview_import
from iris.services.artists import Artist, ArtistService


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return Library(tmp_path / "test.irislib", uuid4(), "临时素材库")


def _sheet(directory: Path, *accounts: dict, legacy: bool = False) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / ("index.json" if legacy else "画师资料_含头像.json")
    data = {"format": "artist-inbox" if legacy else "iris.following-review", "version": 1,
            "accounts": accounts, "avatar_base": "../.."}
    manifest.write_text(json.dumps(data), encoding="utf-8-sig")
    return manifest


def _picture(root: Path, color: str = "teal") -> dict:
    path = root / "avatars" / "avatar.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    with Image.new("RGB", (48, 48), color) as im:
        im.save(path)
    return {"file": "avatars/avatar.png", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def test_review_current_inbox_and_repeat_with_local_copy(tmp_path: Path, library: Library) -> None:
    root = tmp_path / "inbox"
    picture = _picture(root)
    folder = root / "output" / "x_20261222"
    _sheet(root / "output", {"handle": "old"}, legacy=True)
    manifest = _sheet(folder, {
        "handle": "Sky", "profile": "https://x.com/Sky", "x_id": "100",
        "category": "插画师自述", "name_suggestion": "候选名", "saved_name": "青空",
        "sites": [{"url": "https://www.pixiv.net/users/15"}, {"url": "javascript:message()"}],
        "works": [{"url": "https://www.pixiv.net/artworks/88"}, {"url": "https://www.pixiv.net/artworks/88"}],
        "avatar": {"state": "ready", **picture},
    }, {"handle": "No", "avatar": {"state": "url_only", **picture}})
    profile = tmp_path / "personal" / "artists.json"
    service = ArtistService(profile)
    for directory in (root, root / "output", folder):
        plan = preview_import(directory, service.snapshot(library))
        assert plan.manifest == manifest and len(plan.rows) == 2
        assert plan.rows[0].preview and not plan.rows[1].preview
        assert not profile.parent.exists()
    ids = apply_import(library, service, plan, (0,))
    with pytest.raises(LibraryError, match="变化"):
        apply_import(library, service, plan, (0,))
    artist, = ArtistService(profile).load(library)
    assert ids == (artist.id,) and artist.name == "青空" and artist.x_id == "100"
    assert artist.urls == ("https://x.com/Sky", "https://www.pixiv.net/users/15")
    assert artist.work_urls == ("https://www.pixiv.net/artworks/88",)
    assert artist.asset_ids == () and str(root) not in profile.read_text(encoding="utf8")
    repeat = preview_import(root, service.snapshot(library))
    assert repeat.rows[0].action == "已存在" and not repeat.rows[0].selectable
    (root / picture["file"]).unlink()
    image = ArtistService(profile).avatar_bytes(artist.avatar)
    assert image and hashlib.sha256(image).hexdigest() == picture["sha256"]
    assert service.avatar_bytes("../artists.json") == b""


def test_legacy_handles_missing_avatars_and_upgrade(tmp_path: Path, library: Library) -> None:
    identifier = uuid4()
    old = {"format": "iris.artists", "version": 1, "artists": [
        {"id": str(identifier), "name": "自定名", "urls": ["https://twitter.com/first"],
         "note": "手动内容", "libraries": {}},
    ]}
    path = tmp_path / "artists.json"
    path.write_text(json.dumps(old), encoding="utf8")
    service = ArtistService(path)
    current = service.load(library)
    assert json.loads(path.read_bytes())["version"] == 1
    pic = _picture(tmp_path)
    _sheet(tmp_path / "output", {
        "handle": "FIRST", "name": "建议名", "status": "画师", "x_id": "56",
        "avatars": [pic], "note": "试图覆盖", "urls": ["https://www.pixiv.net/users/42"],
    }, {"handle": "other", "avatars": [{"file": "avatars/missing.png"}]}, legacy=True)
    plan = preview_import(tmp_path, current)
    assert [row.action for row in plan.rows] == ["补全", "新增"]
    assert "缺失" in plan.rows[1].reason
    apply_import(library, service, plan, (0, 1))
    artist, other = service.load(library)
    assert json.loads(path.read_bytes())["version"] == 2
    assert artist.name == "自定名" and artist.note == "手动内容" and artist.id == identifier
    assert artist.avatar and other.avatar == "" and artist.x_id == "56"
    assert artist.urls == ("https://twitter.com/first", "https://www.pixiv.net/users/42")
    _picture(tmp_path, "red")
    key = service.store_avatar(tmp_path / pic["file"])
    assert key != artist.avatar
    service.save(library, replace(artist, avatar=key), new=False)
    assert service.snapshot(library)[0].avatar == key


def test_review_rejects_conflicting_identities_and_never_merges_by_name(
    tmp_path: Path, library: Library,
) -> None:
    existing = (
        Artist(uuid4(), "旧名", ("https://x.com/a",), x_id="1"),
        Artist(uuid4(), "小雨", ("https://pixiv.net/users/15",)),
    )
    _sheet(tmp_path, {"handle": "a", "x_id": "2"}, {"handle": "b", "urls": ["https://pixiv.net/users/15"]},
           {"handle": "C"}, {"handle": "c"}, {"handle": "d", "name": "小雨"},
           {"handle": "e", "urls": ["https://x.com/not_e"]}, {"name": "小雨"},
           {"name": "无名", "handle": "<script>"})
    plan = preview_import(tmp_path, existing)
    assert [row.action for row in plan.rows] == [
        "需核对", "补全", "需核对", "需核对", "同名新增", "需核对", "需核对", "需核对",
    ]
    assert plan.rows[4].artist.id != existing[1].id
    service = ArtistService(None)
    service.save_many(library, existing, new_ids=frozenset(a.id for a in existing))
    with pytest.raises(LibraryError, match="冲突"):
        apply_import(library, service, plan, (4, 0))
    assert service.load(library) == existing


def test_tampered_inputs_never_read_outside_or_publish_partial_batch(tmp_path: Path, library: Library) -> None:
    directory = tmp_path / "inbox"
    _picture(tmp_path)
    pic = _picture(directory)
    _sheet(directory, {"handle": "p", "avatars": [{"file": "../avatars/avatar.png"}]},
           {"handle": "q", "avatars": [{"file": "C:\\avatars\\avatar.png"}]},
           {"handle": "r", "avatars": [dict(pic, sha256="wrong")]}, {"handle": "s", "avatars": [pic]})
    plan = preview_import(directory, ())
    assert all(not row.preview and row.reason for row in plan.rows[:3])
    assert plan.rows[3].preview
    _picture(directory, "red")
    service = ArtistService(tmp_path / "artists.json")
    with pytest.raises(LibraryError, match="不一致"):
        apply_import(library, service, plan, (0, 3))
    assert service.load(library) == () and not (tmp_path / "artists.json").exists()
    with pytest.raises(LibraryError):
        service.store_avatar(directory / "画师资料_含头像.json")


def test_saved_profile_guards_and_batch_atomicity(tmp_path: Path, library: Library) -> None:
    service = ArtistService(tmp_path / "artists.json")
    first = Artist(uuid4(), "一")
    bad = replace(first, id=uuid4(), avatar="../x")
    with pytest.raises(LibraryError):
        service.save_many(library, (first, bad), new_ids=frozenset((first.id, bad.id)))
    assert service.load(library) == ()
    _sheet(tmp_path, {"handle": "test"})
    plan = preview_import(tmp_path, service.snapshot(library))
    other = ArtistService(tmp_path / "artists.json")
    other.save(library, first, new=True)
    with pytest.raises(LibraryError, match="刷新"):
        apply_import(library, service, plan, (0,))
    assert service.load(library) == (first,)
    with pytest.raises(LibraryError, match="素材库"):
        ArtistService(library.root / "artists.json").store_avatar(tmp_path / _picture(tmp_path)["file"])


def test_unknown_or_malformed_manifest(tmp_path: Path) -> None:
    path = _sheet(tmp_path)
    for raw in ('[]', '{"format":"artist-inbox","version":true,"accounts":[]}',
                '{"format":"artist-inbox","version":1,"accounts":[],"accounts":[]}', '{'):
        path.write_text(raw, encoding="utf8")
        with pytest.raises(LibraryError):
            preview_import(tmp_path, ())


def test_legacy_manual_avatar_candidates_are_scoped_to_account_folder(tmp_path: Path) -> None:
    folder = tmp_path / "artists" / "at_alpha"
    folder.mkdir(parents=True)
    with Image.new("RGB", (32, 32), "red") as im:
        im.save(folder / "avatar.png")
    _sheet(tmp_path, {"key": "at_alpha", "handle": "Alpha"},
           {"handle": "Beta", "avatars": [{"file": "artists/at_alpha/avatar.png"}]}, legacy=True)
    plan = preview_import(tmp_path, ())
    assert plan.rows[0].preview
    assert not plan.rows[1].preview and "与账号不符" in plan.rows[1].reason
