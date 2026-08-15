"""Aday parça üretimi: Spotify katalog okumalarının sabit bütçeli fan-out'u.

**Bu modül I/O yapar**, dolayısıyla `app/services/recommendation/` altında değil —
o paketin saflığı 4A'nın bilinçli kararı.

Ağ bütçesi kasıtlı: bütçesiz bir fan-out `POST /generations`'ı dakikalara çıkarırdı.
Bütçe bittiğinde sessizce az aday üretmek yerine `stats`'a yazılıyor; "havuz küçüktü"
demek teşhis edilemez olurdu (4A'nın `short_by` raporlama ilkesi).

Kaynaklar payını **önceden** alıyor (spec §5.2). Tek sayaç sırayla paylaşıldığında
sanatçı kataloğu bütçenin tamamını yiyordu: 20 sanatçı × 4 çağrı = 80 > 60, yani
`me/tracks` ve `search` hiç çalışmıyordu. `search`+`genre:` ise `related-artists`
Şubat 2026'da kaldırıldığından (403) **gerçekten yeni sanatçıya açılan tek kapı**.

Çağrılar sınırlı eşzamanlılıkla yapılıyor (`catalog.get_tracks`'in deseni). Determinizm
bundan etkilenmiyor: her kaynağın payı sabit ve sanatçı sayısı paya göre **önceden**
kesiliyor, dolayısıyla hangi çağrının önce bittiği sonucu değiştirmiyor.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.schemas.intent import PromptIntent
from app.services.catalog.matching import extract_version_signals, name_key
from app.services.catalog.models import CatalogQuery
from app.services.metadata.models import CachedArtist
from app.services.music.models import ProviderAlbum, ProviderTrack
from app.services.recommendation.models import UserProfile
from app.services.recommendation.vectors import cosine
from app.services.spotify.errors import SpotifyError, SpotifyQuotaExceeded

logger = logging.getLogger(__name__)

_CONFIG_FILE = "candidate_config.v1.json"

# Sanatçı başına çağrı: 1 albüm listesi + `albums_per_artist` albüm parçası okuması.
_ARTIST_LIST_CALL = 1


def _data_dir() -> Path:
    # parents: [0]=generation [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def candidate_config() -> dict:
    return json.loads((_data_dir() / _CONFIG_FILE).read_text(encoding="utf-8"))


class CatalogReader(Protocol):
    """`SpotifyCatalogProvider`'ın bu modülün kullandığı yüzeyi.

    Protocol olarak duruyor ki test sahte bir sağlayıcı verebilsin ve ileride başka
    bir sağlayıcı (Apple Music) aynı yüzeyi karşılayabilsin.
    """

    async def get_artist_albums(
        self, artist_id: str, *, limit: int = 20
    ) -> list[ProviderAlbum]: ...

    async def get_album_tracks(self, album: ProviderAlbum) -> list[ProviderTrack]: ...

    async def get_saved_tracks(self, limit: int = 50) -> list[ProviderTrack]: ...

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]: ...


class CallBudget:
    """Üretim başına Spotify çağrı sayacı.

    Sınıf, sayaç fonksiyonu değil: bütçe birden çok kaynak arasında paylaşılıyor ve
    her kaynağın kendi sayacını tutması, toplamın kaçmasına açık kapı bırakırdı.

    Kaynaklar `reserve` ile pay alıyor; `take` payı olmayan doğrudan kullanım için
    duruyor. `exhausted`, "bütçe doldu" değil **"bir çağrı hakkı reddedildi"** demek:
    payların tamamı kullanıldığında sağlıklı bir üretimde de `spent == limit` olur,
    o durum teşhis sinyali değildir.
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._reserved = 0
        self._spent = 0
        self._denied = False

    def reserve(self, count: int) -> BudgetShare:
        """Bir kaynağa pay ayırır. Toplam yetmiyorsa kalan kadarını verir ve kısıtı işaretler."""
        granted = max(0, min(count, self._limit - self._reserved))
        if granted < count:
            self.mark_short()
        self._reserved += granted
        return BudgetShare(self, granted)

    def take(self) -> bool:
        """Bir çağrı hakkı ayırır. Bütçe dolmuşsa `False` — çağıran çağrıyı yapmamalı."""
        if self._spent >= self._limit:
            self.mark_short()
            return False
        self._spent += 1
        return True

    def mark_short(self) -> None:
        """Bütçe yüzünden iş kesildiğini işaretler; `stats.budget_exhausted` bunu okuyor."""
        self._denied = True

    @property
    def spent(self) -> int:
        return self._spent

    @property
    def exhausted(self) -> bool:
        return self._denied


