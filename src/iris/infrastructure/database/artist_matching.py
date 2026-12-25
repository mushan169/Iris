"""Read only the fields needed to review attribution, in one library snapshot."""

from dataclasses import dataclass
from itertools import batched
from uuid import UUID

from iris.infrastructure.database.access import LibraryRepository

_PROFILE_LINE = "画师主页  "
_URL_LIMIT = 4096


@dataclass(frozen=True, slots=True)
class WorkCredit:
    id: UUID
    name: str
    source_url: str
    author: str
    profile_url: str = ""


def _credit(key: str, name: str, source: str, author: str, hint: str) -> WorkCredit:
    # Only the first line participates in matching and stale-review detection.
    line, newline, _ = hint.partition("\n")
    if newline:
        line = line.removesuffix("\r")
    if len(line) > _URL_LIMIT or line.strip() != line:
        line = ""
    return WorkCredit(UUID(key), name, source, author, line)


class WorkCredits(LibraryRepository):
    def read(self, selection: tuple[UUID, ...] | None) -> tuple[WorkCredit, ...]:
        """None means the whole library. An empty selection must not expand to all."""
        # Do not materialize whole notes for a full-library scan. The two extra
        # characters distinguish a maximum-size URL plus CRLF from a truncated URL.
        sql = (
            "SELECT id, name, source_url, author, "
            "CASE WHEN substr(note, 1, ?) = ? THEN substr(note, ?, ?) ELSE '' END FROM assets "
            "WHERE imported_at IS NOT NULL AND deleted_at IS NULL"
        )
        params = (len(_PROFILE_LINE), _PROFILE_LINE, len(_PROFILE_LINE) + 1, _URL_LIMIT + 2)
        with self._connect() as db:
            if selection is None:
                rows = db.execute(sql + " ORDER BY imported_at DESC, id", params)
                return tuple(_credit(*row) for row in rows)
            by_id = {}
            ids = tuple(dict.fromkeys(selection))
            for group in batched(ids, 500):
                placeholders = ",".join("?" for _ in group)
                rows = db.execute(
                    f"{sql} AND id IN ({placeholders})", (*params, *map(str, group)),
                )
                for row in rows:
                    work = _credit(*row)
                    by_id[work.id] = work
            return tuple(by_id[key] for key in ids if key in by_id)
