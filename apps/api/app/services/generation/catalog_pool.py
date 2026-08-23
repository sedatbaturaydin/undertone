"""Sanatçı adlarından gerçek parça havuzu (V2 spec §7 düzeltmesi).

Hattın uydurmaya kapalı olmasının sebebi bu modül: havuzdaki her parça Spotify'dan
okundu, `provider_id` elde, çözümleme adımı yok. LLM ne isterse istesin, listeye
yalnızca gerçekten var olan kayıtlar girebiliyor.

**Kaynak neden yalnızca arama (ölçüm 2026-08-23, canlı API):**

| Uç | Sonuç |
|---|---|
| `GET /artists/{id}/top-tracks` | 403 Forbidden (her market değeriyle) |
| `search?q=artist:"X"&type=track` | çalışıyor, tam nesne (kapak + ISRC) |
| `search` limit tavanı | 10 |

Albüm kazıma (`get_album_tracks`) bilinçli olarak kullanılmıyor: sadeleştirilmiş
nesne döndürüyor ve kapaklar boş kalıyor (V1 spec §6'nın bilinen sınırı), oysa
kapaklar mobilde yeni gösteriliyor.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Protocol

from app.services.catalog.dedup import dedup_by_version
from app.services.catalog.models import CatalogQuery
from app.services.generation.familiarity import KnownSet, is_known_artist, is_known_track
from app.services.music.models import ProviderTrack

logger = logging.getLogger(__name__)

# Spotify arama limit tavanı (20 ve 50 -> `400 Invalid limit`, ölçüldü).
PER_ARTIST = 10

# Kayan 30 sn'lik pencere; token bucket gerekmiyor (`resolver.py`'nin gerekçesi).
# 24 sanatçı / 8 = 3 dalga.
POOL_CONCURRENCY = 8


class TrackSearching(Protocol):
    """`SpotifyCatalogProvider`'ın bu modülün kullandığı yüzeyi: yalnızca arama.

    Protocol olarak duruyor ki test sahte bir sağlayıcı `get_tracks`/`get_saved_tracks`
    olmadan verebilsin (`CatalogReader` ve `TrackLookup` ile aynı gerekçe).
    """

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]: ...


@dataclass(frozen=True)
class PoolTrack:
    track: ProviderTrack
    known_track: bool
    known_artist: bool


@dataclass(frozen=True)
class Pool:
    tracks: list[PoolTrack]
    metadata: dict[str, object]


def _matches_artist(track: ProviderTrack, wanted: str) -> bool:
    """`artist:"X"` filtresi komşu sanatçı döndürebiliyor: ölçümde
    `artist:"Slow Pulp"` sorgusu ROSALÍA'nın "Catalina"sını döndürdü. Havuzun
    sanatçı kümesi LLM'in seçtiği küme olmalı, Spotify'ın çağrışımı değil.

    İlk sanatçıya bakılıyor: featuring'de asıl icracı ilk sırada.
    """
    if not track.artist_names:
        return False
    return track.artist_names[0].casefold() == wanted.casefold()


async def build_pool(
    catalog: TrackSearching,
    artists: list[str],
    known: KnownSet,
    *,
    per_artist: int = PER_ARTIST,
    concurrency: int = POOL_CONCURRENCY,
) -> Pool:
    """Sanatçı başına tek arama çağrısı; sonuçları tekilleştirip bayraklar.

    Sıra korunuyor: `gather` girdi sırasını koruyor ve sanatçı sırası LLM'in
    verdiği sıra — kürator düşerse hattın elinde kalan tek sıralama sinyali o
    (spec §9'un düşüş yolu).
    """
    if not artists:
        return Pool(
            tracks=[],
            metadata={
                "sanatci_istenen": 0,
                "sanatci_dondu": 0,
                "sanatci_hata": 0,
                "havuz": 0,
                "havuz_tanidik": 0,
                "arama_ms": 0,
            },
        )

    semaphore = asyncio.Semaphore(concurrency)
    started = time.monotonic()

    async def fetch(name: str) -> list[ProviderTrack] | None:
        """`None` = çağrı hata verdi. Boş liste = sanatçı bulunamadı; ikisi ayrı
        sayılıyor, çünkü biri altyapı sorunu diğeri veri sorunu."""
        try:
            async with semaphore:
                found = await catalog.search_tracks(
                    CatalogQuery(artist_name=name), per_artist
                )
        except Exception:  # noqa: BLE001
            # Bir sanatçının çağrısı düşerse tur düşmez: 20 sanatçılık havuz
            # 0 parçadan iyidir (zenginleştirme hattının ilkesiyle aynı).
            logger.warning("Sanatçı araması başarısız: %s", name)
            return None
        return [t for t in found if _matches_artist(t, name)]

    results = await asyncio.gather(*(fetch(name) for name in artists))
    arama_ms = int((time.monotonic() - started) * 1000)

    collected: dict[str, ProviderTrack] = {}
    errors = 0
    returned = 0
    for tracks in results:
        if tracks is None:
            errors += 1
            continue
        if tracks:
            returned += 1
        for track in tracks:
            # Birinci kademe: birebir aynı Spotify kaydı.
            collected.setdefault(track.provider_id, track)

    # İkinci kademe: remaster/derleme tekrarı. Aynı şarkının iki sürümü havuzda
    # iki yuva tutar ve küratöre yanlış çeşitlilik izlenimi verir.
    deduped = dedup_by_version(list(collected.values()))
    # Sıra sağlayıcının döndürdüğü sıraya (alaka) göre geri kuruluyor: `dedup_by_version`
    # gruplama sırası veriyor, oysa alaka sırası havuzun tek kalite sinyali.
    order = {pid: i for i, pid in enumerate(collected)}
    deduped.sort(key=lambda t: order.get(t.provider_id, len(order)))

    pool = [
        PoolTrack(
            track=track,
            known_track=is_known_track(track, known),
            known_artist=is_known_artist(track, known),
        )
        for track in deduped
    ]
    familiar = sum(1 for item in pool if item.known_track)

    return Pool(
        tracks=pool,
        metadata={
            "sanatci_istenen": len(artists),
            "sanatci_dondu": returned,
            "sanatci_hata": errors,
            "havuz": len(pool),
            "havuz_tanidik": familiar,
            "arama_ms": arama_ms,
        },
    )
