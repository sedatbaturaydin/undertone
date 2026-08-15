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
from dataclasses import replace

import httpx

from app.services.catalog.models import CatalogQuery
from app.services.music.models import ProviderAlbum, ProviderTrack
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

# `include_groups`: compilation ve appears_on hariç. Compilation'lar aynı kaydın
# tekrarı, appears_on ise sanatçının kendi işi değil; ikisi de aday havuzunu
# sulandırırdı (spec §5.4).
ALBUM_INCLUDE_GROUPS = "album,single"

# Spotify'ın sayfa üst sınırı; sayfalama yapılmıyor çünkü aday havuzu için ilk sayfa
# fazlasıyla yeterli ve her ek sayfa ağ bütçesinden yiyor.
PAGE_LIMIT = 50

# Şubat 2026 API'sinde `search` ve `artists/{id}/albums` uçlarının limit tavanı 10:
# canlı ölçüm (2026-08-15) limit=11'de bile 400 "Invalid limit" döndürdü; `me/tracks`
# hâlâ 50 kabul ediyor (uç bazında farklı tavanlar). Üstünü istemek kaynağın tamamını
# SESSİZCE öldürüyordu — aday havuzu haftalarca yalnızca kayıtlı şarkılara düşmüştü.
SEARCH_LIMIT_CEILING = 10
ALBUM_LIST_LIMIT = 10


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
    if query.genre:
        # Spotify `genre:` filtresi ontology etiketimizi değil kendi sözlüğünü
        # kullanıyor; alt çizgiler boşluğa çevriliyor ("indie_folk" → "indie folk").
        parts.append(f'genre:"{_sanitize(query.genre).replace("_", " ")}"')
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

    async def search_tracks(
        self, query: CatalogQuery, limit: int, *, offset: int = 0
    ) -> list[ProviderTrack]:
        q = build_query(query)
        if not q:
            return []
        # `offset`: limit tavanı 10'a inince (Şubat 2026) prompt kaynağı tek sayfaya
        # sıkıştı; aday üretimi genre başına birden çok sayfa istiyor (canlı ölçüm
        # 2026-08-15: offset parametresi yeni API'de geçerli).
        params: dict[str, str | int] = {
            "q": q, "type": "track", "limit": min(limit, SEARCH_LIMIT_CEILING),
        }
        if offset:
            params["offset"] = offset
        payload = await self._client.get_json("/v1/search", params)
        items = (payload.get("tracks") or {}).get("items") or []
        return [to_track(item) for item in items if item]

    async def get_artist_albums(
        self, artist_id: str, *, limit: int = ALBUM_LIST_LIMIT
    ) -> list[ProviderAlbum]:
        """Sanatçının albüm ve single'ları.

        `artists/{id}/top-tracks` Şubat 2026'da kaldırıldığından (403) sanatçı
        kataloğuna tek yol bu iki adımlı yol.
        """
        payload = await self._client.get_json(
            f"/v1/artists/{artist_id}/albums",
            {"include_groups": ALBUM_INCLUDE_GROUPS, "limit": min(limit, ALBUM_LIST_LIMIT)},
        )
        items = payload.get("items") or []
        return [
            ProviderAlbum(
                provider_id=item["id"],
                name=item["name"],
                album_type=item.get("album_type"),
                release_date=item.get("release_date"),
            )
            for item in items
            if item and item.get("id")
        ]

    async def get_album_tracks(self, album: ProviderAlbum) -> list[ProviderTrack]:
        """Albümün parçaları.

        Yanıt **sadeleştirilmiş** track nesnesi: `album` ve `external_ids` alanları yok,
        yani ISRC de yok. Albüm bağlamı bu yüzden dışarıdan dolduruluyor — parça düzeyi
        semantik katman albüm adına bakıyor (`Live at ...`, `MTV Unplugged`).
        """
        payload = await self._client.get_json(
            f"/v1/albums/{album.provider_id}/tracks", {"limit": PAGE_LIMIT}
        )
        items = payload.get("items") or []
        tracks: list[ProviderTrack] = []
        for item in items:
            if not item or not item.get("id"):
                continue
            base = to_track(item)
            tracks.append(
                replace(
                    base,
                    album_name=album.name,
                    album_type=album.album_type,
                    release_date=album.release_date,
                )
            )
        return tracks

    async def get_saved_tracks(self, limit: int = PAGE_LIMIT) -> list[ProviderTrack]:
        """Kullanıcının kayıtlı şarkıları. Yanıt `{items: [{track: {...}}]}` sarmalında.

        `id` kontrolü kardeşlerindekiyle aynı sebeple burada da zorunlu: Liked Songs
        yerel dosyaları da taşıyor ve onlar `"id": null` ile geliyor. `to_track` bunu
        `None` bırakıyor, aşağı akışta ise id bir `str` gibi kullanılıyor.
        """
        payload = await self._client.get_json("/v1/me/tracks", {"limit": limit})
        items = payload.get("items") or []
        return [
            to_track(i["track"])
            for i in items
            if i and i.get("track") and i["track"].get("id")
        ]
