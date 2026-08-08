"""Aday parça üretimi: Spotify katalog okumalarının sabit bütçeli fan-out'u.

**Bu modül I/O yapar**, dolayısıyla `app/services/recommendation/` altında değil —
o paketin saflığı 4A'nın bilinçli kararı.

Ağ bütçesi kasıtlı: bütçesiz bir fan-out `POST /generations`'ı dakikalara çıkarırdı.
Bütçe bittiğinde sessizce az aday üretmek yerine `stats`'a yazılıyor; "havuz küçüktü"
demek teşhis edilemez olurdu (4A'nın `short_by` raporlama ilkesi).

Kaynak sırası önemli: sanatçı kataloğu → kayıtlı şarkılar → tag komşuluğu araması.
Sonuncusu `related-artists` Şubat 2026'da kaldırıldığından (403) **gerçekten yeni
sanatçıya açılan tek kapı**; bütçenin sonuna bırakılmıyor, kendi payı ayrılıyor.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.schemas.intent import PromptIntent
from app.services.catalog.matching import name_key
from app.services.catalog.models import CatalogQuery
from app.services.music.models import ProviderAlbum, ProviderTrack
from app.services.recommendation.models import UserProfile
from app.services.spotify.errors import SpotifyError

logger = logging.getLogger(__name__)

_CONFIG_FILE = "candidate_config.v1.json"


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

    async def search_tracks(self, query: CatalogQuery, limit: int) -> list[ProviderTrack]: ...


class CallBudget:
    """Üretim başına Spotify çağrı sayacı.

    Sınıf, sayaç fonksiyonu değil: bütçe birden çok kaynak arasında paylaşılıyor ve
    her kaynağın kendi sayacını tutması, toplamın kaçmasına açık kapı bırakırdı.
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._spent = 0

    def take(self) -> bool:
        """Bir çağrı hakkı ayırır. Bütçe dolmuşsa `False` — çağıran çağrıyı yapmamalı."""
        if self._spent >= self._limit:
            return False
        self._spent += 1
        return True

    @property
    def spent(self) -> int:
        return self._spent

    @property
    def exhausted(self) -> bool:
        return self._spent >= self._limit


@dataclass(frozen=True)
class CandidateCollection:
    """Toplama sonucu: nihai aday listesi ve şeffaflık için `stats`.

    `stats`'taki kaynak sayaçları (`from_artist_catalog`, `from_saved`, `from_search`)
    yalnızca **birinci kademe** kabulü sayar (provider_track_id dedup'ından geçen
    adaylar); ikinci kademe sürüm dedup'ı (`_dedup_by_version`) bunlardan sonra çalışır
    ve sayaçlara dokunmaz (bkz. `collect` içindeki ilgili yorum). Bu yüzden kaynak
    sayılarının toplamı `len(tracks)`'ten büyük olabilir — aradaki fark, kaynaklar
    arası (ör. `from_search`'ten gelen bir sürümün `from_artist_catalog`'takiyle aynı
    `name_key`'e çökmesi) sürüm kopyalarının sayısıdır. Havuz boyutunu okuyan bir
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


def _dedup_by_version(tracks: list[ProviderTrack]) -> list[ProviderTrack]:
    """İkinci kademe tekilleştirme: aynı şarkının farklı sürümlerini `name_key`'e indirger.

    Birinci kademe (`provider_track_id`) yalnızca birebir aynı Spotify kaydını yakalar;
    remaster ile orijinal, ya da derleme albümündeki tekrar, farklı `provider_track_id`
    taşıdığından oradan kaçar (spec §5.4). Gruplama sırası önemsiz: kazanan her grupta
    `(rütbe, provider_track_id)` ile belirleniyor, dolayısıyla girdi sırasından bağımsız
    deterministik.
    """
    groups: dict[str, list[ProviderTrack]] = {}
    for track in tracks:
        artist_name = track.artist_names[0] if track.artist_names else ""
        groups.setdefault(name_key(artist_name, track.name), []).append(track)
    return [
        min(group, key=lambda t: (_version_rank(t.album_type), t.provider_id))
        for group in groups.values()
    ]


def _top_artist_ids(profile: UserProfile, limit: int) -> list[str]:
    """Affinity'si en yüksek sanatçılar. Beraberlikte id: determinizm zorunlu."""
    ranked = sorted(profile.artist_affinity.items(), key=lambda kv: (-kv[1], kv[0]))
    return [artist_id for artist_id, _ in ranked[:limit]]


