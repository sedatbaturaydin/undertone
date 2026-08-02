"""Bellek içi repository implementasyonu.

`DATABASE_URL` ayarlı olmadığında devreye girer; böylece hiçbir dış servis anahtarı
olmadan `pnpm api:dev` çalışmaya devam eder (app/core/config.py'ın felsefesi). Endpoint
testleri de bunu kullanır, o yüzden testlerin veritabanına ihtiyacı olmaz.

Süreç ömrüyle sınırlıdır: yeniden başlatmada veri kaybolur.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.schemas.generation import Generation
from app.schemas.integration import ProviderConnection
from app.schemas.listening import Snapshot, SnapshotType
from app.services.music.models import TimeRange

# `email` meşru olarak None olabildiği için "kayıt yok" durumunu ayırt etmek üzere
# ayrı bir sentinel kullanılıyor.
_MISSING = object()


class InMemoryUserRepository:
    def __init__(self) -> None:
        self.emails: dict[str, str | None] = {}
        self._generations: InMemoryGenerationRepository | None = None
        self._connections: InMemoryStreamingConnectionRepository | None = None
        self._snapshots: InMemoryListeningSnapshotRepository | None = None

    def bind_generations(self, generations: InMemoryGenerationRepository) -> None:
        """Silme sırasında veritabanı cascade'ini taklit edebilmek için bağlanır."""
        self._generations = generations

    def bind_connections(self, connections: InMemoryStreamingConnectionRepository) -> None:
        """Silme sırasında veritabanı cascade'ini taklit edebilmek için bağlanır."""
        self._connections = connections

    def bind_snapshots(self, snapshots: InMemoryListeningSnapshotRepository) -> None:
        """Silme sırasında veritabanı cascade'ini taklit edebilmek için bağlanır."""
        self._snapshots = snapshots

    async def ensure_user(self, user_id: str, email: str | None) -> None:
        self.emails[user_id] = email

    async def delete_user(self, user_id: str) -> bool:
        existed = self.emails.pop(user_id, _MISSING) is not _MISSING
        if self._generations is not None:
            self._generations.drop_user(user_id)
        if self._connections is not None:
            self._connections.drop_user(user_id)
        if self._snapshots is not None:
            self._snapshots.drop_user(user_id)
        return existed


class InMemoryGenerationRepository:
    def __init__(self) -> None:
        self._store: dict[str, dict[str, Generation]] = {}

    async def create(self, user_id: str, generation: Generation) -> Generation:
        self._store.setdefault(user_id, {})[generation.id] = generation
        return generation

    async def get(self, user_id: str, generation_id: str) -> Generation | None:
        return self._store.get(user_id, {}).get(generation_id)

    async def list_for_user(self, user_id: str) -> list[Generation]:
        items = self._store.get(user_id, {}).values()
        return sorted(items, key=lambda g: g.created_at, reverse=True)

    def drop_user(self, user_id: str) -> None:
        self._store.pop(user_id, None)


class InMemoryStreamingConnectionRepository:
    def __init__(self) -> None:
        # (user_id, provider) → bağlantı
        self._store: dict[tuple[str, str], ProviderConnection] = {}

    async def upsert(self, user_id: str, connection: ProviderConnection) -> ProviderConnection:
        self._store[(user_id, connection.provider)] = connection
        return connection

    async def get(self, user_id: str, provider: str) -> ProviderConnection | None:
        return self._store.get((user_id, provider))

    async def store_access_token(
        self,
        user_id: str,
        provider: str,
        encrypted_access_token: str,
        expires_at: datetime,
    ) -> None:
        existing = self._store.get((user_id, provider))
        if existing is None:
            return
        self._store[(user_id, provider)] = existing.model_copy(
            update={
                "encrypted_access_token": encrypted_access_token,
                "access_token_expires_at": expires_at,
            }
        )

    async def mark_disconnected(self, user_id: str, provider: str) -> bool:
        existing = self._store.get((user_id, provider))
        if existing is None:
            return False
        self._store[(user_id, provider)] = existing.model_copy(
            update={
                "disconnected_at": datetime.now(UTC),
                "encrypted_refresh_token": None,
                "encrypted_access_token": None,
                "access_token_expires_at": None,
            }
        )
        return True

    def drop_user(self, user_id: str) -> None:
        for key in [k for k in self._store if k[0] == user_id]:
            del self._store[key]


class InMemoryListeningSnapshotRepository:
    def __init__(self) -> None:
        # (user_id, provider, snapshot_type, time_range) → snapshot
        self._store: dict[tuple[str, str, str, str | None], Snapshot] = {}

    async def replace(self, user_id: str, provider: str, snapshots: list[Snapshot]) -> None:
        for snapshot in snapshots:
            key = (
                user_id,
                provider,
                snapshot.snapshot_type.value,
                snapshot.time_range.value if snapshot.time_range else None,
            )
            self._store[key] = snapshot

    async def get(
        self,
        user_id: str,
        provider: str,
        snapshot_type: SnapshotType,
        time_range: TimeRange | None,
    ) -> Snapshot | None:
        key = (user_id, provider, snapshot_type.value, time_range.value if time_range else None)
        return self._store.get(key)

    async def last_captured_at(self, user_id: str, provider: str) -> datetime | None:
        stamps = [
            s.captured_at for k, s in self._store.items() if k[0] == user_id and k[1] == provider
        ]
        return max(stamps) if stamps else None

    def drop_user(self, user_id: str) -> None:
        for key in [k for k in self._store if k[0] == user_id]:
            del self._store[key]
