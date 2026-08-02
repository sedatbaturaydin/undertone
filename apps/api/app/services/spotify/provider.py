"""Spotify yanıtlarını nötr müzik modellerine çeviren adaptör.

Yalnızca izin verilen endpoint'leri kullanır: top items ve recently played. Audio
Features, Audio Analysis, Recommendations ve Related Artists'a dokunulmaz
(docs/TECH_STACK.md §15.21).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange
from app.services.spotify.client import SpotifyClient


class SpotifyMusicProvider:
    def __init__(
        self,
        access_token: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = SpotifyClient(access_token, prefer_ipv4=prefer_ipv4, transport=transport)

    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]:
        payload = await self._client.get_json(
            "/v1/me/top/tracks", {"time_range": time_range.value, "limit": limit}
        )
        return [_to_track(item) for item in payload.get("items") or []]

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]:
        payload = await self._client.get_json(
            "/v1/me/top/artists", {"time_range": time_range.value, "limit": limit}
        )
        return [_to_artist(item) for item in payload.get("items") or []]

    async def get_recently_played(self, limit: int) -> list[PlayEvent]:
        payload = await self._client.get_json("/v1/me/player/recently-played", {"limit": limit})
        events: list[PlayEvent] = []
        for item in payload.get("items") or []:
            track = item.get("track")
            # Spotify nadiren track'i null olan kayıt döndürüyor (kaldırılmış parçalar);
            # tüm senkronu düşürmektense o kaydı atla.
            if not track:
                continue
            events.append(
                PlayEvent(track=_to_track(track), played_at=_parse_played_at(item["played_at"]))
            )
        return events


def _to_track(item: dict[str, Any]) -> ProviderTrack:
    artists = item.get("artists") or []
    album = item.get("album") or {}
    external_ids = item.get("external_ids") or {}
    return ProviderTrack(
        provider_id=item["id"],
        name=item["name"],
        artist_names=[a["name"] for a in artists],
        artist_provider_ids=[a["id"] for a in artists],
        album_name=album.get("name"),
        isrc=external_ids.get("isrc"),
        duration_ms=item.get("duration_ms"),
        popularity=item.get("popularity"),
    )


def _to_artist(item: dict[str, Any]) -> ProviderArtist:
    images = item.get("images") or []
    return ProviderArtist(
        provider_id=item["id"],
        name=item["name"],
        genres=item.get("genres") or [],
        popularity=item.get("popularity"),
        # Spotify görselleri en büyükten sıralıyor; listede avatar olarak
        # gösterileceği için en küçüğü alınıyor.
        image_url=images[-1]["url"] if images else None,
    )


def _parse_played_at(raw: str) -> datetime:
    # Spotify 'Z' son ekiyle ISO 8601 döndürüyor; fromisoformat Python 3.11'den beri
    # bunu doğrudan çözüyor.
    return datetime.fromisoformat(raw)