class BudgetShare:
    """Tek kaynağın bütçe payı. Yalnızca `CallBudget.reserve` üretir.

    Payını aşamaz **ve** toplam bütçeyi aşamaz: ikinci kontrol fazlalık gibi görünse de
    payların toplamı yanlışlıkla `max_spotify_calls`'ı geçerse tek koruma o olur.
    """

    def __init__(self, budget: CallBudget, capacity: int) -> None:
        self._budget = budget
        self._capacity = capacity
        self._spent = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    def take(self) -> bool:
        if self._spent >= self._capacity:
            self._budget.mark_short()
            return False
        if not self._budget.take():
            return False
        self._spent += 1
        return True


@dataclass(frozen=True)
class CandidateCollection:
    """Toplama sonucu: nihai aday listesi ve şeffaflık için `stats`.

    `stats`'taki kaynak sayaçları (`from_artist_catalog`, `from_saved`, `from_search`)
    yalnızca **birinci kademe** kabulü sayar (provider_track_id dedup'ından geçen
    adaylar); ikinci kademe sürüm dedup'ı (`_dedup_by_version`) bunlardan sonra çalışır
    ve sayaçlara dokunmaz (bkz. `collect` içindeki ilgili yorum). Bu yüzden kaynak
    sayılarının toplamı `len(tracks)`'ten büyük olabilir — aradaki fark, kaynaklar
    arası (ör. `from_search`'ten gelen bir sürümün `from_artist_catalog`'takiyle aynı
    dedup anahtarına çökmesi) sürüm kopyalarının sayısıdır. Havuz boyutunu okuyan bir
    tüketici bunları toplamak yerine `len(tracks)`'e bakmalı.
    """

    tracks: list[ProviderTrack] = field(default_factory=list)
    # Şeffaflık: kaynak başına sayı, harcanan çağrı, hata sayısı, bütçe durumu.
    stats: dict[str, int | bool] = field(default_factory=dict)


def _version_rank(album_type: str | None) -> int:
    """Sürüm rütbesi: aynı şarkının hangi sürümü hem albüm kesmesinde hem dedup'ta kazanır.

    Tek fonksiyon iki yerden kullanılıyor (`_ordered_albums` ve `_dedup_by_version`) ki
    ikisi ayrışmasın: albüm kesmesi zaten en iyi sürümü tutmazsa, dedup'ın hangi sürümü
    seçtiğinin önemi kalmaz — spec §5.4'ün "albüm kazanır" kuralı iki noktada da geçerli.
    Küçük değer kazanır; compilation ve single genelde aynı kaydın tekrarı.
    """
    return {"album": 0, "single": 1, "compilation": 2}.get(album_type or "", 3)


def _ordered_albums(albums: list[ProviderAlbum]) -> list[ProviderAlbum]:
    """Albümleri rütbeye göre sıralar: kesme (`albums_per_artist`) ham sırayı değil bunu izler."""
    return sorted(albums, key=lambda a: (_version_rank(a.album_type), a.provider_id))


def _dedup_key(track: ProviderTrack) -> tuple[str, frozenset[str]]:
    """İkinci kademe dedup anahtarı: ad + **semantik** sürüm sinyalleri.

    `name_key` tek başına yetmiyor: `strip_version_suffix` semantik ekleri de attığı için
    "Creep", "Creep - Acoustic" ve "Creep (Live)" aynı anahtara çöküyordu ve kazanan
    yalnızca `album_type` rütbesiyle, prompt'tan bağımsız seçiliyordu. Spec §5.4 dedup'ı
    "remaster ile orijinal" için istiyor, yani **nötr** ekler için.

    `extract_version_signals` tam bu ayrımı yapıyor: remaster/deluxe/radio edit/mono boş
    küme döndürüyor (→ aynı aday), acoustic/live/remix/instrumental/demo dolu (→ ayrı aday).
    """
    artist_name = track.artist_names[0] if track.artist_names else ""
    return (
        name_key(artist_name, track.name),
        extract_version_signals(track.name, track.album_name),
    )


