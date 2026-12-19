"""Selection summaries and atomic metadata edits for published assets."""

import sqlite3
from collections import Counter
from collections.abc import Iterator
from itertools import batched
from uuid import UUID, uuid4

from iris.domain.library import LibraryError
from iris.domain.metadata import MetadataPatch, MetadataSelection, TagUsage
from iris.infrastructure.database.access import LibraryRepository


def _batches(asset_ids: tuple[UUID, ...]) -> Iterator[tuple[str, tuple[str, ...]]]:
    # Stay below SQLite's legacy parameter limit, even with extra field parameters.
    for ids in batched(asset_ids, 500):
        yield ",".join("?" for _ in ids), tuple(map(str, ids))


def _check_count(found: int, expected: int) -> None:
    if found != expected:
        raise LibraryError("所选素材不存在或尚未完成导入，请刷新后重试。")


def _tag_id(db: sqlite3.Connection, name: str, *, create: bool) -> str | None:
    key = name.casefold()
    if create:
        db.execute(
            "INSERT INTO tags(id, name, name_key) VALUES (?, ?, ?) "
            "ON CONFLICT(name_key) DO NOTHING",
            (str(uuid4()), name, key),
        )
    row = db.execute("SELECT id FROM tags WHERE name_key = ?", (key,)).fetchone()
    return row[0] if row else None


class SQLiteMetadataRepository(LibraryRepository):
    def add_suggested_tags(self, asset_id: UUID, names: tuple[str, ...]) -> int:
        with self._connect(write=True) as db:
            key = str(asset_id)
            if db.execute("""
                SELECT 1 FROM assets WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL
            """, (key,)).fetchone() is None:
                raise LibraryError("这张素材已不可用，请关闭建议并刷新。")
            added = 0
            for name in names:
                tag_id = _tag_id(db, name, create=True)
                # A concurrent manual addition owns its original source and spelling.
                added += db.execute("""
                    INSERT INTO asset_tags(asset_id, tag_id, source) VALUES (?, ?, 'ai_confirmed')
                    ON CONFLICT(asset_id, tag_id) DO NOTHING
                """, (key, tag_id)).rowcount
            return added

    def list_tags(self) -> tuple[str, ...]:
        with self._connect() as db:
            return tuple(row[0] for row in db.execute("SELECT name FROM tags ORDER BY name_key"))

    def read(self, asset_ids: tuple[UUID, ...], *, assigned_only: bool = False) -> MetadataSelection:
        with self._connect() as db:
            common = {}
            counts: Counter[str] = Counter()
            for placeholders, ids in _batches(asset_ids):
                rows = db.execute(
                    "SELECT rating, author, source_url, note FROM assets "
                    f"WHERE imported_at IS NOT NULL AND deleted_at IS NULL AND id IN ({placeholders})", ids,
                )
                found = 0
                for row in rows:
                    found += 1
                    if not common:
                        common = dict(row)
                    else:
                        for key, value in common.items():
                            if value != row[key]:
                                common[key] = None
                _check_count(found, len(ids))
                if assigned_only and len(asset_ids) == 1:
                    # Browsing one image must not load the library's entire tag vocabulary.
                    tags = tuple(TagUsage(row[0], 1) for row in db.execute(
                        "SELECT t.name FROM asset_tags AS a JOIN tags AS t ON a.tag_id = t.id "
                        "WHERE a.asset_id = ? ORDER BY t.name_key", ids,
                    ))
                    return MetadataSelection(asset_ids=asset_ids, tag_usage=tags, **common)
                for tag_id, count in db.execute(
                    "SELECT tag_id, count(*) FROM asset_tags "
                    f"WHERE asset_id IN ({placeholders}) GROUP BY tag_id", ids,
                ):
                    counts[tag_id] += count
            tags = tuple(
                TagUsage(name, counts[key])
                for key, name in db.execute("SELECT id, name FROM tags ORDER BY name_key")
                if not assigned_only or key in counts
            )
        return MetadataSelection(asset_ids=asset_ids, tag_usage=tags, **common)

    def update(
        self, asset_ids: tuple[UUID, ...], patch: MetadataPatch, *, require_empty_source: bool = False,
    ) -> None:
        fields = (patch.rating, patch.author, patch.source_url, patch.note)
        with self._connect(write=True) as db:
            additions = [_tag_id(db, name, create=True) for name in patch.add_tags]
            removals = [_tag_id(db, name, create=False) for name in patch.remove_tags]
            for placeholders, ids in _batches(asset_ids):
                visible = f"imported_at IS NOT NULL AND deleted_at IS NULL AND id IN ({placeholders})"
                found = db.execute(f"SELECT count(*) FROM assets WHERE {visible}", ids).fetchone()[0]
                _check_count(found, len(ids))
                if require_empty_source and db.execute(
                    f"SELECT 1 FROM assets WHERE {visible} AND source_url <> '' LIMIT 1", ids,
                ).fetchone():
                    raise LibraryError("来源已被更新，请取消编辑并重新查看素材。")
                if any(field is not None for field in fields):
                    db.execute(
                        "UPDATE assets SET rating = coalesce(?, rating), author = coalesce(?, author), "
                        "source_url = coalesce(?, source_url), note = coalesce(?, note) "
                        f"WHERE {visible}", (*fields, *ids),
                    )
                for tag_id in additions:
                    db.execute(
                        "INSERT INTO asset_tags(asset_id, tag_id) "
                        f"SELECT id, ? FROM assets WHERE {visible} "
                        "ON CONFLICT(asset_id, tag_id) DO NOTHING", (tag_id, *ids),
                    )
                for tag_id in removals:
                    if tag_id is not None:
                        db.execute(
                            f"DELETE FROM asset_tags WHERE tag_id = ? AND asset_id IN ({placeholders})",
                            (tag_id, *ids),
                        )
