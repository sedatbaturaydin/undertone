"""Bellek içi repository implementasyonu.

`DATABASE_URL` ayarlı olmadığında devreye girer; böylece hiçbir dış servis anahtarı
olmadan `pnpm api:dev` çalışmaya devam eder (app/core/config.py'ın felsefesi). Endpoint
testleri de bunu kullanır, o yüzden testlerin veritabanına ihtiyacı olmaz.

Süreç ömrüyle sınırlıdır: yeniden başlatmada veri kaybolur.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from app.repositories.protocols import AccountRow, LedgerEntry, StoredReport
from app.schemas.credits import Bucket, LedgerKind
from app.schemas.feedback import (
    FeedbackValue,
    ItemDownReason,
    PlaylistDownReason,
    PlaylistFeedback,
    PlaylistVerdict,
)
from app.schemas.generation import Generation, Playlist
from app.schemas.integration import ProviderConnection
from app.schemas.listening import Snapshot, SnapshotType
from app.schemas.report import ListeningReport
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
        # (user_id, generation_id) -> hattın teşhis sözlüğü. `Generation`
        # şemasında yok çünkü o şema API yanıtı (protokol notu).
        self._metadata: dict[tuple[str, str], dict[str, object]] = {}

    async def create(
        self,
        user_id: str,
        generation: Generation,
        metadata: dict[str, object] | None = None,
    ) -> Generation:
        self._store.setdefault(user_id, {})[generation.id] = generation
        # Teşhis sözlüğü burada da tutuluyor: tek tüketicisi SQL'e karşı koşan
        # bir script olsa da, iki deponun ŞEKLİ aynı kalmalı — bellek içi depo
        # sessizce bilgi düşürürse davranış eşitliği testi bir şey kanıtlamaz.
        if metadata is not None:
            self._metadata[(user_id, generation.id)] = dict(metadata)
        return generation

    async def get(self, user_id: str, generation_id: str) -> Generation | None:
        return self._store.get(user_id, {}).get(generation_id)

    async def list_for_user(self, user_id: str) -> list[Generation]:
        items = self._store.get(user_id, {}).values()
        return sorted(items, key=lambda g: g.created_at, reverse=True)

    async def delete(self, user_id: str, generation_id: str) -> bool:
        removed = self._store.get(user_id, {}).pop(generation_id, None)
        if removed is None:
            return False
        # SQL tarafında bunu FK yapıyor (`retry_of_id ... ON DELETE SET NULL`,
        # migration 0013). Elle taklit edilmezse iki depo AYRIŞIR: bellek içi
        # depo silinmiş bir üretime işaret eden `retry_of` döndürürdü. Geri
        # bildirim turunda tam bu tür bir ayrışmayı SQL testi yakalamıştı.
        for key, generation in self._store.get(user_id, {}).items():
            if generation.retry_of == generation_id:
                self._store[user_id][key] = generation.model_copy(update={"retry_of": None})
        return True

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

    async def raw_genres_by_provider_id(
        self, provider: str, provider_artist_ids: list[str]
    ) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        for provider_artist_id in provider_artist_ids:
            resolved = self._identities.get((provider, provider_artist_id))
            if resolved is None or resolved.mbid is None:
                continue
            metadata = self._metadata.get(resolved.mbid)
            if metadata is None:
                continue
            result[provider_artist_id] = list(metadata.raw_genres)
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
            (j for j in self._jobs.values() if j.status == "pending" and j.scheduled_at <= moment),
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

    async def recover_stale(self, *, older_than_seconds: float, now: datetime | None = None) -> int:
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

    async def status_counts(self, provider: str, provider_entity_ids: list[str]) -> dict[str, int]:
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

    async def set_provider_playlist_id(self, playlist_id: str, provider_playlist_id: str) -> None:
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


@dataclass
class _CreditJournal:
    """Bir task'ın sürmekte olan transaction'ında değiştirdiklerinin kaydı.

    `rollback()`'un tam olarak NEYİ geri alacağını bilmesi için gerekli: `_entries`
    ve `_accounts` süreç genelinde PAYLAŞILAN durum, farklı kullanıcılar üzerinde
    çalışan task'lar gerçekten eşzamanlı ilerleyebiliyor. Pozisyona/anlık görüntüye
    dayalı bir geri alma (uzunluğa kırpma, tüm dict'i değiştirme) başka bir task'ın
    bu sırada COMMIT ETTİĞİ değişikliği de silerdi — bu yüzden defter, SADECE bu
    task'ın dokunduğu satır/hesapları kimlikle (identity) tutuyor.
    """

    # Bu task'ın `insert_entry` ile eklediği (entry, created_at) tuple'ları --
    # AYNI nesneler, `_entries`'e eklenenlerle. rollback bunları kimlikle siler.
    entries: list[tuple[LedgerEntry, datetime]] = field(default_factory=list)
    # user_id -> bu task o kullanıcıya dokunmadan ÖNCEKİ değer (hesap yoksa None).
    accounts: dict[str, AccountRow | None] = field(default_factory=dict)


class InMemoryCreditRepository:
    """Veritabanısız kurulum için kredi deposu.

    `asyncio.Lock` gerçek `SELECT ... FOR UPDATE`'in yerine geçmiyor — yalnızca
    aynı süreçteki eşzamanlılığı serileştiriyor. `FOR UPDATE`'in gerçekten
    yazıldığını SQL entegrasyon testi kanıtlıyor (tests/sql/test_credits_concurrency.py).
    """

    def __init__(self) -> None:
        self._accounts: dict[str, AccountRow] = {}
        self._entries: list[tuple[LedgerEntry, datetime]] = []
        self._locks: dict[str, asyncio.Lock] = {}
        # user_id -> kilidi tutan task. Bu repository süreç genelinde tek bir örnek
        # olarak yaşıyor (bkz. app/api/dependencies.py), yani `self` isteklerin
        # ortak durumu — sahiplik burada tutulmazsa bir isteğin `commit()`'i
        # başka bir isteğin kilidini serbest bırakır.
        self._held: dict[str, asyncio.Task[object]] = {}
        # task -> bu task'ın transaction'ında değiştirdiklerinin kimlik bazlı kaydı.
        # `commit()`/`rollback()` temizler ki aynı task'ta sonraki transaction
        # taze bir defterle başlasın.
        self._journal: dict[asyncio.Task[object], _CreditJournal] = {}

    def _lock_for(self, user_id: str) -> asyncio.Lock:
        return self._locks.setdefault(user_id, asyncio.Lock())

    def _require_task(self) -> asyncio.Task[object]:
        # Sahiplik anahtarı task olduğundan bir task içinde çağrılması gerekiyor
        # -- yoksa hangi "çağıranın" kilidi/defteri tuttuğu tanımsız kalır.
        current = asyncio.current_task()
        if current is None:
            raise RuntimeError("InMemoryCreditRepository bir asyncio task'i içinden çağrılmalı")
        return current

    def _journal_for(self, task: asyncio.Task[object]) -> _CreditJournal:
        return self._journal.setdefault(task, _CreditJournal())

    def _record_previous(self, journal: _CreditJournal, user_id: str) -> None:
        # Bu task'ın bu kullanıcıya İLK dokunuşu -- sonraki dokunuşlar (aynı
        # transaction içinde ikinci bir update_balances gibi) orijinal
        # transaction-öncesi değeri EZMEMELİ, yoksa rollback yalnızca son adımı
        # geri alırdı.
        if user_id not in journal.accounts:
            journal.accounts[user_id] = self._accounts.get(user_id)

    async def _acquire(self, user_id: str) -> None:
        # `SELECT ... FOR UPDATE` aynı transaction (=aynı task) içinde tekrar
        # çalıştırılırsa no-op'tur; `asyncio.Lock` reentrant DEĞİL, aynı task
        # ikinci kez acquire ederse kendi kendisiyle kilitlenir (Task 5'in servis
        # katmanı hesap-açma yardımcısına birden çok giriş noktasından ulaşıyor).
        # Bu yüzden kilidi task bazında sahiplendiriyoruz: aynı task zaten
        # tutuyorsa yeniden acquire etmiyoruz.
        current = self._require_task()
        if self._held.get(user_id) is current:
            return
        lock = self._lock_for(user_id)
        await lock.acquire()
        self._held[user_id] = current

    async def lock_account(self, user_id: str) -> AccountRow | None:
        await self._acquire(user_id)
        return self._accounts.get(user_id)

    async def create_account(self, user_id: str, period_key: str) -> AccountRow:
        # Protokol "kilitli döner" diyor -- SQL tarafı `lock_account`'ı kendi içinde
        # çağırıyor, burası da aynısını yapmalı ki iki implementasyon aynı
        # garantiyi versin.
        await self._acquire(user_id)
        journal = self._journal_for(self._require_task())
        self._record_previous(journal, user_id)
        existing = self._accounts.get(user_id)
        if existing is not None:
            return existing
        row = AccountRow(user_id=user_id, free_balance=0, paid_balance=0, period_key=period_key)
        self._accounts[user_id] = row
        return row

    async def insert_entry(self, entry: LedgerEntry) -> bool:
        if self._conflicts(entry):
            return False
        record = (entry, datetime.now(UTC))
        self._entries.append(record)
        # AYNI tuple nesnesi deftere de ekleniyor: rollback bunu pozisyonla değil
        # kimlikle (`id()`) bulup silecek.
        self._journal_for(self._require_task()).entries.append(record)
        return True

    def _conflicts(self, entry: LedgerEntry) -> bool:
        """`app/models/credits.py`'deki dört kısmi UNIQUE index'in bire bir karşılığı.

        Kasıtlı olarak tek bir kontrol yerine dört ayrı, adı index'e karşılık gelen
        kontrol var: bellek ve SQL yolu birbirinden sapmazsa, bunun tek garantisi bu
        listenin şemadaki dört index'le satır satır karşılaştırılabilir olması. Sıra
        da modeldeki `__table_args__` sırasıyla aynı.
        """
        for existing, _ in self._entries:
            # uq_credit_ledger_welcome: (user_id) UNIQUE WHERE kind = 'welcome'
            if (
                entry.kind is LedgerKind.welcome
                and existing.kind is LedgerKind.welcome
                and existing.user_id == entry.user_id
            ):
                return True
            # uq_credit_ledger_period: (user_id, kind, period_key) UNIQUE
            # WHERE kind IN ('monthly', 'expire')
            if (
                entry.kind in (LedgerKind.monthly, LedgerKind.expire)
                and existing.kind == entry.kind
                and existing.user_id == entry.user_id
                and existing.period_key == entry.period_key
            ):
                return True
            # uq_credit_ledger_generation: (generation_id, kind) UNIQUE
            # WHERE generation_id IS NOT NULL
            # Not: user_id'ye bakmaz -- aynı generation_id için `spend` ve `settle`
            # farklı `kind` olduğundan burada çakışmaz, ikisi de yazılabilmeli.
            if (
                entry.generation_id is not None
                and existing.generation_id == entry.generation_id
                and existing.kind == entry.kind
            ):
                return True
            # uq_credit_ledger_idempotency: (user_id, idempotency_key) UNIQUE
            # WHERE idempotency_key IS NOT NULL
            if (
                entry.idempotency_key is not None
                and existing.idempotency_key == entry.idempotency_key
                and existing.user_id == entry.user_id
            ):
                return True
        return False

    async def update_balances(self, user_id: str, *, free: int, paid: int) -> None:
        if free < 0 or paid < 0:
            raise ValueError("negatif bakiye")
        current = self._accounts[user_id]  # yoksa KeyError (bir LookupError)
        journal = self._journal_for(self._require_task())
        self._record_previous(journal, user_id)
        self._accounts[user_id] = AccountRow(
            user_id=user_id, free_balance=free, paid_balance=paid, period_key=current.period_key
        )

    async def set_period(self, user_id: str, period_key: str) -> None:
        current = self._accounts[user_id]
        journal = self._journal_for(self._require_task())
        self._record_previous(journal, user_id)
        self._accounts[user_id] = AccountRow(
            user_id=user_id,
            free_balance=current.free_balance,
            paid_balance=current.paid_balance,
            period_key=period_key,
        )

    async def stale_spends(self, user_id: str, *, older_than: datetime) -> list[tuple[str, Bucket]]:
        # `e.user_id == user_id` SQL tarafındaki `closed` alt sorgusunun aynısı
        # (bkz. `sql.py`): kapanış satırları yalnızca BU kullanıcının satırlarından
        # toplanıyor. İki implementasyonun ayrışmaması bu dalda tekrar tekrar
        # maliyet çıkardı; birinde filtre varken diğerinde olmaması, testleri geçen
        # ama canlıda başka davranan bir çift üretirdi.
        settled = {
            e.generation_id
            for e, _ in self._entries
            if e.user_id == user_id and e.kind in (LedgerKind.settle, LedgerKind.refund)
        }
        return [
            (e.generation_id, e.bucket)
            for e, at in self._entries
            if e.kind is LedgerKind.spend
            and e.user_id == user_id
            and e.generation_id is not None
            and e.generation_id not in settled
            and at < older_than
        ]

    async def spend_bucket(self, user_id: str, generation_id: str) -> Bucket | None:
        for entry, _ in self._entries:
            if (
                entry.kind is LedgerKind.spend
                and entry.user_id == user_id
                and entry.generation_id == generation_id
            ):
                return entry.bucket
        return None

    async def generation_id_for_idempotency_key(
        self, user_id: str, idempotency_key: str
    ) -> str | None:
        for entry, _ in self._entries:
            if (
                entry.kind is LedgerKind.spend
                and entry.user_id == user_id
                and entry.idempotency_key == idempotency_key
            ):
                return entry.generation_id
        return None

    async def spend_was_refunded(self, user_id: str, generation_id: str) -> bool:
        return any(
            entry.kind is LedgerKind.refund
            and entry.user_id == user_id
            and entry.generation_id == generation_id
            for entry, _ in self._entries
        )

    async def ledger_totals(self, user_id: str) -> tuple[int, int]:
        free = sum(
            e.delta for e, _ in self._entries if e.user_id == user_id and e.bucket is Bucket.free
        )
        paid = sum(
            e.delta for e, _ in self._entries if e.user_id == user_id and e.bucket is Bucket.paid
        )
        return free, paid

    async def commit(self) -> None:
        # Defteri at: bu transaction başarıyla bitti, aynı task'ta bir sonraki
        # transaction kendi taze defteriyle başlayacak.
        current = asyncio.current_task()
        if current is not None:
            self._journal.pop(current, None)
        self._release_own_locks()

    async def rollback(self) -> None:
        # SQL tarafı `session.rollback()` ile ledger INSERT'lerini ve bakiye
        # UPDATE'lerini gerçekten geri alıyor; burası da aynısını yapmalı --
        # yoksa yarım uygulanmış bir `spend` (ledger satırı yazılmış, bakiye
        # düşülmüş ama commit edilmemiş) kalıcı olur ve `free_balance ==
        # SUM(delta)` değişmezini bozar.
        #
        # Geri alma KİMLİKLE yapılıyor, pozisyonla/anlık-görüntüyle DEĞİL: `_entries`
        # ve `_accounts` süreç genelinde paylaşılan durum ve farklı kullanıcılar
        # üzerinde çalışan başka task'lar bu sırada gerçekten eşzamanlı commit
        # edebiliyor. Uzunluğa kırpmak ya da tüm dict'i değiştirmek, aradan geçen
        # sürede başka bir task'ın COMMIT ETTİĞİ satırı/bakiyeyi de silerdi --
        # tam olarak "bir task'ın commit'i başka task'ın kilidini bırakması"
        # hatasının başka bir kılığı.
        current = asyncio.current_task()
        journal = self._journal.pop(current, None) if current is not None else None
        if journal is not None:
            own_entry_ids = {id(record) for record in journal.entries}
            self._entries = [record for record in self._entries if id(record) not in own_entry_ids]
            for user_id, previous in journal.accounts.items():
                if previous is None:
                    # Bu task tarafından oluşturulmuştu -- geri al, sil.
                    self._accounts.pop(user_id, None)
                else:
                    self._accounts[user_id] = previous
        self._release_own_locks()

    def _release_own_locks(self) -> None:
        # SADECE çağıran task'ın tuttuğu kilitler bırakılır. `self._held` süreç
        # genelinde paylaşılan durum (bkz. __init__); başka bir task'ın kaydını
        # silip kilidini bırakmak, o task'ın hâlâ sürmekte olan transaction'ının
        # karşılıklı dışlamasını (bu sınıfın TEK amacı) geçersiz kılardı.
        current = asyncio.current_task()
        owned = [user_id for user_id, holder in self._held.items() if holder is current]
        for user_id in owned:
            lock = self._locks.get(user_id)
            # Reentrant giriş, alttaki `asyncio.Lock.acquire()`i yalnızca İLK
            # `_acquire` çağrısında çalıştırıyor (bkz. `_acquire`); dolayısıyla task
            # kaydı kaç kez "kilitlendi" görünse de burada tam olarak bir `release()`
            # çağrısı doğru: `COMMIT`in, transaction içinde `FOR UPDATE` kaç kez
            # çalışmış olursa olsun kilidi bir kez ve tamamen bırakması gibi.
            if lock is not None and lock.locked():
                lock.release()
            del self._held[user_id]


class InMemoryFeedbackRepository:
    """Geri bildirim; SQL şemasının kısmi tekil indekslerini sözlükle taklit ediyor.

    İki sözlük: playlist düzeyi `(user_id, playlist_id)`, parça düzeyi
    `(user_id, playlist_id, position)`. SQL tarafı parçayı item UUID'siyle
    tekilleştiriyor; `(playlist_id, position)` çifti o UUID ile birebir eşleşiyor
    (`uq_playlist_position`), yani iki implementasyon aynı davranışı veriyor.
    """

    def __init__(self) -> None:
        self._playlists: dict[tuple[str, str], PlaylistVerdict] = {}
        self._items: dict[tuple[str, str, int], FeedbackValue] = {}
        # Ekleme sırası korunuyor (dict): `avoided_artists` en yeniyi başa alıyor.
        self._artists: dict[tuple[str, str, int], tuple[str, str]] = {}
        # Sebepler AYRI sözlükte, değerin yanına demet olarak değil: SQL tarafı
        # da ayrı kolon ve iki implementasyonun şekli aynı kalmalı.
        self._playlist_reasons: dict[tuple[str, str], PlaylistDownReason] = {}
        self._item_reasons: dict[tuple[str, str, int], ItemDownReason] = {}

    async def get_for_playlist(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        items: dict[int, FeedbackValue] = {
            position: value
            for (owner, pid, position), value in self._items.items()
            if owner == user_id and pid == playlist_id
        }
        item_reasons: dict[int, ItemDownReason] = {
            position: reason
            for (owner, pid, position), reason in self._item_reasons.items()
            if owner == user_id and pid == playlist_id
        }
        return PlaylistFeedback(
            playlist=self._playlists.get((user_id, playlist_id)),
            playlist_reason=self._playlist_reasons.get((user_id, playlist_id)),
            items=items,
            item_reasons=item_reasons,
        )

    async def set_playlist(
        self,
        user_id: str,
        playlist_id: str,
        value: PlaylistVerdict | None,
        reason: PlaylistDownReason | None = None,
    ) -> None:
        key = (user_id, playlist_id)
        # Önce sebebi düş: `down` -> `up` geçişinde bayat sebep kalmasın
        # (SQL'deki `reason_only_for_down` CHECK'inin karşılığı).
        self._playlist_reasons.pop(key, None)
        if value is None:
            self._playlists.pop(key, None)
            return
        self._playlists[key] = value
        if value == "down" and reason is not None:
            self._playlist_reasons[key] = reason

    async def set_item(
        self,
        user_id: str,
        playlist_id: str,
        position: int,
        value: FeedbackValue | None,
        artist: tuple[str, str] | None,
        reason: ItemDownReason | None = None,
    ) -> None:
        key = (user_id, playlist_id, position)
        # Önce sil: hedef başına tek satır (SQL'deki kısmi tekil indeksin karşılığı)
        # ve `less_artist` -> `down` geçişinde sanatçı işareti de düşmeli.
        self._items.pop(key, None)
        self._artists.pop(key, None)
        self._item_reasons.pop(key, None)
        if value is None:
            return
        self._items[key] = value
        if value == "less_artist" and artist is not None:
            self._artists[key] = artist
        if value == "down" and reason is not None:
            self._item_reasons[key] = reason

    async def avoided_artists(self, user_id: str, limit: int = 50) -> list[str]:
        names: dict[str, str] = {}
        for (owner, _, _), (artist_key, display) in reversed(list(self._artists.items())):
            if owner == user_id:
                names.setdefault(artist_key, display)
        return list(names.values())[:limit]


class InMemoryListeningReportRepository:
    """Aylık rapor deposu (spec 2026-08-30 §5). Kullanıcı başına tek satır."""

    def __init__(self) -> None:
        self._rows: dict[str, StoredReport] = {}

    async def get(self, user_id: str) -> StoredReport | None:
        return self._rows.get(user_id)

    async def save(self, user_id: str, fingerprint: str, report: ListeningReport) -> None:
        self._rows[user_id] = StoredReport(fingerprint=fingerprint, report=report)

    def drop_user(self, user_id: str) -> None:
        self._rows.pop(user_id, None)