def _dedup_by_version(tracks: list[ProviderTrack]) -> list[ProviderTrack]:
    """İkinci kademe tekilleştirme: aynı şarkının nötr sürümlerini tek adaya indirger.

    Birinci kademe (`provider_track_id`) yalnızca birebir aynı Spotify kaydını yakalar;
    remaster ile orijinal, ya da derleme albümündeki tekrar, farklı `provider_track_id`
    taşıdığından oradan kaçar (spec §5.4). Gruplama sırası önemsiz: kazanan her grupta
    `(rütbe, provider_track_id)` ile belirleniyor, dolayısıyla girdi sırasından bağımsız
    deterministik.
    """
    groups: dict[tuple[str, frozenset[str]], list[ProviderTrack]] = {}
    for track in tracks:
        groups.setdefault(_dedup_key(track), []).append(track)
    return [
        min(group, key=lambda t: (_version_rank(t.album_type), t.provider_id))
        for group in groups.values()
    ]


def _top_artist_ids(
    profile: UserProfile, limit: int, *, priority: list[str] | None = None
) -> list[str]:
    """Affinity'si en yüksek sanatçılar. Beraberlikte id: determinizm zorunlu.

    `priority`: prompt'ta referans verilen sanatçılar başa alınır — kullanıcı adını
    andıysa o sanatçının kataloğu bütçe kesmesine kurban gitmemeli.
    """
    ranked = sorted(profile.artist_affinity.items(), key=lambda kv: (-kv[1], kv[0]))
    combined: list[str] = [*(priority or []), *(artist_id for artist_id, _ in ranked)]
    return list(dict.fromkeys(combined))[:limit]


async def _album_tracks(
    catalog: CatalogReader,
    album: ProviderAlbum,
    semaphore: asyncio.Semaphore,
    quota: asyncio.Event,
) -> list[ProviderTrack] | None:
    """Tek albümün parçaları; hata `None` döner (sayaç çağıranda tutuluyor)."""
    if quota.is_set():
        return None
    try:
        async with semaphore:
            return await catalog.get_album_tracks(album)
    except SpotifyQuotaExceeded:
        # Kota üretim boyunca geçmez; kalan tüm çağrılar iptal (devre kesici).
        quota.set()
        return None
    except SpotifyError as exc:
        logger.info("Albüm parçaları alınamadı: album=%s hata=%s", album.provider_id, exc)
        return None


async def _artist_tracks(
    catalog: CatalogReader,
    artist_id: str,
    *,
    albums_per_artist: int,
    share: BudgetShare,
    semaphore: asyncio.Semaphore,
    quota: asyncio.Event,
) -> tuple[list[ProviderTrack], int]:
    """Tek sanatçının albümlerinden parçalar. `(parçalar, hata_sayısı)`."""
    if quota.is_set() or not share.take():
        return [], 0
    try:
        async with semaphore:
            albums = await catalog.get_artist_albums(artist_id)
    except SpotifyQuotaExceeded:
        quota.set()
        return [], 1
    except SpotifyError as exc:
        logger.info("Sanatçı albümleri alınamadı: artist=%s hata=%s", artist_id, exc)
        return [], 1

    selected: list[ProviderAlbum] = []
    for album in _ordered_albums(albums)[:albums_per_artist]:
        if not share.take():
            break
        selected.append(album)

    fetched = await asyncio.gather(
        *(_album_tracks(catalog, a, semaphore, quota) for a in selected)
    )

    tracks: list[ProviderTrack] = []
    errors = 0
    for result in fetched:
        if result is None:
            errors += 1
        else:
            tracks.extend(result)
    return tracks, errors