def _search_genres(profile: UserProfile, intent: PromptIntent, limit: int) -> list[str]:
    """Arama için genre listesi: önce prompt'un tercihleri, sonra zevk vektörünün zirvesi.

    Prompt öncelikli çünkü kullanıcının açıkça yazdığı istek pasif profilden değerli
    (4A'nın `prompt_similarity` ağırlığını artırırken kullandığı gerekçenin aynısı).
    """
    genres = list(dict.fromkeys(intent.preferred_genres))
    if len(genres) < limit:
        ranked = sorted(profile.taste_vector.items(), key=lambda kv: (-kv[1], kv[0]))
        for tag, _ in ranked:
            if tag not in genres:
                genres.append(tag)
            if len(genres) >= limit:
                break
    return genres[:limit]


async def collect(
    catalog: CatalogReader,
    profile: UserProfile,
    intent: PromptIntent,
    *,
    budget: CallBudget,
) -> CandidateCollection:
    """Aday havuzunu toplar. **İstisna fırlatmaz**: kaynak hatası sayılır ve geçilir."""
    config = candidate_config()
    collected: dict[str, ProviderTrack] = {}
    stats: dict[str, int | bool] = {
        "from_artist_catalog": 0,
        "from_saved": 0,
        "from_search": 0,
        "source_errors": 0,
    }

    def add(tracks: list[ProviderTrack], counter: str) -> None:
        for track in tracks:
            if track.provider_id in collected:
                continue
            collected[track.provider_id] = track
            stats[counter] = int(stats[counter]) + 1

    # 1. Sanatçı kataloğu — deep cut'ların tek kaynağı.
    for artist_id in _top_artist_ids(profile, int(config["max_artists"])):
        if not budget.take():
            break
        try:
            albums = await catalog.get_artist_albums(artist_id)
        except SpotifyError as exc:
            logger.info("Sanatçı albümleri alınamadı: artist=%s hata=%s", artist_id, exc)
            stats["source_errors"] = int(stats["source_errors"]) + 1
            continue
        for album in _ordered_albums(albums)[: int(config["albums_per_artist"])]:
            if not budget.take():
                break
            try:
                add(await catalog.get_album_tracks(album), "from_artist_catalog")
            except SpotifyError as exc:
                logger.info("Albüm parçaları alınamadı: album=%s hata=%s", album.provider_id, exc)
                stats["source_errors"] = int(stats["source_errors"]) + 1

    # 2. Kayıtlı şarkılar — tanıdık taraf.
    if budget.take():
        try:
            add(await catalog.get_saved_tracks(), "from_saved")
        except SpotifyError as exc:
            logger.info("Kayıtlı şarkılar alınamadı: %s", exc)
            stats["source_errors"] = int(stats["source_errors"]) + 1

    # 3. Tag komşuluğu araması — yeni sanatçıya açılan tek kapı.
    for genre in _search_genres(profile, intent, int(config["search_genre_count"])):
        if not budget.take():
            break
        try:
            found = await catalog.search_tracks(
                CatalogQuery(genre=genre), int(config["search_limit"])
            )
        except SpotifyError as exc:
            logger.info("Genre araması başarısız: genre=%s hata=%s", genre, exc)
            stats["source_errors"] = int(stats["source_errors"]) + 1
            continue
        add(found, "from_search")

    stats["spotify_calls"] = budget.spent
    stats["budget_exhausted"] = budget.exhausted

    # İkinci kademe dedup sayaçlara dokunmuyor: stats "kaynaktan kabul edilen" adedini
    # tutuyor, bir adayın daha iyi sürümle değişmesi kaynağın verimini değiştirmiyor.
    # Sıralama determinizm için: dict/dict-grup sırası kaynak sırasını yansıtıyor ama
    # açık sıralama, ileride kaynak sırası değişse de çıktıyı öngörülebilir tutar.
    tracks = sorted(_dedup_by_version(list(collected.values())), key=lambda t: t.provider_id)
    return CandidateCollection(tracks=tracks, stats=stats)
