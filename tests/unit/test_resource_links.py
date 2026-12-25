"""Exercise the offline personal directory with disposable profiles and no browser."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from iris.domain.library import LibraryError
from iris.infrastructure.storage import resource_links as storage
from iris.services import resource_links
from iris.services.resource_links import Link, LinkService, ResourceTopic, topic_links, url_key, validate_link
from iris.services.resources import Resource

BRUSH = Link(Resource("笔刷", "https://example.org/csp?type=brush", "CSP", "勾线"),
             ("草图", "速写"), "常用笔尖", custom=True)
PALETTE = Link(Resource("色板", "https://example.org/csp?type=color", "CSP", "肤色"), custom=True)


@pytest.mark.parametrize(("topic", "category", "tag"), [
    (ResourceTopic.COLORS, "配色", "PALETTE"),
    (ResourceTopic.POSES, "人体动态", "Gesture"),
    (ResourceTopic.LIGHT, "光影构图", "Light"),
])
def test_tool_topics_prioritize_categories_and_tags_without_mining_notes_or_urls(
    topic: ResourceTopic, category: str, tag: str,
) -> None:
    fallback = Link(Resource("示例", "https://example.org/1", "其他", category), pinned=True)
    tagged = Link(Resource("示例", "https://example.org/2", "练习", ""), tags=(tag,))
    direct = Link(Resource(category, "https://example.org/3", category, ""), tags=(tag,))
    irrelevant = Link(Resource("示例", f"https://example.org/{tag}", "其他", ""), note=category)
    links = [fallback, tagged, direct, irrelevant]
    assert topic_links(links, topic) == [tagged, direct, fallback]
    assert topic_links(links, topic, prioritize=False) == [fallback, tagged, direct]


def test_builtin_refresh_updates_description_and_retains_notes(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "用户" / "资料.json"
    service = LinkService(path)
    original = service.load().links[0]
    url = original.resource.url
    assert not path.exists()
    with pytest.raises(LibraryError):
        service.remove(url)
    with pytest.raises(LibraryError):
        service.save(replace(original, resource=replace(original.resource, name="改名")), url)
    service.favorite(url)
    service.pin(url)
    service.save(replace(original, tags=("手部",), note="姿势"), url)
    service.visit(url)
    updated = replace(original.resource, purpose="目录更新")
    monkeypatch.setattr(resource_links, "catalog", lambda: (updated,))
    changed = replace(original, resource=updated, tags=("手部",), note="姿势", favorite=True, pinned=True)
    assert LinkService(path).load().links == (changed,)
    monkeypatch.setattr(resource_links, "catalog", lambda: ())
    # Merely reading the new catalog never rewrites the user's snapshot.
    assert LinkService(path).load().links == (replace(changed, resource=original.resource, custom=True),)


def test_custom_links_order_deduplication_and_recent_history(tmp_path: Path) -> None:
    path = tmp_path / "links.json"
    service = LinkService(path)
    brush, palette = BRUSH.resource.url, PALETTE.resource.url
    service.save(BRUSH)
    service.save(PALETTE)
    service.visit(brush)
    service.visit(palette)
    service.visit(brush)
    assert service.move(palette, -1).links[-2:] == (PALETTE, BRUSH)
    saved = path.read_bytes()
    with pytest.raises(LibraryError, match="已经存在"):
        service.save(replace(BRUSH, note="不要覆盖"))
    with pytest.raises(LibraryError, match="已经存在"):
        service.save(BRUSH, palette)
    assert path.read_bytes() == saved
    reopened = LinkService(path)
    assert reopened.load().recent == (brush, palette)
    new_url = "https://example.org/new"
    renamed = replace(BRUSH, resource=replace(BRUSH.resource, url=new_url))
    assert reopened.save(renamed, brush).recent == (palette,)
    reopened.visit(new_url)
    assert reopened.remove(palette).recent == (new_url,)
    reopened.favorite(new_url)
    assert not reopened.clear_recent().recent
    assert LinkService(path).load().links[-1] == replace(renamed, favorite=True)


def test_profile_round_trip_and_cancelled_import_preserve_local_data(tmp_path: Path) -> None:
    profile = LinkService(tmp_path / "first.json")
    builtin = profile.load().links[0]
    url = builtin.resource.url
    profile.save(replace(builtin, tags=("手",), note="素材"), url)
    profile.save(BRUSH)
    profile.save(PALETTE)
    profile.favorite(url)
    profile.pin(url)
    profile.visit(url)
    output = tmp_path / "导出.json"
    assert profile.export_file(output) == 3
    assert "recent" not in json.loads(output.read_text(encoding="utf-8"))
    other_path = tmp_path / "second.json"
    other = LinkService(other_path)
    local = replace(BRUSH, note="本机备注")
    other.save(local)
    before = other_path.read_bytes()
    preview = other.preview(output)
    assert preview.duplicates == (BRUSH,) and len(preview.additions) == 2
    assert other_path.read_bytes() == before
    merged = other.merge(preview)
    assert not merged.recent
    assert merged.find(url) == replace(builtin, tags=("手",), note="素材", favorite=True, pinned=True)
    assert merged.links[-2:] == (local, PALETTE)
    again = other.preview(output)
    assert not again.additions and len(again.duplicates) == 3
    assert LinkService(other_path).load() == merged
    with pytest.raises(LibraryError):
        other.merge(preview)


def test_validation_and_memory_only_session() -> None:
    assert url_key("HTTP://EXAMPLE.ORG") == url_key("http://example.org/")
    assert url_key("https://example.org/A") != url_key("https://example.org/a")
    edited = replace(BRUSH, tags=(" 草图", "草图", "速写"), note=" 常用笔尖 ")
    assert validate_link(edited) == BRUSH
    service = LinkService(None)
    assert service.save(edited) == service.load()
    assert service.favorite(BRUSH.resource.url).links[-1].favorite
    assert not service.favorite(BRUSH.resource.url).links[-1].favorite
    assert service.pin(BRUSH.resource.url).links[-1].pinned
    assert not service.pin(BRUSH.resource.url).links[-1].pinned
    with pytest.raises(LibraryError):
        service.visit("https://not-listed.test/")


@pytest.mark.parametrize("link", [
    replace(BRUSH, resource=replace(BRUSH.resource, url=invalid))
    for invalid in ("https://user:secret@example.org/", "file:///C:/secret", "D:\\local", "bad", "")
] + [
    replace(BRUSH, resource=replace(BRUSH.resource, name="  ")),
    replace(BRUSH, tags=("a" * 41,)),
    replace(BRUSH, note="x" * 2001),
    replace(BRUSH, note="\x00"),
    replace(BRUSH, tags=tuple(str(i) for i in range(31))),
])
def test_reject_invalid_input_before_writing(tmp_path: Path, link: Link) -> None:
    path = tmp_path / "links.json"
    with pytest.raises(LibraryError):
        LinkService(path).save(link)
    assert not path.exists()


def test_export_only_to_new_files_outside_managed_locations(tmp_path: Path) -> None:
    path = tmp_path / "links.json"
    service = LinkService(path)
    service.save(BRUSH)
    old = path.read_bytes()
    existing = tmp_path / "existing.json"
    existing.write_bytes(b"keep")
    library = tmp_path / "library"
    library.mkdir()
    (library / "library.db").touch()
    for target in (path, existing, library / "export.json", tmp_path / "bad.ini"):
        with pytest.raises(LibraryError):
            service.export_file(target)
    assert existing.read_bytes() == b"keep" and path.read_bytes() == old
    assert not (library / "export.json").exists()
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("raw", [b"", b'{"a": 1, "a": 2}', b"\xff", b"{}",
                                 b'{"format":"iris.resource-links","version":1,"links":[{}]}',
                                 b" " * (4 * 1024 * 1024 + 1)])
def test_invalid_files_do_not_replace_data(tmp_path: Path, raw: bytes) -> None:
    path = tmp_path / "broken.json"
    path.write_bytes(raw)
    broken = LinkService(path)
    with pytest.raises(LibraryError):
        broken.load()
    with pytest.raises(LibraryError):
        broken.save(BRUSH)
    with pytest.raises(LibraryError):
        LinkService(None).preview(path)
    assert path.read_bytes() == raw


def test_reject_external_change_until_reload_and_keep_newer_data(tmp_path: Path) -> None:
    path = tmp_path / "links.json"
    service = LinkService(path)
    service.save(BRUSH)
    updated = LinkService(path).save(PALETTE)
    with pytest.raises(LibraryError, match="刷新"):
        service.visit(BRUSH.resource.url)
    assert service.load() == updated
    assert service.visit(BRUSH.resource.url).links == updated.links


def test_two_profiles_writing_simultaneously_require_reload(tmp_path: Path) -> None:
    path = tmp_path / "links.json"
    left, right = LinkService(path), LinkService(path)
    assert left.load() == right.load()
    with ThreadPoolExecutor(max_workers=2) as executor:
        jobs = (executor.submit(left.save, BRUSH), executor.submit(right.save, PALETTE))
        errors = [job.exception() for job in jobs if job.exception()]
    assert len(errors) == 1 and isinstance(errors[0], LibraryError)
    assert LinkService(path).load().links[-1] in (BRUSH, PALETTE)


def test_save_failure_retains_file_and_cached_state(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "links.json"
    service = LinkService(path)
    saved = service.save(BRUSH)
    before = path.read_bytes()

    def refuse(*args) -> None:
        raise PermissionError

    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "replace", refuse)
        with pytest.raises(LibraryError, match="保存失败"):
            service.remove(BRUSH.resource.url)
    assert path.read_bytes() == before and not list(tmp_path.glob("*.tmp"))
    assert LinkService(path).load() == saved
    assert service.favorite(BRUSH.resource.url).links[-1].favorite


def test_import_skips_later_duplicate_and_refuses_unsafe_file_as_a_whole(tmp_path: Path) -> None:
    transfer = tmp_path / "sites.json"
    previous = LinkService(None)
    previous.save(BRUSH)
    previous.export_file(transfer)
    data = json.loads(transfer.read_bytes())
    data["links"].append(dict(data["links"][0], note="重复项"))
    transfer.write_text(json.dumps(data), encoding="utf-8")
    profile = tmp_path / "profile.json"
    service = LinkService(profile)
    preview = service.preview(transfer)
    assert preview.additions == (BRUSH,)
    assert preview.duplicates == (replace(BRUSH, note="重复项"),)
    data["links"][1]["resource"]["url"] = "file:///C:/private"
    transfer.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(LibraryError, match="HTTP"):
        service.preview(transfer)
    assert not profile.exists()


def test_recent_items_are_unique_and_bounded(monkeypatch) -> None:
    monkeypatch.setattr(resource_links, "MAX_RECENT", 2)
    service = LinkService(None)
    first, second, third = (item.resource.url for item in service.load().links[:3])
    for url in (first, second, first, third):
        state = service.visit(url)
    assert state.recent == (third, first)
