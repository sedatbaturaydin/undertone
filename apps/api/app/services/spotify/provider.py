"""Spotify yanıtlarını nötr müzik modellerine çeviren adaptör.

Yalnızca izin verilen endpoint'leri kullanır: top items ve recently played. Audio
Features, Audio Analysis, Recommendations ve Related Artists'a dokunulmaz
(docs/TECH_STACK.md §15.21).

Normalizasyon `normalize.py`'de duruyor: katalog adaptörü (`catalog.py`) aynı track
şeklini alıyor ve kopyalanırsa ikisi ayrışır.
"""

from __future__ import annotations

import httpx

from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange
from app.services.spotify.client import SpotifyClient
from app.services.spotify.normalize import parse_played_at, to_artist, to_track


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
        return [to_track(item) for item in payload.get("items") or []]

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]:
        payload = await self._client.get_json(
            "/v1/me/top/artists", {"time_range": time_range.value, "limit": limit}
        )
        return [to_artist(item) for item in payload.get("items") or []]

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
                PlayEvent(track=to_track(track), played_at=parse_played_at(item["played_at"]))
            )
        return events
