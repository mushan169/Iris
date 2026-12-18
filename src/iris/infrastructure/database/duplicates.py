"""Keep one versioned perceptual hash per asset, separate from its SHA-256 identity."""

from uuid import UUID

from iris.domain.assets import AssetUnavailableError
from iris.domain.duplicates import HASH_ALGORITHM
from iris.domain.library import LibraryError
from iris.infrastructure.database.access import LibraryRepository


def _digest(value: bytes) -> bytes:
    if not isinstance(value, bytes) or len(value) != 8:
        raise LibraryError("素材感知哈希必须为 8 字节。")
    return value


class SQLiteDuplicateRepository(LibraryRepository):
    def pending(self) -> tuple[UUID, ...]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT a.id FROM assets a
                LEFT JOIN asset_hashes h ON h.asset_id = a.id AND h.algorithm = ?
                WHERE a.imported_at IS NOT NULL AND a.deleted_at IS NULL AND h.asset_id IS NULL
                ORDER BY a.imported_at, a.id
            """, (HASH_ALGORITHM,))
            return tuple(UUID(row["id"]) for row in rows)

    def save(self, asset_id: UUID, digest: bytes) -> None:
        # An asset may have moved to the trash while its original was being decoded.
        with self._connect(write=True) as db:
            result = db.execute("""
                INSERT INTO asset_hashes(asset_id, algorithm, digest)
                SELECT id, ?, ? FROM assets
                WHERE id = ? AND imported_at IS NOT NULL AND deleted_at IS NULL
                ON CONFLICT(asset_id) DO UPDATE
                SET algorithm = excluded.algorithm, digest = excluded.digest
            """, (HASH_ALGORITHM, _digest(digest), str(asset_id)))
            if result.rowcount == 0:
                raise AssetUnavailableError("只能为已导入且未删除的素材保存感知哈希。")

    def hashes(self) -> tuple[tuple[UUID, bytes], ...]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT h.asset_id, h.digest FROM asset_hashes h JOIN assets a ON a.id = h.asset_id
                WHERE h.algorithm = ? AND a.imported_at IS NOT NULL AND a.deleted_at IS NULL
                ORDER BY h.asset_id
            """, (HASH_ALGORITHM,))
            return tuple((UUID(row["asset_id"]), _digest(row["digest"])) for row in rows)
