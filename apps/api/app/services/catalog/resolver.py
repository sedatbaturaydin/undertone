"""Parça çözümleme merdiveni.

`MVP §8.4`'ün eşleştirme öncelik sırasını uygular. Spotify'ı bilmez: yalnızca
`CatalogProvider`, `CatalogMatchRepository` ve nötr modelleri görür.

Merdivenin amacı çağrı hacmini düşürmek, o yüzden iki optimizasyon zorunlu:
1. Tüm kimlik doğrulamaları **tek** `get_tracks` çağrısında toplanıyor.
2. Cache tüm anahtarlar için **tek** `get_many` çağrısında okunuyor.

Negatif cache adımı durdurmuyor: ISRC'si cache'te "bulunamadı" olan parça yine ad
aramasına düşüyor — canlı ISRC miss'i de öyle davranıyor, ikisinin ayrışması sinsi bir
hata olurdu.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from app.repositories.protocols import CatalogMatchRepository
from app.services.catalog.matching import (
    ACCEPT_THRESHOLD,
    id_key,
    isrc_key,
    name_key,
    score_candidate,
)
from app.services.catalog.models import (
    CatalogMatch,
    CatalogMatchMethod,
    CatalogQuery,
    Resolution,
    TrackRef,
)
from app.services.catalog.protocols import CatalogProvider
from app.services.music.models import ProviderTrack

logger = logging.getLogger(__name__)

# Spotify'ın limiti kayan 30 saniyelik pencere, MusicBrainz'in sert 1 istek/sn'si gibi
# değil; token bucket gerekmiyor, küçük bir eşzamanlı havuz yeterli.
RESOLVE_CONCURRENCY = 5

# Export kullanıcı ekranda beklerken çalışıyor. Süre aşılırsa kalanlar denenmeden
# atlanıyor ve raporlanıyor — asla süresiz bloklanmıyor.
RESOLVE_DEADLINE_SECONDS = 15.0

# Beşten fazla aday puanlamada işe yaramıyor: Spotify alakalıya göre sıralıyor ve
# altıncı sonuç pratikte hep eleniyor.
SEARCH_CANDIDATES = 5


class TrackResolver:
    def __init__(
        self,
        catalog: CatalogProvider,
        matches: CatalogMatchRepository,
        *,
        provider: str = "spotify",
        concurrency: int = RESOLVE_CONCURRENCY,
        deadline_seconds: float = RESOLVE_DEADLINE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._catalog = catalog
        self._matches = matches
        self._provider = provider
        self._semaphore = asyncio.Semaphore(concurrency)
        self._deadline_seconds = deadline_seconds
        self._clock = clock

    async def resolve(self, refs: list[TrackRef]) -> list[Resolution]:
        """Girdi sırasını koruyarak çözümler. Yeni bulguları cache'e yazar."""
        if not refs:
            return []

        deadline_at = self._clock() + self._deadline_seconds
        cache = await self._matches.get_many(self._provider, _all_keys(refs))
        verified = await self._verify_ids(refs, cache)

        pending: list[CatalogMatch] = []
        results = await asyncio.gather(
            *(self._resolve_one(ref, cache, verified, pending, deadline_at) for ref in refs)
        )
        if pending:
            await self._matches.save(self._provider, pending)
        return list(results)

    async def _verify_ids(
        self, refs: list[TrackRef], cache: dict[str, CatalogMatch]
    ) -> dict[str, CatalogMatch]:
        """Cache'te olmayan tüm `provider_track_id`'leri tek çağrıda doğrular."""
        wanted = [
            ref.provider_track_id
            for ref in refs
            if ref.provider_track_id and id_key(ref.provider_track_id) not in cache
        ]
        if not wanted:
            return {}
        # Sıra korunarak tekilleştiriliyor: testte çağrı imzası deterministik olsun.
        unique = list(dict.fromkeys(wanted))
        try:
            found = await self._catalog.get_tracks(unique)
        except Exception:  # noqa: BLE001
            logger.warning("Katalog kimlik doğrulaması başarısız; ad aramasına düşülüyor")
            return {}

        verified: dict[str, CatalogMatch] = {}
        for provider_track_id in unique:
            track = found.get(provider_track_id)
            key = id_key(provider_track_id)
            if track is None:
                # Kimlik katalogda yok (parça kaldırılmış). Negatif olarak yazılıyor;
                # merdiven ad aramasına düşecek.
                verified[key] = CatalogMatch(
                    lookup_key=key,
                    provider_track_id=None,
                    match_method=CatalogMatchMethod.none,
                )
                continue
            verified[key] = _match_from_track(key, track, CatalogMatchMethod.provider_id, 1.0)
        return verified

    async def _resolve_one(
        self,
        ref: TrackRef,
        cache: dict[str, CatalogMatch],
        verified: dict[str, CatalogMatch],
        pending: list[CatalogMatch],
        deadline_at: float,
    ) -> Resolution:
        known = {**cache, **verified}

        # 1. adım: mevcut kimlik. Ağ çağrısı `_verify_ids`'te toplu yapıldı.
        if ref.provider_track_id:
            match = known.get(id_key(ref.provider_track_id))
            if match is not None:
                if match.lookup_key in verified and match.lookup_key not in cache:
                    pending.append(match)
                if match.provider_track_id is not None:
                    return _resolved(ref, match)

        # 2. adım: ISRC.
        if ref.isrc:
            key = isrc_key(ref.isrc)
            match = known.get(key)
            if match is None:
                if self._clock() >= deadline_at:
                    return _skipped(ref, "deadline")
                try:
                    match = await self._search_by_isrc(key, ref.isrc)
                except Exception:  # noqa: BLE001
                    logger.warning("ISRC araması başarısız: %s", ref.track_name)
                    return _skipped(ref, "provider_error")
                pending.append(match)
            if match.provider_track_id is not None:
                return _resolved(ref, match)

        # 3. adım: ad araması.
        key = name_key(ref.artist_name, ref.track_name)
        match = known.get(key)
        if match is None:
            if self._clock() >= deadline_at:
                return _skipped(ref, "deadline")
            try:
                match = await self._search_by_name(key, ref)
            except Exception:  # noqa: BLE001
                logger.warning("Ad araması başarısız: %s", ref.track_name)
                return _skipped(ref, "provider_error")
            pending.append(match)

        if match.provider_track_id is not None:
            return _resolved(ref, match)

        # 4. adım: çözülemedi. `confidence` doluysa aday çıkmış ama eşiği geçememiş.
        reason = "low_confidence" if match.confidence is not None else "no_match"
        return _skipped(ref, reason, confidence=match.confidence)

    async def _search_by_isrc(self, key: str, isrc: str) -> CatalogMatch:
        """ISRC araması: ilk sonuç kesin eşleşme, puanlamaya gerek yok."""
        async with self._semaphore:
            candidates = await self._catalog.search_tracks(CatalogQuery(isrc=isrc), 1)
        if not candidates:
            return CatalogMatch(
                lookup_key=key,
                provider_track_id=None,
                match_method=CatalogMatchMethod.none,
            )
        return _match_from_track(key, candidates[0], CatalogMatchMethod.isrc, 1.0)

    async def _search_by_name(self, key: str, ref: TrackRef) -> CatalogMatch:
        async with self._semaphore:
            candidates = await self._catalog.search_tracks(
                CatalogQuery(track_name=ref.track_name, artist_name=ref.artist_name),
                SEARCH_CANDIDATES,
            )
        if not candidates:
            # `confidence=None`: hiç aday çıkmadı, reddedilecek bir puan da yok.
            return CatalogMatch(
                lookup_key=key,
                provider_track_id=None,
                match_method=CatalogMatchMethod.none,
            )

        scored = [(score_candidate(ref, c), c) for c in candidates]
        best_score, best = max(scored, key=lambda pair: pair[0].score)
        if best_score.eliminated or best_score.score < ACCEPT_THRESHOLD:
            return CatalogMatch(
                lookup_key=key,
                provider_track_id=None,
                match_method=CatalogMatchMethod.none,
                confidence=best_score.score,
            )
        return _match_from_track(key, best, CatalogMatchMethod.search, best_score.score)


