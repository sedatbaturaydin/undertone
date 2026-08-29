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
from collections.abc import Callable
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

# Sanatçı başına arama tavanı. Spotify istemcisinin kendi tavanı 20 sn
# (`spotify/http.py`), yani TEK yavaş çağrı bütün turu bekletebiliyor: Faz 2
# turunda yedi promptun ikisi 14-16 sn sürdü ve darboğaz buydu (V2 spec §13.3
# "Açık iş 1"). Ölçülen normal arama ~0,2-0,4 sn; 2,5 sn onun ~8 katı.
# 24 sanatçıdan birini kaybetmek bedava — havuz 120+ parça, 25'lik liste için
# fazlasıyla yeter.
PER_CALL_TIMEOUT_SECONDS = 2.5

# Havuz toplamanın tümü için sert tavan. Kullanıcı ekranda bekliyor; süre aşılırsa
# başlamamış aramalar denenmeden atlanır ve raporlanır — asla süresiz bloklanmaz
# (`resolver.py::RESOLVE_DEADLINE_SECONDS` ile aynı ilke).
POOL_DEADLINE_SECONDS = 6.0


# Sanatçı kataloğu yavaş değişir; bir gün fazlasıyla güvenli.
CACHE_TTL_SECONDS = 24 * 3600

# Süreç ömürlü sözlüğün üst sınırı. 2.000 sanatçı ~20.000 parça nesnesi tutar;
# taşınca en eski girdiler atılır.
CACHE_MAX_ARTISTS = 2000


