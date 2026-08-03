"""Wikidata genre sağlayıcısı.

Sanatçı MBID'sinden (`P434`) genre'a (`P136`) tek SPARQL sorgusuyla gidiyor. Batch
olması önemli: 25 sanatçı 25 istek değil 1 istek (spec §8).
"""

from __future__ import annotations

import httpx
import pytest

from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.wikidata import WikidataGenreProvider


def sparql_response(*rows: tuple[str, str]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "head": {"vars": ["mbid", "genreLabel"]},
            "results": {
                "bindings": [
                    {
                        "mbid": {"type": "literal", "value": mbid},
                        "genreLabel": {"type": "literal", "xml:lang": "en", "value": genre},
                    }
                    for mbid, genre in rows
                ]
            },
        },
    )


def provider(handler, batch_size: int = 25) -> WikidataGenreProvider:
    return WikidataGenreProvider(
        batch_size=batch_size,
        transport=httpx.MockTransport(handler),
    )


async def test_groups_genres_by_mbid() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(
            ("mbid-1", "alternative rock"),
            ("mbid-1", "art rock"),
            ("mbid-2", "grunge"),
        )

    result = await provider(handler).get_genres(["mbid-1", "mbid-2"])

    assert result == {"mbid-1": ["alternative rock", "art rock"], "mbid-2": ["grunge"]}


async def test_mbid_without_genres_is_absent_from_result() -> None:
    """Sonuçta olmayan MBID 'genre yok' demek; çağıran bunu confidence 0 olarak yazıyor."""

    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(("mbid-1", "jazz"))

    result = await provider(handler).get_genres(["mbid-1", "mbid-2"])

    assert "mbid-2" not in result


async def test_empty_input_makes_no_request() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return sparql_response()

    result = await provider(handler).get_genres([])

    assert result == {}
    assert calls == []


async def test_splits_into_batches() -> None:
    """Sorgu uzunluğu sınırsız değil; VALUES listesi parçalanıyor."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return sparql_response()

    await provider(handler, batch_size=2).get_genres(["a", "b", "c", "d", "e"])

    assert len(calls) == 3


async def test_sends_values_clause_with_all_mbids_of_the_batch() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return sparql_response()

    await provider(handler).get_genres(["mbid-1", "mbid-2"])

    query = seen[0]
    assert "P434" in query
    assert "P136" in query
    assert "mbid-1" in query
    assert "mbid-2" in query


async def test_requests_json_result_format() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["accept"] = request.headers.get("Accept", "")
        seen["ua"] = request.headers.get("User-Agent", "")
        return sparql_response()

    await provider(handler).get_genres(["mbid-1"])

    assert "json" in seen["accept"]
    # Wikidata da tanımlı istemci bekliyor.
    assert "undertone" in seen["ua"].lower()


async def test_duplicate_genres_are_deduplicated() -> None:
    """Aynı genre birden çok ifadeyle gelebiliyor."""

    def handler(request: httpx.Request) -> httpx.Response:
        return sparql_response(("mbid-1", "jazz"), ("mbid-1", "jazz"))

    result = await provider(handler).get_genres(["mbid-1"])

    assert result == {"mbid-1": ["jazz"]}


async def test_duplicate_mbids_in_input_are_collapsed() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return sparql_response()

    await provider(handler, batch_size=25).get_genres(["mbid-1", "mbid-1"])

    assert len(seen) == 1


async def test_persistent_429_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "0"})

    with pytest.raises(MetadataUnavailable):
        await provider(handler).get_genres(["mbid-1"])


async def test_malformed_payload_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"beklenmeyen": "şekil"})

    with pytest.raises(MetadataUnavailable):
        await provider(handler).get_genres(["mbid-1"])
