"""Build the shared count/page predicate from fixed SQL and bound query values."""

import sqlite3
from collections.abc import Sequence
from unicodedata import normalize
from uuid import UUID

from iris.domain.assets import AssetQuery
from iris.domain.colors import ColorFilter, ColorRange, ColorSwatch, InvalidPaletteError


def fold_text(value: str) -> str:
    return normalize("NFC", value).casefold()


def color_predicate(color: ColorFilter) -> tuple[str, list[str | float]]:
    """One swatch of the colors table (alias c), shared by all color searches."""
    if color.tolerance == 0:
        return "c.hex = ?", [color.hex]
    params: list[str | float] = []
    for coordinate in color.lab:
        params.extend((coordinate, coordinate))
    # Squaring a rounded boundary distance may lose a few ULPs.
    params.append(color.tolerance ** 2 * (1 + 1e-15))
    return """(
        (c.lab_l - ?) * (c.lab_l - ?) +
        (c.lab_a - ?) * (c.lab_a - ?) +
        (c.lab_b - ?) * (c.lab_b - ?) <= ?
    )""", params


def _assignments(ranges: Sequence[ColorRange]) -> tuple[str, list[str | float]]:
    """Join one candidate set per condition, never consuming a rank twice."""
    joins = []
    params: list[str | float] = []
    ranks = []
    for index, item in enumerate(ranges):
        predicate, values = color_predicate(item.color)
        params.extend((*values, item.min_weight, item.max_weight))
        # Only the loop index contributes to identifiers. All values are bound.
        candidate = (
            "(SELECT asset_id, rank FROM colors c "
            f"WHERE {predicate} AND c.weight BETWEEN ? AND ?) c{index}"
        )
        if index:
            joins.append(
                f"JOIN {candidate} ON c{index}.asset_id = c0.asset_id "
                f"AND c{index}.rank NOT IN ({', '.join(ranks)})"
            )
        else:
            joins.append(f"FROM {candidate}")
        ranks.append(f"c{index}.rank")
    return " ".join(joins), params


def swatch(row: sqlite3.Row, prefix: str = "") -> ColorSwatch:
    try:
        return ColorSwatch(
            row[prefix + "hex"],
            (row[prefix + "lab_l"], row[prefix + "lab_a"], row[prefix + "lab_b"]),
            row[prefix + "weight"],
        )
    except ValueError as exc:
        raise InvalidPaletteError("主色记录无效，请重新提取。") from exc


def matched_colors(
    db: sqlite3.Connection, keys: tuple[str, ...], ranges: tuple[ColorRange, ...],
) -> dict[str, tuple[ColorSwatch, ...]]:
    """Pick the first complete assignment per asset, only for the requested page."""
    if not keys:
        return {}
    source, params = _assignments(ranges)
    indices = range(len(ranges))
    ranks = ", ".join(f"c{i}.rank" for i in indices)
    chosen = ", ".join(f"m{i}.rank" for i in indices)
    joins = " ".join(f"JOIN colors m{i} ON m{i}.asset_id = a.id" for i in indices)
    columns = ", ".join(
        f"m{i}.{field} AS m{i}_{field}"
        for i in indices for field in ("hex", "lab_l", "lab_a", "lab_b", "weight")
    )
    placeholders = ", ".join("?" for _ in keys)
    # Resolve one ordered rank tuple, then read its swatches via (asset_id, rank).
    # A five-color query can yield up to 120 assignments for a single asset.
    rows = db.execute(f"""
        SELECT a.id, {columns} FROM assets a {joins}
        WHERE a.id IN ({placeholders}) AND ({chosen}) = (
            SELECT {ranks} {source} WHERE c0.asset_id = a.id ORDER BY {ranks} LIMIT 1
        )
    """, (*keys, *params))
    return {
        row["id"]: tuple(swatch(row, f"m{i}_") for i in indices)
        for row in rows
    }


def asset_filter(
    query: AssetQuery, folder_id: UUID | None, *, trashed: bool = False
) -> tuple[str, list[str | int | float]]:
    clauses = ["a.imported_at IS NOT NULL"]
    clauses.append("a.deleted_at IS NOT NULL" if trashed else "a.deleted_at IS NULL")
    params: list[str | int | float] = []
    if folder_id is not None:
        if query.include_subfolders:
            # UNION stops at revisited folders. IN returns each asset once even
            # when linked to several folders in the same branch.
            clauses.append("""a.id IN (
                WITH RECURSIVE subtree(id) AS (
                    SELECT id FROM folders WHERE id = ?
                    UNION
                    SELECT f.id FROM folders f JOIN subtree s ON f.parent_id = s.id
                )
                SELECT af.asset_id FROM subtree s JOIN asset_folders af ON af.folder_id = s.id
            )""")
        else:
            clauses.append("a.id IN (SELECT asset_id FROM asset_folders WHERE folder_id = ?)")
        params.append(str(folder_id))
    if query.rating is not None:
        clauses.append("a.rating = ?")
        params.append(query.rating)
    if query.format is not None:
        clauses.append("a.format = ?")
        params.append(query.format)
    if query.orientation:
        clauses.append({
            "landscape": "a.width > a.height",
            "portrait": "a.width < a.height",
            "square": "a.width = a.height",
        }[query.orientation])
    if query.tag:
        clauses.append(
            "a.id IN (SELECT asset_id FROM asset_tags "
            "WHERE tag_id = (SELECT id FROM tags WHERE name_key = ?))"
        )
        params.append(fold_text(query.tag.strip()))
    if color := query.color:
        # One match per asset, even if several swatches are inside the Lab sphere.
        condition, values = color_predicate(color)
        clauses.append(f"EXISTS (SELECT 1 FROM colors c WHERE c.asset_id = a.id AND {condition})")
        params.extend(values)
    if query.color_ranges:
        # Reject short palettes first. Within EXISTS we can start with the
        # tightest tolerances without changing the eventual query-order match.
        ranges = sorted(
            query.color_ranges, key=lambda r: (r.color.tolerance, r.max_weight - r.min_weight),
        )
        clauses.append(
            "EXISTS (SELECT 1 FROM palettes p WHERE p.asset_id = a.id AND p.color_count >= ?)"
        )
        params.append(len(ranges))
        source, values = _assignments(ranges)
        clauses.append(f"EXISTS (SELECT 1 {source} WHERE c0.asset_id = a.id)")
        params.extend(values)
    term = fold_text(query.text.strip())
    if term:
        # IN avoids duplicate assets when several tags match the same phrase.
        fields = {
            "name": "instr(iris_fold(a.name), ?) > 0",
            "author": "instr(iris_fold(a.author), ?) > 0",
            "note": "instr(iris_fold(a.note), ?) > 0",
            "source_url": "instr(iris_fold(a.source_url), ?) > 0",
            "tag": (
                "a.id IN (SELECT at.asset_id FROM asset_tags at "
                "JOIN tags t ON t.id = at.tag_id WHERE instr(t.name_key, ?) > 0)"
            ),
        }
        terms = list(fields.values()) if query.field == "all" else [fields[query.field]]
        clauses.append("(" + " OR ".join(terms) + ")")
        params.extend([term] * len(terms))
    return " AND ".join(clauses), params