def _all_keys(refs: list[TrackRef]) -> list[str]:
    keys: list[str] = []
    for ref in refs:
        if ref.provider_track_id:
            keys.append(id_key(ref.provider_track_id))
        if ref.isrc:
            keys.append(isrc_key(ref.isrc))
        keys.append(name_key(ref.artist_name, ref.track_name))
    return list(dict.fromkeys(keys))


def _match_from_track(
    key: str, track: ProviderTrack, method: CatalogMatchMethod, confidence: float
) -> CatalogMatch:
    return CatalogMatch(
        lookup_key=key,
        provider_track_id=track.provider_id,
        match_method=method,
        confidence=confidence,
        isrc=track.isrc,
        duration_ms=track.duration_ms,
        track_name=track.name,
        artist_name=next(iter(track.artist_names), None),
    )


def _resolved(ref: TrackRef, match: CatalogMatch) -> Resolution:
    return Resolution(
        ref=ref,
        provider_track_id=match.provider_track_id,
        match_method=match.match_method,
        confidence=match.confidence,
    )


def _skipped(ref: TrackRef, reason: str, *, confidence: float | None = None) -> Resolution:
    return Resolution(
        ref=ref,
        provider_track_id=None,
        match_method=CatalogMatchMethod.none,
        confidence=confidence,
        reason=reason,
    )
