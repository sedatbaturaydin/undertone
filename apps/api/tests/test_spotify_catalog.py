"""Spotify katalog okumasının nötr modellere çevrilmesi ve sorgu kurulumu.

`market` parametresinin **geçilmediği** burada sabitleniyor: kullanıcı access token'ı
varken Spotify bölge filtresini hesaptan uyguluyor, parametre `streaming_connections`'a
ülke kolonu eklemeyi gerektirirdi (spec §2).
"""

from __future__ import annotations

import httpx
import pytest

from app.services.catalog.models import CatalogQuery
from app.services.spotify.catalog import SpotifyCatalogProvider
from app.services.spotify.errors import SpotifyUnavailable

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


async def test_get_tracks_maps_by_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/tracks"
        assert request.url.params["ids"] == "track-1"
        assert "market" not in request.url.params
        return httpx.Response(200, json={"tracks": [TRACK_JSON]})

    result = await make_provider(handler).get_tracks(["track-1"])

    assert set(result) == {"track-1"}
    assert result["track-1"].isrc == "USQX91702183"
    assert result["track-1"].artist_names == ["Phoebe Bridgers"]


async def test_get_tracks_skips_null_entries() -> None:
    """Spotify bilinmeyen kimlik için dizide `null` döndürüyor; tüm çağrıyı düşürmemeli."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"tracks": [None, TRACK_JSON]})

    result = await make_provider(handler).get_tracks(["missing", "track-1"])

    assert set(result) == {"track-1"}


async def test_get_tracks_batches_over_fifty() -> None:
    seen: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        ids = request.url.params["ids"].split(",")
        seen.append(len(ids))
        return httpx.Response(200, json={"tracks": [{**TRACK_JSON, "id": i} for i in ids]})

    ids = [f"track-{i}" for i in range(120)]
    result = await make_provider(handler).get_tracks(ids)

    assert seen == [50, 50, 20]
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
