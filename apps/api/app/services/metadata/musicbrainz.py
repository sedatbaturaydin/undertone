"""MusicBrainz kimlik sağlayıcısı — sanatçı adı → kanonik MBID.

**Yalnızca core veri kullanılıyor.** MusicBrainz'in tag ve genre alanları
"supplementary data" sayılıp CC-BY-NC-SA 3.0 ile lisanslı, yani ticari kullanıma kapalı;
core veri (MBID, ad, arama skoru) ise CC0. Bu yüzden `inc=tags` / `inc=genres` **hiç
istenmiyor** — semantik etiketler Wikidata'dan geliyor (spec §3.1).

Rate limit IP başına 1 istek/sn ve tanımlı bir User-Agent zorunlu; tanımsız istemciler
kısıtlı sınıfa düşürülüyor.
"""

from __future__ import annotations

import logging

from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.http import build_client, get_json
from app.services.metadata.models import MatchMethod, ResolvedArtist
from app.services.metadata.ratelimit import TokenBucket

logger = logging.getLogger(__name__)

SEARCH_ENDPOINT = "https://musicbrainz.org/ws/2/artist"

# `MVP §8.4`'ün parça için tanımladığı öncelik sırasının sanatçı düzeyi karşılığı.
EXACT_SCORE = 100
SCORED_THRESHOLD = 90

EXACT_CONFIDENCE = 0.95
SCORED_CONFIDENCE = 0.85

# limit=2: aynı ada birden çok sanatçı da 100 alabiliyor. İkinci adayı görmeden "tek
# aday" diyemeyiz, o yüzden bir fazlası isteniyor.
SEARCH_LIMIT = 2

USER_AGENT_TEMPLATE = "undertone/0.1 ( {contact} )"


class MusicBrainzIdentityProvider:
    def __init__(
        self,
        contact_email: str,
        *,
        bucket: TokenBucket,
        prefer_ipv4: bool = False,
        transport=None,
    ) -> None:
        self._headers = {"User-Agent": USER_AGENT_TEMPLATE.format(contact=contact_email)}
        self._bucket = bucket
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _client_factory(self):
        return lambda: build_client(
            prefer_ipv4=self._prefer_ipv4,
            transport=self._transport,
            headers=self._headers,
        )

    async def resolve_artist(self, name: str) -> ResolvedArtist:
        # Lucene sorgusunda tırnak sözdizimini bozar.
        escaped = name.replace("\\", "\\\\").replace('"', '\\"')
        params: dict[str, str | int] = {
            "query": f'artist:"{escaped}"',
            "limit": SEARCH_LIMIT,
            "fmt": "json",
        }

        await self._bucket.acquire()
        try:
            payload = await get_json(self._client_factory(), SEARCH_ENDPOINT, params=params)
        except MetadataUnavailable:
            # 503 sınıra fazla yaklaştığımızın sinyali; bir sonraki tur daha yavaş olsun.
            self._bucket.slow_down()
            raise

        if payload is None:
            return _no_match(name)
        if not isinstance(payload, dict):
            raise MetadataUnavailable("MusicBrainz beklenmeyen yanıt şekli döndürdü")

        artists = payload.get("artists") or []
        if not artists:
            return _no_match(name)

        best = artists[0]
        mbid = best.get("id")
        score = int(best.get("score") or 0)
        if not mbid or score < SCORED_THRESHOLD:
            return _no_match(name)

        second_is_also_perfect = (
            len(artists) > 1 and int(artists[1].get("score") or 0) >= EXACT_SCORE
        )
        if score >= EXACT_SCORE and not second_is_also_perfect:
            method, confidence = MatchMethod.exact, EXACT_CONFIDENCE
        else:
            method, confidence = MatchMethod.scored, SCORED_CONFIDENCE

        return ResolvedArtist(
            mbid=mbid,
            name=best.get("name") or name,
            match_method=method,
            confidence=confidence,
        )


def _no_match(name: str) -> ResolvedArtist:
    """Aranan ad korunuyor: negatif cache satırı hangi adla arandığını saklıyor."""
    return ResolvedArtist(mbid=None, name=name, match_method=MatchMethod.none, confidence=0.0)