class ArtistTrackCache:
    """Sanatçı -> arama sonucu, süreç ömürlü.

    **Neden var (canlı bulgu 2026-08-23).** Üretim başına 24 arama yapılıyor ve
    hiçbiri cache'lenmiyordu; beş üretim üst üste koşunca Spotify 429 döndürmeye
    başladı (28 kez) ve bir turda havuz tamamen boş kaldı. Kullanıcı başına dakikada
    5 üretim izni = dakikada 120 arama, Spotify'ın kayan pencere sınırına yakın.

    Vuruş oranı yüksek olmak zorunda: aynı kullanıcının zevk komşuluğu üretimler
    arası büyük ölçüde tekrar ediyor.

    Süreç içi, DB değil — `dependencies.py::_memory_catalog_matches` ile aynı
    gerekçe ve aynı sınır: yeniden başlatmada soğuk, süreçler arası paylaşılmıyor.
    Kalıcı sürüm (tablo + migration) gerekirse ayrı iş; bu, gözlenen patlama
    desenini kapatıyor.
    """

    def __init__(
        self,
        *,
        ttl_seconds: float = CACHE_TTL_SECONDS,
        max_artists: int = CACHE_MAX_ARTISTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max_artists
        self._clock = clock
        # Ekleme sırası korunuyor: taşma durumunda en eski atılıyor.
        self._entries: dict[str, tuple[float, list[ProviderTrack]]] = {}

    def get(self, name: str) -> list[ProviderTrack] | None:
        key = name.casefold()
        entry = self._entries.get(key)
        if entry is None:
            return None
        stored_at, tracks = entry
        if self._clock() - stored_at > self._ttl:
            del self._entries[key]
            return None
        return tracks

    def put(self, name: str, tracks: list[ProviderTrack]) -> None:
        key = name.casefold()
        # Var olan anahtar yeniden yazılırken sıranın sonuna taşınıyor: sık kullanılan
        # sanatçı taşma temizliğinde erken atılmasın.
        self._entries.pop(key, None)
        self._entries[key] = (self._clock(), tracks)
        while len(self._entries) > self._max:
            self._entries.pop(next(iter(self._entries)))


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
    # Katalogta EN AZ BİR parça döndüren sanatçıların casefold adları.
    # `metadata["sanatci_dondu"]` toplamı veriyor, bu küme kimlerin döndüğünü:
    # çağıran kademe kırılımını (çapa/keşif) ancak adlarla hesaplayabiliyor.
    # Metadata sözlüğüne konmuyor — o sözlük üretim kaydına yazılıyor ve
    # sanatçı listesi orada teşhis değil gürültü olurdu.
    resolved: frozenset[str] = frozenset()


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
    per_call_timeout: float = PER_CALL_TIMEOUT_SECONDS,
    deadline_seconds: float = POOL_DEADLINE_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    cache: ArtistTrackCache | None = None,
) -> Pool:
    """Sanatçı başına tek arama çağrısı; sonuçları tekilleştirip bayraklar.

    Sıra korunuyor: `gather` girdi sırasını koruyor ve sanatçı sırası LLM'in
    verdiği sıra — kürator düşerse hattın elinde kalan tek sıralama sinyali o
    (spec §9'un düşüş yolu).
    """
    if not artists:
        return Pool(
            tracks=[],
            resolved=frozenset(),
            metadata={
                "sanatci_istenen": 0,
                "sanatci_dondu": 0,
                "sanatci_hata": 0,
                "sanatci_yavas": 0,
                "sanatci_atlandi": 0,
                "sanatci_cache": 0,
                "havuz": 0,
                "havuz_tanidik": 0,
                "arama_ms": 0,
            },
        )

    semaphore = asyncio.Semaphore(concurrency)
    started = clock()
    deadline_at = started + deadline_seconds

    async def fetch(name: str) -> list[ProviderTrack] | str:
        """Parça listesi ya da başarısızlık sebebi (`"hata"`/`"yavas"`/`"atlandi"`).

        Boş liste = sanatçı bulunamadı; sebep kodları ondan ayrı sayılıyor, çünkü
        biri veri sorunu diğeri altyapı/gecikme sorunu ve ikisi farklı iş gerektirir.
        """
        if cache is not None:
            cached = cache.get(name)
            if cached is not None:
                # Cache vuruşu semaforu HİÇ tutmuyor: bekleyen gerçek çağrılara
                # yer açıyor ve son tarihi tüketmiyor.
                return cached

        async with semaphore:
            # Sıra beklerken son tarih dolmuş olabilir: başlamamış çağrı hiç
            # denenmez. Kuyruğun sonundaki sanatçıyı beklemek listeye bir şey
            # katmıyor, yalnızca kullanıcıyı bekletiyor.
            if clock() >= deadline_at:
                return "atlandi"
            try:
                found = await asyncio.wait_for(
                    catalog.search_tracks(CatalogQuery(artist_name=name), per_artist),
                    timeout=per_call_timeout,
                )
            except TimeoutError:
                logger.info("Sanatçı araması tavanı aştı, atlandı: %s", name)
                return "yavas"
            except Exception:  # noqa: BLE001
                # Bir sanatçının çağrısı düşerse tur düşmez: 20 sanatçılık havuz
                # 0 parçadan iyidir (zenginleştirme hattının ilkesiyle aynı).
                logger.warning("Sanatçı araması başarısız: %s", name)
                return "hata"

        matched = [t for t in found if _matches_artist(t, name)]
        if cache is not None:
            # Boş sonuç da yazılıyor: "bu sanatçı Spotify'da yok" bilgisi de pahalı
            # ve her üretimde yeniden öğrenmenin bedeli aynı çağrı.
            cache.put(name, matched)
        return matched

    hits = sum(1 for name in artists if cache is not None and cache.get(name) is not None)
    results = await asyncio.gather(*(fetch(name) for name in artists))
    arama_ms = int((clock() - started) * 1000)

    collected: dict[str, ProviderTrack] = {}
    failures: dict[str, int] = {}
    resolved: set[str] = set()
    returned = 0
    for name, tracks in zip(artists, results, strict=True):
        if isinstance(tracks, str):
            failures[tracks] = failures.get(tracks, 0) + 1
            continue
        if tracks:
            returned += 1
            resolved.add(name.casefold())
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
        resolved=frozenset(resolved),
        metadata={
            "sanatci_istenen": len(artists),
            "sanatci_dondu": returned,
            "sanatci_hata": failures.get("hata", 0),
            "sanatci_yavas": failures.get("yavas", 0),
            "sanatci_atlandi": failures.get("atlandi", 0),
            "sanatci_cache": hits,
            "havuz": len(pool),
            "havuz_tanidik": familiar,
            "arama_ms": arama_ms,
        },
    )
