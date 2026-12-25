"""Atomic storage and coverage of derived palettes for visible images."""

import math
import sqlite3
from uuid import UUID

from iris.domain.assets import AssetQuery, AssetUnavailableError
from iris.domain.colors import (
    MAX_COLORS, ColorPairHit, ColorPairPage, ColorRange, ColorSwatch, InvalidPaletteError,
)
from iris.infrastructure.database.access import LibraryRepository
from iris.infrastructure.database.assets import SQLiteAssetRepository
from iris.infrastructure.database.search import swatch


def require_visible_asset(db: sqlite3.Connection, key: str) -> None:
    if db.execute("""
        SELECT 1 FROM assets WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL
    """, (key,)).fetchone() is None:
        raise AssetUnavailableError("只能访问已导入且未删除素材的色板。")


def _check_palette(colors: tuple[ColorSwatch, ...]) -> None:
    if len(colors) > MAX_COLORS or any(a.weight < b.weight for a, b in zip(colors, colors[1:])):
        raise InvalidPaletteError("主色数量或排列顺序无效。")
    if colors and not math.isclose(math.fsum(c.weight for c in colors), 1.0):
        raise InvalidPaletteError("主色占比总和无效。")


class SQLitePaletteRepository(LibraryRepository):
    def get(self, asset_id: UUID) -> tuple[ColorSwatch, ...] | None:
        key = str(asset_id)
        with self._connect() as db:
            require_visible_asset(db, key)
            header = db.execute(
                "SELECT color_count FROM palettes WHERE asset_id = ?", (key,)
            ).fetchone()
            if header is None:
                return None
            rows = db.execute("""
                SELECT rank, lab_l, lab_a, lab_b, hex, weight FROM colors
                WHERE asset_id = ? ORDER BY rank
            """, (key,)).fetchall()
            if len(rows) != header["color_count"] or any(
                row["rank"] != rank for rank, row in enumerate(rows, 1)
            ):
                raise InvalidPaletteError("色板记录不完整，请重新提取。")
            colors = tuple(swatch(row) for row in rows)
            _check_palette(colors)
            return colors

    def search_pair(
        self, first: ColorRange, second: ColorRange, *, offset: int, limit: int,
    ) -> ColorPairPage:
        query = AssetQuery(color_ranges=(first, second))
        page = SQLiteAssetRepository(self.library).list_assets("newest", offset, limit, query=query)
        items = tuple(ColorPairHit(asset.id, *asset.matched_colors) for asset in page.items)
        return ColorPairPage(items, page.total, page.pending)

    def save(self, asset_id: UUID, colors: tuple[ColorSwatch, ...]) -> None:
        key = str(asset_id)
        _check_palette(colors)
        with self._connect(write=True) as db:
            require_visible_asset(db, key)
            # Cascade the old swatches inside this transaction so a failed write restores them.
            db.execute("DELETE FROM palettes WHERE asset_id = ?", (key,))
            db.execute("INSERT INTO palettes(asset_id, color_count) VALUES (?, ?)", (key, len(colors)))
            db.executemany("""
                INSERT INTO colors(asset_id, rank, lab_l, lab_a, lab_b, hex, weight)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, ((key, rank, *color.lab, color.hex, color.weight)
                  for rank, color in enumerate(colors, 1)))

    def pending(self) -> tuple[UUID, ...]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT a.id FROM assets a LEFT JOIN palettes p ON p.asset_id = a.id
                WHERE a.imported_at IS NOT NULL AND a.deleted_at IS NULL AND p.asset_id IS NULL
                ORDER BY a.imported_at, a.id
            """)
            return tuple(UUID(row["id"]) for row in rows)

    def counts(self) -> tuple[int, int]:
        with self._connect() as db:
            completed, total = db.execute("""
                SELECT count(p.asset_id), count(*) FROM assets a
                LEFT JOIN palettes p ON p.asset_id = a.id
                WHERE a.imported_at IS NOT NULL AND a.deleted_at IS NULL
            """).fetchone()
            return completed, total
