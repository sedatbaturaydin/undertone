"""Spotify yanıtlarının nötr modellere normalize edilmesi.

Öneri motoru Spotify şekillerini hiç görmemeli (TECH_STACK §15.23); bu sınırın doğru
çalıştığı burada sabitleniyor. ISRC özellikle test ediliyor: 2C'nin MusicBrainz çağrı
hacmini düşüren kimlik önceliği ona dayanıyor.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from app.services.music.models import TimeRange
from app.services.spotify.errors import SpotifyUnavailable
from app.services.spotify.provider import SpotifyMusicProvider

TRACK_JSON = {
    "id": "track-1",
    "name": "Motion Sickness",
    "artists": [{"id": "artist-1", "name": "Phoebe Bridgers"}],
    "album": {"name": "Stranger in the Alps"},
    "duration_ms": 240000,
    "popularity": 71,
    "external_ids": {"isrc": "USQX91702183"},
}

ARTIST_JSON = {
    "id": "artist-1",
    "name": "Phoebe Bridgers",
    "genres": ["indie folk", "slowcore"],
    "popularity": 74,
    "images": [
        {"url": "https://img/big.jpg", "height": 640, "width": 640},
        {"url": "https://img/small.jpg", "height": 160, "width": 160},
    ],
}


def make_provider(handler) -> SpotifyMusicProvider:
    return SpotifyMusicProvider("BQA-access", transport=httpx.MockTransport(handler))


async def test_top_tracks_are_normalized() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["time_range"] = request.url.params["time_range"]
        captured["limit"] = request.url.params["limit"]
        return httpx.Response(200, json={"items": [TRACK_JSON]})

    tracks = await make_provider(handler).get_top_tracks(TimeRange.short_term, limit=50)

    assert captured["path"] == "/v1/me/top/tracks"
    assert captured["time_range"] == "short_term"
    assert captured["limit"] == "50"
    assert len(tracks) == 1
    track = tracks[0]
    assert track.provider_id == "track-1"
    assert track.name == "Motion Sickness"
    assert track.artist_names == ["Phoebe Bridgers"]
    assert track.artist_provider_ids == ["artist-1"]
    assert track.album_name == "Stranger in the Alps"
    assert track.isrc == "USQX91702183"
    assert track.duration_ms == 240000
    assert track.popularity == 71


async def test_track_with_multiple_artists() -> None:
    payload = TRACK_JSON | {
        "artists": [
            {"id": "artist-1", "name": "Phoebe Bridgers"},
            {"id": "artist-2", "name": "Conor Oberst"},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [payload]})

    tracks = await make_provider(handler).get_top_tracks(TimeRange.medium_term, limit=50)

    assert tracks[0].artist_names == ["Phoebe Bridgers", "Conor Oberst"]
    assert tracks[0].artist_provider_ids == ["artist-1", "artist-2"]


async def test_track_missing_optional_fields() -> None:
    """Spotify album, ISRC ve popularity'yi her zaman vermiyor; çökmemeli."""
    payload = {"id": "track-2", "name": "İsimsiz", "artists": []}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [payload]})

    tracks = await make_provider(handler).get_top_tracks(TimeRange.long_term, limit=50)

    assert tracks[0].album_name is None
    assert tracks[0].isrc is None
    assert tracks[0].duration_ms is None
    assert tracks[0].popularity is None
    assert tracks[0].artist_names == []


async def test_top_artists_are_normalized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/me/top/artists"
        return httpx.Response(200, json={"items": [ARTIST_JSON]})

    artists = await make_provider(handler).get_top_artists(TimeRange.medium_term, limit=50)

    assert artists[0].provider_id == "artist-1"
    assert artists[0].name == "Phoebe Bridgers"
    assert artists[0].genres == ["indie folk", "slowcore"]
    assert artists[0].popularity == 74
    # Liste avatarı için en küçük görsel seçiliyor; Spotify en büyükten sıralar.
    assert artists[0].image_url == "https://img/small.jpg"


async def test_artist_without_images() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [{"id": "a", "name": "X", "images": []}]})

    artists = await make_provider(handler).get_top_artists(TimeRange.short_term, limit=50)

    assert artists[0].image_url is None
    assert artists[0].genres == []


async def test_recently_played_is_normalized() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/me/player/recently-played"
        return httpx.Response(
            200,
            json={"items": [{"track": TRACK_JSON, "played_at": "2026-08-02T14:30:00.123Z"}]},
        )

    events = await make_provider(handler).get_recently_played(limit=50)

    assert len(events) == 1
    assert events[0].track.provider_id == "track-1"
    assert events[0].played_at == datetime(2026, 8, 2, 14, 30, 0, 123000, tzinfo=UTC)


async def test_recently_played_skips_items_without_track() -> None:
    """Spotify nadiren track'i null olan kayıt döndürebiliyor; atlanmalı, çökülmemeli."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [
                    {"track": None, "played_at": "2026-08-02T14:30:00Z"},
                    {"track": TRACK_JSON, "played_at": "2026-08-02T15:00:00Z"},
                ]
            },
        )

    events = await make_provider(handler).get_recently_played(limit=50)

    assert len(events) == 1


async def test_empty_items_returns_empty_list() -> None:
    """Yeni Spotify hesabında top listeler boş gelir; hata değil."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": []})

    assert await make_provider(handler).get_top_tracks(TimeRange.short_term, limit=50) == []


async def test_error_status_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={})

    with pytest.raises(SpotifyUnavailable):
        await make_provider(handler).get_top_artists(TimeRange.short_term, limit=50)


async def test_retries_once_on_rate_limit() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"items": [ARTIST_JSON]})

    artists = await make_provider(handler).get_top_artists(TimeRange.short_term, limit=50)

    assert len(artists) == 1
    assert len(calls) == 2


def test_provider_satisfies_protocol() -> None:
    """Yapısal uyum: sync.py yalnızca MusicProvider'ı görüyor, somut sınıfı değil."""
    from app.services.music.protocols import MusicProvider

    provider: MusicProvider = SpotifyMusicProvider("token")
    assert provider is not None
