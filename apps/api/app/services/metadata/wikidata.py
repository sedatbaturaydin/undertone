"""Wikidata genre sağlayıcısı — sanatçı MBID'sinden genre etiketlerine.

Wikidata'daki tüm yapısal veri **CC0**: ticari kısıt yok, atıf zorunluluğu yok, saklama
tavanı yok. Sanatçı öğeleri MusicBrainz artist id'sini `P434` ile taşıyor, bu da
MusicBrainz kimliğini doğrudan anahtar olarak kullanmamızı sağlıyor — ek bir eşleştirme
adımı gerekmiyor.

Sorgu **batch**: `VALUES` bloğuyla bir turda 25 sanatçı sorulabiliyor, yani 25 istek
yerine 1. `DESIGN_NOTES §2.1`'in latency bütçesi büyük ölçüde buna dayanıyor.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.http import build_client, get_json

logger = logging.getLogger(__name__)

SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"

DEFAULT_BATCH_SIZE = 25

USER_AGENT = "undertone/0.1 ( https://github.com/undertone )"

# P434 = MusicBrainz artist ID, P136 = genre. Etiket servisi İngilizce döndürüyor;
# eşleme tablosu da İngilizce anahtarlarla tutuluyor.
_QUERY_TEMPLATE = """SELECT ?mbid ?genreLabel WHERE {{
  VALUES ?mbid {{ {values} }}
  ?artist wdt:P434 ?mbid ; wdt:P136 ?genre .
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en" }}
}}"""


class WikidataGenreProvider:
    def __init__(
        self,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        prefer_ipv4: bool = False,
        transport=None,
    ) -> None:
        self._batch_size = max(1, batch_size)
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport
        self._headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/sparql-results+json",
        }

    def _client_factory(self):
        return lambda: build_client(
            prefer_ipv4=self._prefer_ipv4,
            transport=self._transport,
            headers=self._headers,
        )

    async def get_genres(self, mbids: list[str]) -> dict[str, list[str]]:
        # Sıra korunarak tekilleştirme: aynı sanatçı iki snapshot'tan da gelebiliyor.
        unique = list(dict.fromkeys(m for m in mbids if m))
        if not unique:
            return {}

        result: dict[str, list[str]] = {}
        for start in range(0, len(unique), self._batch_size):
            batch = unique[start : start + self._batch_size]
            result.update(await self._fetch_batch(batch))
        return result

    async def _fetch_batch(self, mbids: list[str]) -> dict[str, list[str]]:
        values = " ".join(f'"{m}"' for m in mbids)
        params: dict[str, str | int] = {"query": _QUERY_TEMPLATE.format(values=values)}

        payload = await get_json(self._client_factory(), SPARQL_ENDPOINT, params=params)
        if payload is None:
            # 404 SPARQL uçlarında beklenmez; veri yok olarak ele alınır.
            return {}
        if not isinstance(payload, dict):
            raise MetadataUnavailable("Wikidata beklenmeyen yanıt şekli döndürdü")

        try:
            bindings = payload["results"]["bindings"]
        except (KeyError, TypeError) as exc:
            raise MetadataUnavailable("Wikidata yanıtı SPARQL sonucu değil") from exc

        grouped: dict[str, list[str]] = {}
        for row in bindings:
            mbid = (row.get("mbid") or {}).get("value")
            genre = (row.get("genreLabel") or {}).get("value")
            if not mbid or not genre:
                continue
            genres = grouped.setdefault(mbid, [])
            # Aynı genre birden çok ifadeyle gelebiliyor; ham liste de temiz kalsın.
            if genre not in genres:
                genres.append(genre)
        return grouped


# P1902 = Spotify artist ID. Doğrudan ID eşleşmesi ad aramasının belirsizliğini taşımıyor;
# spec 2026-08-15 §4.1. OPTIONAL bloklar kasıtlı: MBID'siz/genre'sız öğe de dönsün ki
# çağıran "eşleşti ama eksik" ile "hiç eşleşmedi"yi ayırt edebilsin.
_LOOKUP_TEMPLATE = """SELECT ?sid ?artist ?mbid ?genreLabel WHERE {{
  VALUES ?sid {{ {values} }}
  ?artist wdt:P1902 ?sid .
  OPTIONAL {{ ?artist wdt:P434 ?mbid }}
  OPTIONAL {{ ?artist wdt:P136 ?genre }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en" }}
}}"""

# Süpürme dilimi: üç özelliği birden taşıyanlar (spec §4.6). Ad, identity satırının
# name_at_lookup kolonu için gerekiyor — lookup'ta gerekmiyor çünkü orada ad ref'te var.
_SWEEP_TEMPLATE = """SELECT ?sid ?artist ?artistLabel ?mbid ?genreLabel WHERE {{
  ?artist wdt:P1902 ?sid ; wdt:P434 ?mbid ; wdt:P136 ?genre .
  FILTER(STRSTARTS(STR(?sid), "{prefix}"))
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en" }}
}}"""


@dataclass(frozen=True)
class SpotifyLookupResult:
    """P1902 eşleşmesinin sonucu. `mbid is None` = öğe var ama MusicBrainz bağı yok."""

    mbid: str | None
    genres: list[str]


@dataclass(frozen=True)
class SweepRow:
    """Süpürme diliminden bir sanatçı; üç özellik de dolu gelir (sorgu şart koşuyor)."""

    spotify_id: str
    name: str
    mbid: str
    genres: list[str]


def _value(row: dict, key: str) -> str | None:
    return (row.get(key) or {}).get("value")


def _valid_mbid(value: str | None) -> str | None:
    """UUID olmayan P434 değerini eler.

    P434 kullanıcı-düzenlemeli ve her zaman geçerli MBID değil; canlı süpürmede
    (2026-08-15) bozuk bir değer yazım katmanını (`save_identity` → `uuid.UUID`)
    patlattı. Geçersiz MBID veri yokluğu sayılır — kimlik MB fallback'ine kalır.
    """
    if not value:
        return None
    try:
        uuid.UUID(value)
    except ValueError:
        return None
    return value


class WikidataSpotifyProvider:
    """Spotify artist ID → Wikidata öğesi (MBID + genre).

    `WikidataGenreProvider` ile aynı HTTP altyapısı; fark anahtar (P1902) ve
    süpürme sorgusu.
    """

    def __init__(
        self,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        prefer_ipv4: bool = False,
        transport=None,
    ) -> None:
        self._batch_size = max(1, batch_size)
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport
        self._headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/sparql-results+json",
        }

    def _client_factory(self):
        return lambda: build_client(
            prefer_ipv4=self._prefer_ipv4,
            transport=self._transport,
            headers=self._headers,
        )

    async def _bindings(self, query: str) -> list[dict]:
        payload = await get_json(
            self._client_factory(), SPARQL_ENDPOINT, params={"query": query}
        )
        if payload is None:
            return []
        if not isinstance(payload, dict):
            raise MetadataUnavailable("Wikidata beklenmeyen yanıt şekli döndürdü")
        try:
            return payload["results"]["bindings"]
        except (KeyError, TypeError) as exc:
            raise MetadataUnavailable("Wikidata yanıtı SPARQL sonucu değil") from exc

    async def lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]:
        unique = list(dict.fromkeys(s for s in spotify_ids if s))
        if not unique:
            return {}
        result: dict[str, SpotifyLookupResult] = {}
        for start in range(0, len(unique), self._batch_size):
            batch = unique[start : start + self._batch_size]
            result.update(await self._fetch_lookup(batch))
        return result

    async def _fetch_lookup(self, spotify_ids: list[str]) -> dict[str, SpotifyLookupResult]:
        values = " ".join(f'"{s}"' for s in spotify_ids)
        bindings = await self._bindings(_LOOKUP_TEMPLATE.format(values=values))

        # (sid, öğe) başına topla: aynı ID birden çok öğeye eşlenmiş olabilir.
        per_entity: dict[tuple[str, str], SpotifyLookupResult] = {}
        for row in bindings:
            sid, qid = _value(row, "sid"), _value(row, "artist")
            if not sid or not qid:
                continue
            entry = per_entity.get((sid, qid)) or SpotifyLookupResult(mbid=None, genres=[])
            mbid = _valid_mbid(_value(row, "mbid")) or entry.mbid
            genre = _value(row, "genreLabel")
            genres = entry.genres
            if genre and genre not in genres:
                genres = [*genres, genre]
            per_entity[(sid, qid)] = SpotifyLookupResult(mbid=mbid, genres=genres)

        # Kazanan: MBID taşıyan öğe; ikisi de taşıyorsa sözlükbilimsel olarak önce gelen QID
        # (amaç numerik küçüklük değil, girdi sırasından bağımsız DETERMİNİZM).
        result: dict[str, SpotifyLookupResult] = {}
        for (sid, _qid), entry in sorted(per_entity.items()):
            current = result.get(sid)
            if current is None or (current.mbid is None and entry.mbid is not None):
                result[sid] = entry
        return result

    async def sweep_slice(self, prefix: str) -> list[SweepRow]:
        bindings = await self._bindings(_SWEEP_TEMPLATE.format(prefix=prefix))

        grouped: dict[tuple[str, str], dict] = {}
        for row in bindings:
            sid, qid = _value(row, "sid"), _value(row, "artist")
            mbid = _valid_mbid(_value(row, "mbid"))
            if not sid or not qid or not mbid:
                continue
            entry = grouped.setdefault(
                (sid, qid), {"name": _value(row, "artistLabel"), "mbid": mbid, "genres": []}
            )
            genre = _value(row, "genreLabel")
            if genre and genre not in entry["genres"]:
                entry["genres"].append(genre)

        # Lookup'la aynı kazanan kuralı; adsız satır yazılamaz (identity name istiyor).
        winners: dict[str, dict] = {}
        for (sid, _qid), entry in sorted(grouped.items()):
            if sid not in winners:
                winners[sid] = entry
        return [
            SweepRow(spotify_id=sid, name=e["name"], mbid=e["mbid"], genres=e["genres"])
            for sid, e in winners.items()
            if e["name"]
        ]