async def _collect_artist_catalog(
    catalog: CatalogReader,
    artist_ids: list[str],
    *,
    albums_per_artist: int,
    share: BudgetShare,
    semaphore: asyncio.Semaphore,
    quota: asyncio.Event,
) -> tuple[list[ProviderTrack], int]:
    """1. kaynak: sanatçı kataloğu — deep cut'ların tek kaynağı."""
    results = await asyncio.gather(
        *(
            _artist_tracks(
                catalog,
                artist_id,
                albums_per_artist=albums_per_artist,
                share=share,
                semaphore=semaphore,
                quota=quota,
            )
            for artist_id in artist_ids
        )
    )
    tracks: list[ProviderTrack] = []
    errors = 0
    # `gather` girdi sırasını koruyor: birleştirme tamamlanma sırasına göre değil.
    for artist_tracks, artist_errors in results:
        tracks.extend(artist_tracks)
        errors += artist_errors
    return tracks, errors


async def _collect_saved(
    catalog: CatalogReader,
    *,
    share: BudgetShare,
    semaphore: asyncio.Semaphore,
    quota: asyncio.Event,
) -> tuple[list[ProviderTrack], int]:
    """2. kaynak: kayıtlı şarkılar — tanıdık taraf."""
    if quota.is_set() or not share.take():
        return [], 0
    try:
        async with semaphore:
            return await catalog.get_saved_tracks(), 0
    except SpotifyQuotaExceeded:
        quota.set()
        return [], 1
    except SpotifyError as exc:
        logger.info("Kayıtlı şarkılar alınamadı: %s", exc)
        return [], 1


async def _collect_similar(
    catalog: CatalogReader,
    seeds: list[CachedArtist],
    *,
    limit: int,
    share: BudgetShare,
    semaphore: asyncio.Semaphore,
    quota: asyncio.Event,
) -> tuple[list[ProviderTrack], int]:
    """3. kaynak: benzer sanatçıların parçaları.

    Kullanıcı tanımı (2026-08-15): playlist "dinlediği sanatçılardan ve dinlediği
    sanatçıya BENZER sanatçılardan" kurulur. Tohum sanatçılar küresel cache'ten,
    zevk vektörüne kosinüs benzerliğiyle seçilir (`select_similar_seeds`); genre'nin
    küresel popüler şarkılarını getiren eski `genre:` araması bu tanımın tersiydi
    (slowcore dinleyicisine Metallica) ve kaldırıldı.
    """
    granted: list[CachedArtist] = []
    for seed in seeds:
        if not share.take():
            break
        granted.append(seed)

    async def fetch(seed: CachedArtist) -> list[ProviderTrack] | None:
        if quota.is_set():
            return None
        try:
            async with semaphore:
                return await catalog.search_tracks(CatalogQuery(artist_name=seed.name), limit)
        except SpotifyQuotaExceeded:
            quota.set()
            return None
        except SpotifyError as exc:
            logger.info("Benzer sanatçı araması başarısız: artist=%s hata=%s", seed.name, exc)
            return None

    results = await asyncio.gather(*(fetch(seed) for seed in granted))

    tracks: list[ProviderTrack] = []
    errors = 0
    for result in results:
        if result is None:
            errors += 1
        else:
            tracks.extend(result)
    return tracks, errors


def select_similar_seeds(
    cached: list[CachedArtist],
    profile: UserProfile,
    *,
    limit: int,
    anchor: dict[str, float] | None = None,
) -> list[CachedArtist]:
    """Kullanıcının dinlediklerine EN BENZEYEN cache sanatçıları (saf).

    Benzerlik = sanatçı etiket vektörü ile çapa vektörünün kosinüsü. Çapa
    varsayılan olarak zevk vektörü; kullanıcı prompt'ta referans sanatçı verdiyse
    ("BCNR gibi") çapa o sanatçıların vektörüne kayar — "benzer", genel zevke değil
    referansa benzer demektir. Profilde zaten olan sanatçılar elenir — onlar
    1. kaynağın (kendi katalogları) işi. Beraberlikte id: determinizm zorunlu.
    """
    anchor_vector = anchor if anchor else profile.taste_vector
    ranked = sorted(
        (a for a in cached if a.provider_artist_id not in profile.artist_affinity),
        key=lambda a: (-cosine(anchor_vector, a.tags), a.provider_artist_id),
    )
    return ranked[:limit]


