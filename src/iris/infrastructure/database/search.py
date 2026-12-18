"""Build the shared count/page predicate from fixed SQL and bound query values."""

from unicodedata import normalize
from uuid import UUID

from iris.domain.assets import AssetQuery


def fold_text(value: str) -> str:
    return normalize("NFC", value).casefold()


def asset_filter(
    query: AssetQuery, folder_id: UUID | None, *, trashed: bool = False
) -> tuple[str, list[str | int | float]]:
    clauses = ["a.imported_at IS NOT NULL"]
    clauses.append("a.deleted_at IS NOT NULL" if trashed else "a.deleted_at IS NULL")
    params: list[str | int | float] = []
    if folder_id is not None:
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
        if color.tolerance == 0:
            clauses.append("EXISTS (SELECT 1 FROM colors c WHERE c.asset_id = a.id AND c.hex = ?)")
            params.append(color.hex)
        else:
            clauses.append("""
                EXISTS (SELECT 1 FROM colors c WHERE c.asset_id = a.id AND
                    (c.lab_l - ?) * (c.lab_l - ?) +
                    (c.lab_a - ?) * (c.lab_a - ?) +
                    (c.lab_b - ?) * (c.lab_b - ?) <= ?)
            """)
            for coordinate in color.lab:
                params.extend((coordinate, coordinate))
            # Squaring a rounded boundary distance may lose a few ULPs.
            params.append(color.tolerance ** 2 * (1 + 1e-15))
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
