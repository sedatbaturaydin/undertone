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
