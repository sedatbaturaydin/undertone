"""Spotify katalog okumasının nötr modellere çevrilmesi ve sorgu kurulumu.

`market` parametresinin **geçilmediği** burada sabitleniyor: kullanıcı access token'ı
varken Spotify bölge filtresini hesaptan uyguluyor, parametre `streaming_connections`'a
ülke kolonu eklemeyi gerektirirdi (spec §2).
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.services.catalog.models import CatalogQuery
from app.services.music.models import ProviderAlbum
from app.services.spotify.catalog import SpotifyCatalogProvider, build_query
from app.services.spotify.errors import SpotifyForbidden, SpotifyUnavailable

TRACK_JSON = {
    "id": "track-1",
    "name": "Motion Sickness",
    "artists": [{"id": "artist-1", "name": "Phoebe Bridgers"}],
    "album": {"name": "Stranger in the Alps"},
    "duration_ms": 240000,
    "popularity": 71,
    "external_ids": {"isrc": "USQX91702183"},
}


def make_provider(handler) -> SpotifyCatalogProvider:
    return SpotifyCatalogProvider("BQA-access", transport=httpx.MockTransport(handler))


async def test_get_tracks_uses_single_track_endpoint() -> None:
    """Toplu `GET /v1/tracks?ids=` Şubat 2026'da kaldırıldı ve 403 veriyor.

    Canlı denemede doğrulandı: `?ids=` → 403, `/v1/tracks/{id}` → 200. Bu test o
    sözleşmeyi sabitliyor; `?ids=`e dönüş sessizce üretimde patlardı.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/tracks/track-1"
        assert "ids" not in request.url.params
        assert "market" not in request.url.params
        return httpx.Response(200, json=TRACK_JSON)

    result = await make_provider(handler).get_tracks(["track-1"])

    assert set(result) == {"track-1"}
    assert result["track-1"].isrc == "USQX91702183"
    assert result["track-1"].artist_names == ["Phoebe Bridgers"]


async def test_get_tracks_skips_not_found() -> None:
    """404 = katalogda yok (parça kaldırılmış); diğer parçaları düşürmemeli."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/missing"):
            return httpx.Response(404, json={"error": {"status": 404}})
        return httpx.Response(200, json=TRACK_JSON)

    result = await make_provider(handler).get_tracks(["missing", "track-1"])

    assert set(result) == {"track-1"}


async def test_get_tracks_makes_one_call_per_id() -> None:
    """Toplu uç kalktığı için N parça = N çağrı; maliyet modeli değişti."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        track_id = request.url.path.rsplit("/", 1)[-1]
        seen.append(track_id)
        return httpx.Response(200, json={**TRACK_JSON, "id": track_id})

    ids = [f"track-{i}" for i in range(120)]
    result = await make_provider(handler).get_tracks(ids)

    assert sorted(seen) == sorted(ids)
    assert len(result) == 120


async def test_get_tracks_with_empty_input_makes_no_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("boş girdide ağa çıkılmamalı")

    assert await make_provider(handler).get_tracks([]) == {}


async def test_search_by_isrc_builds_isrc_query() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/search"
        assert request.url.params["q"] == "isrc:USQX91702183"
        assert request.url.params["type"] == "track"
        assert request.url.params["limit"] == "1"
        return httpx.Response(200, json={"tracks": {"items": [TRACK_JSON]}})

    result = await make_provider(handler).search_tracks(CatalogQuery(isrc="USQX91702183"), limit=1)

    assert [t.provider_id for t in result] == ["track-1"]


async def test_search_by_name_builds_field_filtered_query() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["q"] == 'track:"Motion Sickness" artist:"Phoebe Bridgers"'
        return httpx.Response(200, json={"tracks": {"items": [TRACK_JSON]}})

    await make_provider(handler).search_tracks(
        CatalogQuery(track_name="Motion Sickness", artist_name="Phoebe Bridgers"), limit=5
    )


async def test_search_strips_quotes_from_values() -> None:
    """Spotify alan filtresinde tırnak kaçırma yolu yok; değerdeki tırnak sorguyu bozar."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["q"] == 'track:"Say Yes" artist:"Elliott Smith"'
        return httpx.Response(200, json={"tracks": {"items": []}})

    await make_provider(handler).search_tracks(
        CatalogQuery(track_name='Say "Yes"', artist_name="Elliott Smith"), limit=5
    )


async def test_search_returns_empty_list_when_no_items() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"tracks": {"items": []}})

    assert await make_provider(handler).search_tracks(CatalogQuery(isrc="X"), limit=1) == []


async def test_search_without_criteria_makes_no_call() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("kriter yoksa ağa çıkılmamalı")

    assert await make_provider(handler).search_tracks(CatalogQuery(), limit=5) == []


async def test_non_200_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    with pytest.raises(SpotifyUnavailable):
        await make_provider(handler).get_tracks(["track-1"])


async def test_forbidden_on_track_read_raises_forbidden() -> None:
    """403 sessizce yutulmamalı: kaldırılmış bir uca gidildiğinin tek sinyali bu.

    `SpotifyForbidden`, `SpotifyUnavailable`'ın alt tipi: özel ele almayan çağıranlar
    yine 502 yoluna düşer, ele alanlar kalıcı reddi ayırt eder.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"status": 403, "message": "Forbidden"}})

    with pytest.raises(SpotifyForbidden):
        await make_provider(handler).get_tracks(["track-1"])


