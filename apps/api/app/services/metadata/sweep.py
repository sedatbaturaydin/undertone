"""Haftalık Wikidata süpürmesi (spec 2026-08-15 §4.6).

P1902+P434+P136 taşıyan tüm sanatçıları 62 dilimde (Spotify ID ilk karakteri, base62)
yerel cache'e indirir. WDQS agresif limitleyebiliyor (canlı ölçüm 2026-08-15: 429,
"1 req/min"): tempo yapılandırılabilir, art arda hata soğumaya geçirir, ilerleme
`wikidata_sweep_state`'te — süreç ölse de kaldığı dilimden sürer.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

from app.repositories.protocols import ArtistMetadataRepository, SweepStateRepository
from app.services.metadata.enrichment import SPOTIFY_ID_CONFIDENCE
from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.models import (
    ArtistMetadata,
    ArtistRef,
    MatchMethod,
    ResolvedArtist,
    SweepState,
)
from app.services.metadata.ontology import MAPPING_VERSION, map_genres
from app.services.metadata.wikidata import SweepRow, WikidataSpotifyProvider

logger = logging.getLogger(__name__)

# Spotify ID'leri base62; ilk karakter 62 dilim verir. Dilim sırası alfabedeki sıra.
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_SLICE_COUNT = len(_ALPHABET)

# Aynı dilim art arda bu kadar kez başarısız olursa 62 alt dilime bölünür: büyük
# dilimler WDQS'in 60 sn sorgu tavanına takılabiliyor.
_SUBDIVIDE_AFTER = 2

# Art arda bu kadar advance başarısız olursa soğumaya geçilir: WDQS kesintisinde
# her boşta kalma anında yeniden vurmanın anlamı yok.
_MAX_CONSECUTIVE_FAILURES = 5
FAILURE_COOLDOWN_SECONDS = 3600.0

# Toplu yazım parça boyutu: tek VALUES ifadesinde binlerce satır istemiyoruz.
_WRITE_CHUNK = 500


class WikidataSweeper:
    """Dilim dilim ilerleyen süpürücü. Repo'lar çağrı başına verilir (session tur
    başına açılıyor — worker'ın `one_round` deseni); sayaçlar örnekte yaşar."""

    def __init__(
        self,
        provider: WikidataSpotifyProvider,
        *,
        interval_days: int,
        query_interval_seconds: float,
        max_artists: int,
        sleeper=asyncio.sleep,
        clock=time.monotonic,
    ) -> None:
        self._provider = provider
        self._interval = timedelta(days=interval_days)
        self._query_interval = query_interval_seconds
        self._max_artists = max_artists
        self._sleep = sleeper
        self._clock = clock
        self._slice_failures = 0
        self._consecutive_failures = 0
        self._cooldown_until = 0.0
        self._last_query_at: float | None = None

    def _due(self, state: SweepState, now: datetime) -> bool:
        if self._clock() < self._cooldown_until:
            return False
        if state.current_slice is not None:
            return True  # yarım kalmış tur her zaman sürdürülür
        if state.last_completed_at is None:
            return True
        return now - state.last_completed_at >= self._interval

    async def advance_if_due(
        self,
        state_repo: SweepStateRepository,
        artists: ArtistMetadataRepository,
        *,
        now: datetime | None = None,
    ) -> bool:
        moment = now or datetime.now(UTC)
        state = await state_repo.get()
        if not self._due(state, moment):
            return False

        # `rows_upserted` bu TURDA yazılan satır sayısıdır, ömür boyu toplam değil:
        # yeni tur başlarken (current_slice None idiyse) sıfırdan başlar. Aksi halde
        # haftalık turlar aynı sanatçıları upsert ettiği için tablo büyümese de sayaç
        # her turda artar, birkaç turda tavana çarpar ve süpürme kalıcı olarak
        # etkisiz kalırdı (spec §4.6 tavanın amacı tablo boyutunu korumak).
        round_rows = state.rows_upserted if state.current_slice is not None else 0

        if round_rows >= self._max_artists:
            logger.warning(
                "Süpürme tavanında: %s satır ≥ %s. Tur kapatıldı.",
                round_rows,
                self._max_artists,
            )
            # Tavana çarpan tur tamamlanmış sayılır: her boşta kalmada WARNING basılmasın.
            await state_repo.save(
                SweepState(
                    last_completed_at=moment, current_slice=None,
                    rows_upserted=round_rows,
                )
            )
            return False

        index = state.current_slice or 0
        try:
            rows = await self._fetch_slice(_ALPHABET[index])
        except MetadataUnavailable as exc:
            self._slice_failures += 1
            self._consecutive_failures += 1
            logger.info("Süpürme dilimi başarısız: %s (%s)", _ALPHABET[index], exc)
            if self._consecutive_failures >= _MAX_CONSECUTIVE_FAILURES:
                self._cooldown_until = self._clock() + FAILURE_COOLDOWN_SECONDS
                self._consecutive_failures = 0
                logger.warning("Süpürme art arda başarısız; %s sn soğuma", FAILURE_COOLDOWN_SECONDS)
            return False

        self._consecutive_failures = 0
        self._slice_failures = 0
        # Toplu yazım, parçalar halinde: satır başına commit dilimi onlarca dakikaya
        # çıkarıyordu (ölçüm 2026-08-15, ~100 satır/dk); tek dev VALUES ifadesi de
        # istenmez — 500'lük parçalar iki kaygıyı da karşılıyor.
        for start in range(0, len(rows), _WRITE_CHUNK):
            await self._write_chunk(artists, rows[start : start + _WRITE_CHUNK])

        next_index = index + 1
        if next_index >= _SLICE_COUNT:
            await state_repo.save(
                SweepState(
                    last_completed_at=moment, current_slice=None,
                    rows_upserted=round_rows + len(rows),
                )
            )
            logger.info("Süpürme turu tamamlandı: toplam %s satır", round_rows + len(rows))
        else:
            await state_repo.save(
                SweepState(
                    last_completed_at=state.last_completed_at, current_slice=next_index,
                    rows_upserted=round_rows + len(rows),
                )
            )
        return True

    async def _fetch_slice(self, prefix: str) -> list[SweepRow]:
        if self._slice_failures >= _SUBDIVIDE_AFTER:
            return await self._fetch_subdivided(prefix)
        await self._pace()
        return await self._provider.sweep_slice(prefix)

    async def _fetch_subdivided(self, prefix: str) -> list[SweepRow]:
        """Dilim iki kez başarısız oldu: 62 alt dilime böl; batan alt dilim atlanır
        (idempotent upsert — kaçan satırları bir sonraki haftalık tur toplar).

        Ama alt dilimlerin TÜMÜ başarısız olursa (WDQS tamamen erişilemez), bunu
        sessizce "boş ama başarılı" saymıyoruz: öyle sayarsak art arda hata sayacı
        hiç ilerlemez ve soğuma devreye asla girmez. En az bir alt dilim başarılı
        olmadıkça `MetadataUnavailable` yukarı fırlatılır."""
        rows: list[SweepRow] = []
        any_success = False
        for ch in _ALPHABET:
            await self._pace()
            try:
                rows.extend(await self._provider.sweep_slice(prefix + ch))
                any_success = True
            except MetadataUnavailable:
                logger.warning("Alt dilim atlandı: %s", prefix + ch)
        if not any_success:
            raise MetadataUnavailable(f"Tüm alt dilimler başarısız: {prefix}*")
        return rows

    async def _pace(self) -> None:
        if self._last_query_at is not None:
            elapsed = self._clock() - self._last_query_at
            if elapsed < self._query_interval:
                await self._sleep(self._query_interval - elapsed)
        self._last_query_at = self._clock()

    async def _write_chunk(self, artists: ArtistMetadataRepository, rows: list[SweepRow]) -> None:
        # Hızlı yolla (enrich_via_spotify) birebir aynı satırlar: iki yol idempotent
        # kesişir, hangisinin önce yazdığı fark etmez.
        identities: list[tuple[ArtistRef, ResolvedArtist]] = []
        metadata_items: list[ArtistMetadata] = []
        for row in rows:
            ref = ArtistRef(provider="spotify", provider_artist_id=row.spotify_id, name=row.name)
            identities.append(
                (
                    ref,
                    ResolvedArtist(
                        mbid=row.mbid, name=row.name,
                        match_method=MatchMethod.spotify_id, confidence=SPOTIFY_ID_CONFIDENCE,
                    ),
                )
            )
            mapped = map_genres(row.genres)
            metadata_items.append(
                ArtistMetadata(
                    mbid=row.mbid, name=row.name, tags=mapped.tags, raw_genres=row.genres,
                    confidence=mapped.mapped_ratio * SPOTIFY_ID_CONFIDENCE,
                    sources=["wikidata"], mapping_version=MAPPING_VERSION,
                )
            )
        await artists.save_identities(identities)
        await artists.save_metadata_bulk(metadata_items)