async def collect(
    catalog: CatalogReader,
    profile: UserProfile,
    intent: PromptIntent,
    *,
    budget: CallBudget,
    similar_seeds: list[CachedArtist] | None = None,
    priority_artist_ids: list[str] | None = None,
) -> CandidateCollection:
    """Aday havuzunu toplar. **İstisna fırlatmaz**: kaynak hatası sayılır ve geçilir."""
    config = candidate_config()

    # Rezervasyon sırası kaynak sırası DEĞİL: küçük ve sabit paylar (kayıtlı, arama)
    # önce ayrılıyor ki kataloğun iştahı onları yutmasın. Katalog kalanı alıyor.
    saved_share = budget.reserve(int(config["saved_call_share"]))
    similar_share = budget.reserve(int(config["similar_call_share"]))
    catalog_share = budget.reserve(int(config["artist_catalog_call_share"]))

    albums_per_artist = int(config["albums_per_artist"])
    per_artist_cost = _ARTIST_LIST_CALL + albums_per_artist
    # Sanatçı sayısı payına göre ÖNCEDEN kesiliyor: çağrı sırasında bütçe tükenmesine
    # bırakılsaydı hangi sanatçının elendiği eşzamanlı tamamlanma sırasına bağlı olurdu.
    affordable_artists = catalog_share.capacity // per_artist_cost
    artist_ids = _top_artist_ids(
        profile, int(config["max_artists"]), priority=priority_artist_ids
    )
    if len(artist_ids) > affordable_artists:
        budget.mark_short()
        artist_ids = artist_ids[:affordable_artists]

    semaphore = asyncio.Semaphore(int(config["fetch_concurrency"]))
    # Devre kesici: QUOTA_EXCEEDED bir kez görülünce bu üretimin kalan TÜM Spotify
    # çağrıları iptal — kota Retry-After ile geçmiyor ve her deneme tazeliyor
    # (canlı gözlem 2026-08-16).
    quota = asyncio.Event()
    catalog_result, saved_result, similar_result = await asyncio.gather(
        _collect_artist_catalog(
            catalog,
            artist_ids,
            albums_per_artist=albums_per_artist,
            share=catalog_share,
            semaphore=semaphore,
            quota=quota,
        ),
        _collect_saved(catalog, share=saved_share, semaphore=semaphore, quota=quota),
        _collect_similar(
            catalog,
            similar_seeds or [],
            limit=int(config["search_limit"]),
            share=similar_share,
            semaphore=semaphore,
            quota=quota,
        ),
    )

    collected: dict[str, ProviderTrack] = {}
    stats: dict[str, int | bool] = {
        "from_artist_catalog": 0,
        "from_saved": 0,
        "from_similar": 0,
        "source_errors": 0,
    }

    def add(tracks: list[ProviderTrack], counter: str) -> None:
        for track in tracks:
            # Yerel dosyalar `id: null` ile geliyor ve `to_track` bunu `None` bırakıyor.
            # Tek bozuk öğe tüm üretimi düşürmemeli (sıralama anahtarı `str` bekliyor).
            if not track.provider_id or track.provider_id in collected:
                continue
            collected[track.provider_id] = track
            stats[counter] = int(stats[counter]) + 1

    # Ekleme sırası sabit: birinci kademe dedup'ta ilk gelen kazandığından bu sıra
    # sonucun bir parçası ve eşzamanlı tamamlanma sırasından bağımsız olmalı.
    add(catalog_result[0], "from_artist_catalog")
    add(saved_result[0], "from_saved")
    add(similar_result[0], "from_similar")

    stats["source_errors"] = catalog_result[1] + saved_result[1] + similar_result[1]
    stats["spotify_calls"] = budget.spent
    stats["budget_exhausted"] = budget.exhausted
    stats["quota_exhausted"] = quota.is_set()

    # İkinci kademe dedup sayaçlara dokunmuyor: stats "kaynaktan kabul edilen" adedini
    # tutuyor, bir adayın daha iyi sürümle değişmesi kaynağın verimini değiştirmiyor.
    # `or ""`: birinci kademe zaten boş id'leri elemiş olsa da sıralama anahtarının tek
    # bozuk öğe yüzünden TypeError fırlatmaması savunma katmanı olarak duruyor.
    tracks = sorted(
        _dedup_by_version(list(collected.values())), key=lambda t: t.provider_id or ""
    )
    return CandidateCollection(tracks=tracks, stats=stats)
