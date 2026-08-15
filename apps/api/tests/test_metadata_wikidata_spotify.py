"""Wikidata P1902 sağlayıcısı: Spotify artist ID → MBID + genre, tek batch SPARQL."""

from __future__ import annotations

import httpx
import pytest

from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.wikidata import (
    SpotifyLookupResult,
    WikidataSpotifyProvider,
)


def binding(
    sid: str, qid: str, mbid: str | None, genre: str | None, name: str | None = None
) -> dict:
    row: dict = {
        "sid": {"type": "literal", "value": sid},
        "artist": {"type": "uri", "value": f"http://www.wikidata.org/entity/{qid}"},
    }
    if mbid is not None:
        row["mbid"] = {"type": "literal", "value": mbid}
    if genre is not None:
        row["genreLabel"] = {"type": "literal", "xml:lang": "en", "value": genre}
    if name is not None:
        row["artistLabel"] = {"type": "literal", "xml:lang": "en", "value": name}
    return row


def sparql_response(*rows: dict) -> httpx.Response:
    return httpx.Response(200, json={"results": {"bindings": list(rows)}})


def provider(handler, batch_size: int = 25) -> WikidataSpotifyProvider:
    return WikidataSpotifyProvider(
        batch_size=batch_size, transport=httpx.MockTransport(handler)
    )


async def test_lookup_groups_mbid_and_genres() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(
            binding("sid-1", "Q1", "mbid-1", "shoegaze"),
            binding("sid-1", "Q1", "mbid-1", "dream pop"),
            binding("sid-2", "Q2", "mbid-2", None),
        )

    result = await provider(handler).lookup(["sid-1", "sid-2", "sid-3"])

    assert result["sid-1"] == SpotifyLookupResult(mbid="mbid-1", genres=["shoegaze", "dream pop"])
    assert result["sid-2"] == SpotifyLookupResult(mbid="mbid-2", genres=[])
    assert "sid-3" not in result


async def test_lookup_multiple_entities_mbid_bearer_wins() -> None:
    """Aynı Spotify ID iki Wikidata öğesine eşlenmişse MBID taşıyan kazanır;
    genre'lar yalnızca kazanandan alınır — iki sanatçının etiketi karışmamalı."""

    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(
            binding("sid-1", "Q9", None, "pop"),
            binding("sid-1", "Q2", "mbid-2", "grunge"),
        )

    result = await provider(handler).lookup(["sid-1"])

    assert result["sid-1"] == SpotifyLookupResult(mbid="mbid-2", genres=["grunge"])


async def test_lookup_batches_by_size() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["query"])
        return sparql_response()

    await provider(handler, batch_size=2).lookup(["a", "b", "c"])

    assert len(calls) == 2


async def test_lookup_empty_input_makes_no_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("istek atılmamalıydı")

    assert await provider(handler).lookup([]) == {}


async def test_lookup_rate_limit_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "0"})

    with pytest.raises(MetadataUnavailable):
        await provider(handler).lookup(["sid-1"])


async def test_sweep_slice_returns_named_rows() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert 'STRSTARTS(STR(?sid), "0")' in request.url.params["query"]
        return sparql_response(
            binding("0abc", "Q1", "mbid-1", "jazz", name="Artist One"),
        )

    rows = await provider(handler).sweep_slice("0")

    assert len(rows) == 1
    assert rows[0].spotify_id == "0abc"
    assert rows[0].name == "Artist One"
    assert rows[0].mbid == "mbid-1"
    assert rows[0].genres == ["jazz"]


async def test_sweep_slice_drops_rows_without_name() -> None:
    """Adı olmayan satır yazılamaz: identity satırı name_at_lookup istiyor."""

    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(binding("0abc", "Q1", "mbid-1", "jazz", name=None))

    assert await provider(handler).sweep_slice("0") == []


async def test_lookup_tie_between_two_mbid_bearers_is_deterministic() -> None:
    """İki öğe de MBID taşıyorsa kazanan girdi sırasından bağımsız: sorted() ile
    sözlükbilimsel olarak önce gelen QID'nin öğesi seçilir."""

    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(
            binding("sid-1", "Q9", "mbid-9", "pop"),
            binding("sid-1", "Q10", "mbid-10", "grunge"),
        )

    result = await provider(handler).lookup(["sid-1"])

    # ".../Q10" < ".../Q9" (lexicographic) → Q10'un öğesi kazanır.
    assert result["sid-1"] == SpotifyLookupResult(mbid="mbid-10", genres=["grunge"])
