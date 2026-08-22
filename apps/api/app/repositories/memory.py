"""Bellek içi repository implementasyonu.

`DATABASE_URL` ayarlı olmadığında devreye girer; böylece hiçbir dış servis anahtarı
olmadan `pnpm api:dev` çalışmaya devam eder (app/core/config.py'ın felsefesi). Endpoint
testleri de bunu kullanır, o yüzden testlerin veritabanına ihtiyacı olmaz.

Süreç ömrüyle sınırlıdır: yeniden başlatmada veri kaybolur.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from app.schemas.generation import Generation, Playlist
from app.schemas.integration import ProviderConnection
from app.schemas.listening import Snapshot, SnapshotType
from app.services.catalog.models import CatalogMatch
from app.services.metadata.describe import merge_stored_llm_tags
from app.services.metadata.models import (
    ArtistMetadata,
    ArtistRef,
    CachedArtist,
    DescribeTarget,
    EnrichmentJobRecord,
    ResolvedArtist,
    SweepState,
    Tag,
    TagSource,
)
from app.services.music.models import TimeRange

# `email` meşru olarak None olabildiği için "kayıt yok" durumunu ayırt etmek üzere
# ayrı bir sentinel kullanılıyor.
_MISSING = object()


@dataclass
class _MemoryJob:
    """Kuyruk satırının değiştirilebilir bellek içi karşılığı.

    `EnrichmentJobRecord` frozen ve yalnızca talep sonucunu taşıyor; durum makinesi için
    değiştirilebilir bir kayıt gerekiyor.
    """

    id: str
    provider: str
    provider_entity_id: str
    name_hint: str
    scheduled_at: datetime
    genres_hint: list[str] = field(default_factory=list)
    status: str = "pending"
    attempts: int = 0
    last_error: str | None = None
    claimed_at: datetime | None = None
    completed_at: datetime | None = None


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

    async def delete(self, user_id: str, generation_id: str) -> bool:
        return self._store.get(user_id, {}).pop(generation_id, None) is not None

    def iter_all(self) -> Iterator[tuple[str, Generation]]:
        """(user_id, generation) çiftleri. `InMemoryPlaylistRepository` kullanıyor.

        Public yardımcı: playlist deposunun `_store`'a dışarıdan dokunmasını
        engelliyor.
        """
        for user_id, generations in self._store.items():
            yield from ((user_id, g) for g in generations.values())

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


class InMemoryArtistMetadataRepository:
    """Sanatçı kimliği ve metadata cache'i.

    `InMemoryUserRepository`'ye **bağlanmıyor**: bu depo kullanıcı kapsamlı değil ve
    kullanıcı silinince temizlenmemesi gerekiyor (spec §5). Diğer depoların
    `bind_*`/`drop_user` deseninin burada karşılığı yok.
    """

    def __init__(self) -> None:
        # (provider, provider_artist_id) → ResolvedArtist
        self._identities: dict[tuple[str, str], ResolvedArtist] = {}
        # mbid → ArtistMetadata
        self._metadata: dict[str, ArtistMetadata] = {}
        # mbid → LLM betimlemesinin denendiği an (negatif cache dahil)
        self._llm_attempted: dict[str, datetime] = {}
        # mbid → ham LLM yanıtı. SQL tarafındaki `llm_descriptors_json` karşılığı:
        # süpürme `tags_json`'ı ezdiğinde etiketler buradan yeniden türetiliyor.
        self._llm_descriptors: dict[str, dict] = {}

    async def known_provider_ids(self, provider: str, provider_artist_ids: list[str]) -> set[str]:
        return {i for i in provider_artist_ids if (provider, i) in self._identities}

    async def save_identity(self, ref: ArtistRef, resolved: ResolvedArtist) -> None:
        self._identities[(ref.provider, ref.provider_artist_id)] = resolved

    async def save_metadata(self, metadata: ArtistMetadata) -> None:
        self._metadata[metadata.mbid] = replace(
            metadata,
            tags=merge_stored_llm_tags(
                list(metadata.tags),
                mbid=metadata.mbid,
                name=metadata.name,
                descriptors=self._llm_descriptors.get(metadata.mbid),
            ),
        )

    async def save_identities(self, resolutions: list[tuple[ArtistRef, ResolvedArtist]]) -> None:
        for ref, resolved in resolutions:
            await self.save_identity(ref, resolved)

    async def save_metadata_bulk(self, items: list[ArtistMetadata]) -> None:
        for metadata in items:
            await self.save_metadata(metadata)

    async def get_metadata(self, mbid: str) -> ArtistMetadata | None:
        return self._metadata.get(mbid)

    async def tags_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[Tag]]:
        result: dict[str, list[Tag]] = {}
        for provider_artist_id in provider_artist_ids:
            resolved = self._identities.get((provider, provider_artist_id))
            if resolved is None or resolved.mbid is None:
                continue
            metadata = self._metadata.get(resolved.mbid)
            if metadata is None:
                continue
            result[provider_artist_id] = list(metadata.tags)
        return result

    async def artists_matching_tags(
        self, provider: str, tags: list[str], *, limit: int
    ) -> list[CachedArtist]:
        wanted = set(tags)
        rows: list[CachedArtist] = []
        for (row_provider, provider_artist_id), resolved in sorted(self._identities.items()):
            if row_provider != provider or resolved.mbid is None:
                continue
            metadata = self._metadata.get(resolved.mbid)
            if metadata is None or not metadata.tags:
                continue
            if not wanted & {t.value for t in metadata.tags}:
                continue
            rows.append(
                CachedArtist(
                    provider_artist_id=provider_artist_id,
                    name=resolved.name,
                    tags={t.value: t.weight for t in metadata.tags},
                )
            )
            if len(rows) >= limit:
                break
        return rows

    async def cached_artists_by_name(
        self, provider: str, names: list[str]
    ) -> dict[str, CachedArtist]:
        by_lower: dict[str, CachedArtist] = {}
        for (row_provider, provider_artist_id), resolved in sorted(self._identities.items()):
            if row_provider != provider or resolved.mbid is None:
                continue
            metadata = self._metadata.get(resolved.mbid)
            if metadata is None or not metadata.tags:
                continue
            by_lower.setdefault(
                resolved.name.lower(),
                CachedArtist(
                    provider_artist_id=provider_artist_id,
                    name=resolved.name,
                    tags={t.value: t.weight for t in metadata.tags},
                ),
            )
        return {name: by_lower[name.lower()] for name in names if name.lower() in by_lower}

    async def confidence_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, float]:
        # `tags_by_provider_id` ile birebir aynı arama yolu, yalnızca confidence döner.
        result: dict[str, float] = {}
        for provider_artist_id in provider_artist_ids:
            resolved = self._identities.get((provider, provider_artist_id))
            if resolved is None or resolved.mbid is None:
                continue
            metadata = self._metadata.get(resolved.mbid)
            if metadata is None:
                continue
            result[provider_artist_id] = metadata.confidence
        return result

    async def low_resolution_artists(
        self, *, limit: int, min_distinct: int
    ) -> list[DescribeTarget]:
        targets: list[DescribeTarget] = []
        for mbid, metadata in sorted(self._metadata.items()):
            if mbid in self._llm_attempted:
                continue
            distinct = sum(1 for t in metadata.tags if t.source is not TagSource.derived)
            if distinct < min_distinct:
                targets.append(
                    DescribeTarget(mbid=mbid, name=metadata.name, tags=list(metadata.tags))
                )
            if len(targets) >= limit:
                break
        return targets

    async def save_llm_description(
        self, mbid: str, *, tags: list[Tag], descriptors: dict, familiarity: str
    ) -> None:
        self._llm_attempted[mbid] = datetime.now(UTC)
        if descriptors:
            self._llm_descriptors[mbid] = descriptors
        existing = self._metadata.get(mbid)
        if existing is None or not tags:
            return
        self._metadata[mbid] = replace(existing, tags=list(tags))

    async def llm_attempts_since(self, moment: datetime) -> int:
        return sum(1 for stamp in self._llm_attempted.values() if stamp >= moment)


class InMemoryEnrichmentJobRepository:
    """Zenginleştirme kuyruğunun bellek içi karşılığı.

    Kısmi UNIQUE index'in davranışı elle taklit ediliyor: aynı sanatçı için yalnızca bir
    `pending`/`running` iş olabilir, ama `done`/`failed` satırlar geçmiş olarak kalır.
    """

    def __init__(self) -> None:
        self._jobs: dict[str, _MemoryJob] = {}

    def _active(self, provider: str, provider_entity_id: str) -> bool:
        return any(
            j.provider == provider
            and j.provider_entity_id == provider_entity_id
            and j.status in ("pending", "running")
            for j in self._jobs.values()
        )

    async def enqueue(self, refs: list[ArtistRef]) -> int:
        written = 0
        for ref in refs:
            if self._active(ref.provider, ref.provider_artist_id):
                continue
            job_id = str(uuid.uuid4())
            self._jobs[job_id] = _MemoryJob(
                id=job_id,
                provider=ref.provider,
                provider_entity_id=ref.provider_artist_id,
                name_hint=ref.name,
                genres_hint=list(ref.provider_genres),
                scheduled_at=datetime.now(UTC),
            )
            written += 1
        return written

    async def claim(self, limit: int, *, now: datetime | None = None) -> list[EnrichmentJobRecord]:
        moment = now or datetime.now(UTC)
        claimable = sorted(
            (
                j
                for j in self._jobs.values()
                if j.status == "pending" and j.scheduled_at <= moment
            ),
            key=lambda j: j.scheduled_at,
        )
        claimed: list[EnrichmentJobRecord] = []
        for job in claimable[:limit]:
            job.status = "running"
            job.claimed_at = moment
            claimed.append(
                EnrichmentJobRecord(
                    id=job.id,
                    provider=job.provider,
                    provider_entity_id=job.provider_entity_id,
                    name_hint=job.name_hint,
                    attempts=job.attempts,
                    provider_genres=list(job.genres_hint),
                )
            )
        return claimed

    async def complete(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        job.status = "done"
        job.completed_at = datetime.now(UTC)

    async def reschedule(self, job_id: str, *, delay_seconds: float, error: str) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        job.status = "pending"
        job.attempts += 1
        job.last_error = error
        job.claimed_at = None
        job.scheduled_at = datetime.now(UTC) + timedelta(seconds=delay_seconds)

    async def fail(self, job_id: str, error: str) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        job.status = "failed"
        job.attempts += 1
        job.last_error = error
        job.completed_at = datetime.now(UTC)

    async def recover_stale(
        self, *, older_than_seconds: float, now: datetime | None = None
    ) -> int:
        moment = now or datetime.now(UTC)
        cutoff = moment - timedelta(seconds=older_than_seconds)
        recovered = 0
        for job in self._jobs.values():
            if job.status != "running" or job.claimed_at is None or job.claimed_at > cutoff:
                continue
            job.status = "pending"
            job.claimed_at = None
            # `scheduled_at`'e dokunulmuyor: iş zaten vadesi gelmişti, geri koymak onu
            # yeniden ertelemek olurdu.
            recovered += 1
        return recovered

    async def status_counts(
        self, provider: str, provider_entity_ids: list[str]
    ) -> dict[str, int]:
        wanted = set(provider_entity_ids)
        counts: dict[str, int] = {}
        for job in self._jobs.values():
            if job.provider != provider or job.provider_entity_id not in wanted:
                continue
            counts[job.status] = counts.get(job.status, 0) + 1
        return counts


class InMemoryPlaylistRepository:
    """Playlist erişimi; üretim deposunun üzerinde duruyor.

    Ayrı bir depo tutmuyor: playlist üretimin parçası ve iki kopya ayrışırdı. Pydantic
    modelleri değiştirilebilir olduğu için alan ataması doğrudan yazıyor.
    """

    def __init__(self, generations: InMemoryGenerationRepository) -> None:
        self._generations = generations

    async def get(self, user_id: str, playlist_id: str) -> Playlist | None:
        for owner_id, generation in self._generations.iter_all():
            playlist = generation.playlist
            if playlist is not None and playlist.id == playlist_id and owner_id == user_id:
                return playlist
        return None

    def _find(self, playlist_id: str) -> Playlist | None:
        """Kullanıcı filtrelemiyor: sahiplik zaten `get` ile doğrulanmış oluyor
        (endpoint önce okuyor) ve playlist kimliği tahmin edilemez bir UUID."""
        for _, generation in self._generations.iter_all():
            playlist = generation.playlist
            if playlist is not None and playlist.id == playlist_id:
                return playlist
        return None

    async def save_resolutions(self, playlist_id: str, resolutions: dict[int, str]) -> None:
        playlist = self._find(playlist_id)
        if playlist is None:
            return
        for item in playlist.items:
            provider_track_id = resolutions.get(item.position)
            if provider_track_id is not None:
                item.provider_track_id = provider_track_id

    async def set_provider_playlist_id(
        self, playlist_id: str, provider_playlist_id: str
    ) -> None:
        playlist = self._find(playlist_id)
        if playlist is not None:
            playlist.provider_playlist_id = provider_playlist_id


class InMemoryCatalogMatchRepository:
    """Katalog çözümleme cache'i.

    `InMemoryUserRepository`'ye **bağlanmıyor**: bu depo kullanıcı kapsamlı değil ve
    kullanıcı silinince temizlenmemesi gerekiyor. `InMemoryArtistMetadataRepository`
    ile aynı gerekçe — diğer depoların `bind_*`/`drop_user` deseninin burada karşılığı
    yok.
    """

    def __init__(self) -> None:
        # (provider, lookup_key) → CatalogMatch
        self._store: dict[tuple[str, str], CatalogMatch] = {}

    async def get_many(self, provider: str, lookup_keys: list[str]) -> dict[str, CatalogMatch]:
        found: dict[str, CatalogMatch] = {}
        for key in lookup_keys:
            match = self._store.get((provider, key))
            if match is not None:
                found[key] = match
        return found

    async def save(self, provider: str, matches: list[CatalogMatch]) -> None:
        for match in matches:
            self._store[(provider, match.lookup_key)] = match


class InMemorySweepStateRepository:
    """Wikidata süpürmesinin tek satırlık ilerleme durumu; bellek içi karşılık."""

    def __init__(self) -> None:
        self._state = SweepState(last_completed_at=None, current_slice=None, rows_upserted=0)

    async def get(self) -> SweepState:
        return self._state

    async def save(self, state: SweepState) -> None:
        self._state = state