# --- 4B: sanatçı kataloğu okumaları ---


def test_get_artist_albums_parses_albums() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/artists/a1/albums"
        assert request.url.params["include_groups"] == "album,single"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "al1",
                        "name": "Punisher",
                        "album_type": "album",
                        "release_date": "2020-06-18",
                    }
                ]
            },
        )

    provider = SpotifyCatalogProvider("token", transport=httpx.MockTransport(handler))
    albums = asyncio.run(provider.get_artist_albums("a1"))

    assert len(albums) == 1
    assert albums[0].provider_id == "al1"
    assert albums[0].album_type == "album"
    assert albums[0].release_date == "2020-06-18"


def test_get_album_tracks_fills_album_context() -> None:
    """`albums/{id}/tracks` sadeleştirilmiş nesne döndürüyor: albüm alanları yok."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/albums/al1/tracks"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "t1",
                        "name": "Kyoto",
                        "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
                        "duration_ms": 183000,
                        "explicit": False,
                    }
                ]
            },
        )

    album = ProviderAlbum(
        provider_id="al1", name="Punisher", album_type="album", release_date="2020-06-18"
    )
    provider = SpotifyCatalogProvider("token", transport=httpx.MockTransport(handler))
    tracks = asyncio.run(provider.get_album_tracks(album))

    assert len(tracks) == 1
    assert tracks[0].album_name == "Punisher"
    assert tracks[0].album_type == "album"
    assert tracks[0].release_date == "2020-06-18"
    assert tracks[0].isrc is None, "sadeleştirilmiş nesnede ISRC yok (spec §1.1)"


def test_get_saved_tracks_unwraps_items() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/me/tracks"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "track": {
                            "id": "t9",
                            "name": "Funeral",
                            "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
                            "album": {"name": "Punisher", "album_type": "album"},
                            "duration_ms": 200000,
                        }
                    },
                    {"track": None},
                ]
            },
        )

    provider = SpotifyCatalogProvider("token", transport=httpx.MockTransport(handler))
    tracks = asyncio.run(provider.get_saved_tracks())

    assert [t.provider_id for t in tracks] == ["t9"], "null track atlanmalı"


def test_get_saved_tracks_skips_local_files() -> None:
    """Liked Songs'taki yerel dosyalar `"id": null` ile geliyor.

    `to_track` bunu `None` bırakıyordu (KeyError değil), aday toplamanın sıralama
    anahtarı ise `str` bekliyor: tek yerel dosya üretimi 500'e düşürüyordu.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "track": {
                            "id": None,
                            "name": "Yerel Dosya",
                            "artists": [{"id": None, "name": "Bilinmeyen"}],
                            "album": {"name": ""},
                            "duration_ms": 1000,
                        }
                    },
                    {
                        "track": {
                            "id": "t9",
                            "name": "Funeral",
                            "artists": [{"id": "a1", "name": "Phoebe Bridgers"}],
                            "album": {"name": "Punisher", "album_type": "album"},
                            "duration_ms": 200000,
                        }
                    },
                ]
            },
        )

    provider = SpotifyCatalogProvider("token", transport=httpx.MockTransport(handler))
    tracks = asyncio.run(provider.get_saved_tracks())

    assert [t.provider_id for t in tracks] == ["t9"]


def test_build_query_with_genre() -> None:
    assert build_query(CatalogQuery(genre="indie_folk")) == 'genre:"indie folk"'


async def test_search_limit_clamped_to_spotify_ceiling() -> None:
    """Spotify Şubat 2026 API'sinde `search` limit tavanı 10 (canlı ölçüm 2026-08-15:
    limit=11 dahi 400 "Invalid limit"). Üstü istenirse sessizce kırpılır — 400,
    kaynağın tamamını sessizce öldürüyordu (aday havuzu yalnızca kayıtlılara düşmüştü)."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["limit"] == "10"
        return httpx.Response(200, json={"tracks": {"items": [TRACK_JSON]}})

    tracks = await make_provider(handler).search_tracks(CatalogQuery(genre="punk"), limit=50)

    assert len(tracks) == 1


def test_artist_albums_requests_at_most_ten() -> None:
    """Aynı tavan `artists/{id}/albums` için de geçerli (limit=20 → 400, ölçüm 2026-08-15)."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["limit"] == "10"
        return httpx.Response(200, json={"items": []})

    asyncio.run(make_provider(handler).get_artist_albums("a1"))
