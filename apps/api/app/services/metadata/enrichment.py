"""Zenginleştirme orkestrasyonu.

Bir sanatçı kümesini uçtan uca zenginleştirir: kimlik çözümü (MusicBrainz, sıralı ve
rate-limit'li) → genre çekimi (Wikidata, tek batch) → ontology eşlemesi (yerel) →
confidence hesabı → cache'e yazım.

Bu modül HTTP bilmez, kuyruk yönetmez; sağlayıcı Protocol'lerini ve depoyu görür.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from app.repositories.protocols import ArtistMetadataRepository, EnrichmentJobRepository
from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.models import (
    ArtistMetadata,
    ArtistRef,
    MatchMethod,
    ResolvedArtist,
)
from app.services.metadata.ontology import MAPPING_VERSION, map_genres
from app.services.metadata.protocols import GenreProvider, IdentityProvider, SpotifyLookupProvider

logger = logging.getLogger(__name__)

# Spotify ve Wikidata aynı türü söylüyorsa doğru sanatçıyı bulduğumuza dair bağımsız
# kanıt; söylemiyorsa aynı adlı yanlış sanatçı olabilir. Ek ağ çağrısı gerektirmiyor
# çünkü Spotify'ın genre'ları 2B'de snapshot metadata'sına yazılmış durumda.
CROSS_CHECK_BONUS = 0.05
CROSS_CHECK_PENALTY = 0.15

# Doğrudan ID eşleşmesi ad eşleşmesinden güçlü kanıt: EXACT_CONFIDENCE'ın (0.95) üstünde.
SPOTIFY_ID_CONFIDENCE = 0.98

# Üç deneme sonrası iş bırakılır. Gecikmeler: 1 dk, 5 dk, 25 dk.
MAX_ATTEMPTS = 3
_BASE_BACKOFF_SECONDS = 60
_BACKOFF_MULTIPLIER = 5


def backoff_seconds(attempts: int) -> int:
    """Kaçıncı denemeden sonra ne kadar bekleneceği."""
    return _BASE_BACKOFF_SECONDS * (_BACKOFF_MULTIPLIER**attempts)


@dataclass(frozen=True)
class EnrichmentResult:
    enriched: int = 0
    unresolved: int = 0


# Task 4'te worker tarafından enjekte edilecek: bir grup ArtistRef alır, çözülen
# provider_artist_id'lerin kümesini döner (enrich_via_spotify semantiği).
FastPath = Callable[[list[ArtistRef]], Awaitable[set[str]]]


@dataclass(frozen=True)
class RoundResult:
    claimed: int = 0
    completed: int = 0
    rescheduled: int = 0
    failed: int = 0


def _observed_genre_tags(raw_genres: list[str]) -> set[str]:
    """Ham etiketleri canonical genre kümesine indirir.

    Çapraz kontrol ham string karşılaştırmasıyla yapılmıyor: Spotify "oxford indie",
    Wikidata "art rock" diyor ve ikisi de `alternative`/`art_rock`'a düşebiliyor.
    Kanonikleştirdikten sonra karşılaştırmak çok daha az yanlış negatif üretir.
    """
    return {t.value for t in map_genres(raw_genres).tags if t.source.value == "wikidata"}


def cross_checked_confidence(
    identity_confidence: float,
    provider_genres: list[str],
    wikidata_genres: list[str],
) -> float:
    """Sağlayıcı ve Wikidata genre'larının örtüşmesine göre kimlik güvenini düzeltir.

    **Yalnızca iki taraf da doluysa uygulanır.** Wikidata'nın verisi yoksa bu kimliğin
    yanlış olduğunun kanıtı değildir, yalnızca veri yokluğudur (spec §6).
    """
    if not provider_genres or not wikidata_genres:
        return identity_confidence
    provider_tags = _observed_genre_tags(provider_genres)
    wikidata_tags = _observed_genre_tags(wikidata_genres)
    if not provider_tags or not wikidata_tags:
        # İki taraftan biri ontology'ye hiç eşlenmediyse karşılaştıracak şey yok.
        return identity_confidence
    if provider_tags & wikidata_tags:
        return min(1.0, identity_confidence + CROSS_CHECK_BONUS)
    return max(0.0, identity_confidence - CROSS_CHECK_PENALTY)


class ArtistEnricher:
    def __init__(
        self,
        identity: IdentityProvider,
        genres: GenreProvider,
        artists: ArtistMetadataRepository,
    ) -> None:
        self._identity = identity
        self._genres = genres
        self._artists = artists

    async def enrich(self, refs: list[ArtistRef]) -> EnrichmentResult:
        """Verilen sanatçıları zenginleştirir.

        Sağlayıcı hatası yukarı taşınır: kuyruk turu işi yeniden zamanlayabilsin.
        """
        resolved: dict[str, tuple[ArtistRef, ResolvedArtist]] = {}
        unresolved = 0

        for ref in refs:
            outcome = await self._identity.resolve_artist(ref.name)
            # Kimlik hemen yazılıyor: Wikidata sonradan patlarsa MusicBrainz işi boşa
            # gitmesin ve yeniden denemede aynı sanatçı tekrar aranmasın (spec §10).
            await self._artists.save_identity(ref, outcome)
            if outcome.mbid is None or outcome.match_method is MatchMethod.none:
                unresolved += 1
                continue
            resolved[outcome.mbid] = (ref, outcome)

        if not resolved:
            return EnrichmentResult(enriched=0, unresolved=unresolved)

        genres_by_mbid = await self._genres.get_genres(list(resolved))

        enriched = 0
        for mbid, (ref, outcome) in resolved.items():
            raw_genres = genres_by_mbid.get(mbid, [])
            mapped = map_genres(raw_genres)
            identity_confidence = cross_checked_confidence(
                outcome.confidence, ref.provider_genres, raw_genres
            )
            sources = ["musicbrainz"]
            if raw_genres:
                sources.append("wikidata")

            # Çapraz kontrol kimlik güvenini değiştirdiyse kimlik satırı da güncellenir.
            if identity_confidence != outcome.confidence:
                await self._artists.save_identity(
                    ref,
                    ResolvedArtist(
                        mbid=mbid,
                        name=outcome.name,
                        match_method=outcome.match_method,
                        confidence=identity_confidence,
                    ),
                )

            await self._artists.save_metadata(
                ArtistMetadata(
                    mbid=mbid,
                    name=outcome.name,
                    tags=mapped.tags,
                    raw_genres=raw_genres,
                    # Eşlenemeyen genre oranı doğrudan güveni düşürüyor: etiketlerin
                    # yarısı anlaşılmadıysa vektör de yarım.
                    confidence=mapped.mapped_ratio * identity_confidence,
                    sources=sources,
                    mapping_version=MAPPING_VERSION,
                )
            )
            enriched += 1

        return EnrichmentResult(enriched=enriched, unresolved=unresolved)


async def run_round(
    jobs: EnrichmentJobRepository,
    enricher: ArtistEnricher,
    *,
    batch_size: int,
    now: datetime | None = None,
    fast_path: FastPath | None = None,
) -> RoundResult:
    """Kuyruktan bir tur iş alır ve işler.

    İşler **tek tek** zenginleştiriliyor, toplu değil: bir sanatçının sağlayıcı hatası
    turdaki diğerlerini düşürmemeli (`MVP §8.10`). Wikidata batch'inin kazancı böylece
    tur başına değil iş başına kalıyor — kimlik çağrıları zaten 1 istek/sn ile sıralı
    olduğu için baskın maliyet orada.

    `fast_path` verilmişse turun tamamı önce tek batch olarak ona sunulur; çözülenler
    MB döngüsüne hiç girmeden tamamlanır, kaçaklar (miss) eskisi gibi MB'ye düşer.
    """
    claimed = await jobs.claim(batch_size, now=now)
    if not claimed:
        return RoundResult()

    refs_by_job = {
        job.id: ArtistRef(
            provider=job.provider,
            provider_artist_id=job.provider_entity_id,
            name=job.name_hint,
            # İşle birlikte taşınıyor; parçalardan keşfedilen sanatçılarda boş kalır ve
            # çapraz kontrol o sanatçılarda kendiliğinden devre dışı olur.
            provider_genres=job.provider_genres,
        )
        for job in claimed
    }

    # Hızlı yol turun tamamına tek batch: çözülenler MB döngüsüne hiç girmez.
    # Hata durumunda enrich_via_spotify zaten boş küme döndürüyor; buradaki koruma
    # enjekte edilen başka bir fast_path için (MVP §8.10).
    fast_resolved: set[str] = set()
    if fast_path is not None:
        try:
            fast_resolved = await fast_path(list(refs_by_job.values()))
        except MetadataUnavailable as exc:
            logger.info("Hızlı yol turda kullanılamadı, MB yoluna düşülüyor: %s", exc)
            fast_resolved = set()

    completed = rescheduled = failed = 0
    for job in claimed:
        ref = refs_by_job[job.id]
        if ref.provider_artist_id in fast_resolved:
            await jobs.complete(job.id)
            completed += 1
            continue
        try:
            await enricher.enrich([ref])
        except MetadataUnavailable as exc:
            if job.attempts + 1 >= MAX_ATTEMPTS:
                logger.warning(
                    "Zenginleştirme bırakıldı: entity=%s attempts=%s",
                    job.provider_entity_id,
                    job.attempts + 1,
                )
                await jobs.fail(job.id, str(exc))
                failed += 1
            else:
                await jobs.reschedule(
                    job.id, delay_seconds=backoff_seconds(job.attempts), error=str(exc)
                )
                rescheduled += 1
            continue
        await jobs.complete(job.id)
        completed += 1

    if fast_resolved:
        logger.info("Hızlı yol çözdü: %s/%s", len(fast_resolved), len(claimed))

    return RoundResult(
        claimed=len(claimed),
        completed=completed,
        rescheduled=rescheduled,
        failed=failed,
    )


async def enrich_via_spotify(
    lookup: SpotifyLookupProvider,
    artists: ArtistMetadataRepository,
    refs: list[ArtistRef],
) -> set[str]:
    """P1902 hızlı yolu: çözülen provider_artist_id kümesini döndürür.

    Batch başarısızlığı İSTİSNA DEĞİL boş küme: kaçaklar MB yoluna düşecek
    (MVP §8.10 — kaynak hatası üretimi düşürmez). Confidence çapraz kontrolü
    uygulanmıyor: ID eşleşmesi adın aksine belirsizlik taşımıyor.
    """
    if not refs:
        return set()
    try:
        results = await lookup.lookup([r.provider_artist_id for r in refs])
    except MetadataUnavailable as exc:
        logger.info("Wikidata hızlı yolu kullanılamadı: %s", exc)
        return set()

    # Yazımlar TOPLU: satır başına commit, JIT'in zaman bütçesini yazımda tüketiyor
    # ve zaman aşımı iptali yarım yazım bırakıyordu (canlı ölçüm 2026-08-15).
    identities: list[tuple[ArtistRef, ResolvedArtist]] = []
    metadata_items: list[ArtistMetadata] = []
    resolved: set[str] = set()
    for ref in refs:
        hit = results.get(ref.provider_artist_id)
        if hit is None or hit.mbid is None:
            # Öğe yok ya da MusicBrainz bağı yok (~%3): MB ad-arama fallback'ine kalır.
            continue
        identities.append(
            (
                ref,
                ResolvedArtist(
                    mbid=hit.mbid,
                    name=ref.name,
                    match_method=MatchMethod.spotify_id,
                    confidence=SPOTIFY_ID_CONFIDENCE,
                ),
            )
        )
        mapped = map_genres(hit.genres)
        metadata_items.append(
            ArtistMetadata(
                mbid=hit.mbid,
                name=ref.name,
                tags=mapped.tags,
                raw_genres=hit.genres,
                confidence=mapped.mapped_ratio * SPOTIFY_ID_CONFIDENCE,
                sources=["wikidata"],
                mapping_version=MAPPING_VERSION,
            )
        )
        resolved.add(ref.provider_artist_id)

    await artists.save_identities(identities)
    await artists.save_metadata_bulk(metadata_items)
    return resolved
