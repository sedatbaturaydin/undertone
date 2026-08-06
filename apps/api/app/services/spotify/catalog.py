"""Spotify katalog okuması.

Yalnızca izin verilen iki uç: `GET /v1/tracks` ve `GET /v1/search`. Audio Features,
Audio Analysis, Recommendations ve Related Artists'a dokunulmuyor
(docs/TECH_STACK.md §15.21).

`market` parametresi **geçilmiyor**: kullanıcı access token'ı varken Spotify bölge
filtresini hesaptan uyguluyor, yani parametre `streaming_connections`'a ülke kolonu
eklemeyi gerektirir ve karşılığında bir şey vermez.
"""

from __future__ import annotations

import asyncio

import httpx

from app.services.catalog.models import CatalogQuery
from app.services.music.models import ProviderTrack
from app.services.spotify.client import SpotifyClient
from app.services.spotify.normalize import to_track

# Toplu `GET /v1/tracks?ids=` Şubat 2026 migrasyonunda **kaldırıldı** ve 403 döndürüyor;
# Spotify'ın önerdiği karşılığı parça başına `GET /v1/tracks/{id}`. Yani "50 parça = 1
# çağrı" artık geçerli değil, N parça = N çağrı. Küçük bir eşzamanlı havuzla yapılıyor.
# Kaynak: developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide
TRACK_FETCH_CONCURRENCY = 5

# Aday sayısı sabiti burada **yok**: `limit` çağrıdan geliyor ve kaç aday
# değerlendirileceğine karar veren yer puanlamayı yapan çözümleyici
# (`catalog/resolver.py`'nin `SEARCH_CANDIDATES`'ı). İki yerde sabit tutmak birinin ölü
# kalmasıyla sonuçlanırdı.


def _sanitize(value: str) -> str:
    """Alan filtresi değerini temizler.

    Spotify'ın `field:"value"` sözdiziminde tırnak kaçırma yolu yok; değerdeki çift
    tırnak sorguyu erken kapatıp aramayı bozuyor.
    """
    return value.replace('"', "").strip()


def build_query(query: CatalogQuery) -> str:
    """Nötr sorguyu Spotify arama sözdizimine çevirir. Kriter yoksa boş dize."""
    if query.isrc:
        # ISRC'nin kendisi tekil kimlik; alan filtresi tırnak istemiyor.
        return f"isrc:{_sanitize(query.isrc).upper()}"

    parts: list[str] = []
    if query.track_name:
        parts.append(f'track:"{_sanitize(query.track_name)}"')
    if query.artist_name:
        parts.append(f'artist:"{_sanitize(query.artist_name)}"')
    return " ".join(parts)


class SpotifyCatalogProvider:
    def __init__(
        self,
        access_token: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = SpotifyClient(access_token, prefer_ipv4=prefer_ipv4, transport=transport)

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        if not provider_ids:
            return {}

        semaphore = asyncio.Semaphore(TRACK_FETCH_CONCURRENCY)

        async def fetch(provider_id: str) -> ProviderTrack | None:
            async with semaphore:
                # 404 = katalogda yok (parça kaldırılmış); tüm çağrıyı düşürmemeli.
                payload = await self._client.get_json_optional(f"/v1/tracks/{provider_id}", {})
            return to_track(payload) if payload else None

        fetched = await asyncio.gather(*(fetch(i) for i in provider_ids))
        return {t.provider_id: t for t in fetched if t is not None}

    async def search_tracks(self, query: CatalogQuery, limit: int) -> list[ProviderTrack]:
        q = build_query(query)
        if not q:
            return []
        payload = await self._client.get_json(
            "/v1/search", {"q": q, "type": "track", "limit": limit}
        )
        items = (payload.get("tracks") or {}).get("items") or []
        return [to_track(item) for item in items if item]
