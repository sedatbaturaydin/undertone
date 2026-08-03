"""Metadata sağlayıcılarının ortak HTTP davranışı.

`spotify/http.py` ile aynı gerekçe: yeniden deneme ve istemci kurulumu iki sağlayıcıda
da aynı, iki yerde ayrı durursa biri güncellenip diğeri unutulur. Fark: MusicBrainz
sınırı aştığında `429` değil `503` döndürüyor.
"""

from __future__ import annotations

import httpx
import pytest

from app.services.metadata.errors import MetadataUnavailable
from app.services.metadata.http import build_client, get_json, retry_after_seconds


def factory(handler):
    return lambda: build_client(transport=httpx.MockTransport(handler))


async def test_returns_json_without_retry() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"ok": True})

    payload = await get_json(factory(handler), "https://musicbrainz.org/ws/2/artist")

    assert payload == {"ok": True}
    assert len(calls) == 1


async def test_retries_once_on_503() -> None:
    """MusicBrainz rate limit'i 503 ile bildiriyor (429 değil)."""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503, headers={"Retry-After": "0"})
        return httpx.Response(200, json={})

    payload = await get_json(factory(handler), "https://musicbrainz.org/ws/2/artist")

    assert payload == {}
    assert len(calls) == 2


async def test_retries_once_on_429() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={})

    await get_json(factory(handler), "https://query.wikidata.org/sparql")

    assert len(calls) == 2


async def test_second_failure_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, headers={"Retry-After": "0"})

    with pytest.raises(MetadataUnavailable):
        await get_json(factory(handler), "https://musicbrainz.org/ws/2/artist")


async def test_timeout_is_retried_once() -> None:
    """MusicBrainz arama ucu canlı denemede 6 çağrının 2'sinde zaman aşımına uğradı."""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("zaman aşımı")
        return httpx.Response(200, json={"ok": True})

    payload = await get_json(factory(handler), "https://musicbrainz.org/ws/2/artist")

    assert payload == {"ok": True}
    assert len(calls) == 2


async def test_second_timeout_raises_unavailable() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ReadTimeout("zaman aşımı")

    with pytest.raises(MetadataUnavailable):
        await get_json(factory(handler), "https://musicbrainz.org/ws/2/artist")

    assert len(calls) == 2


async def test_connection_error_is_not_retried() -> None:
    """Bağlantı kurulamıyorsa hemen tekrar denemek anlamsız; iş backoff ile geri gelir."""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("bağlantı yok")

    with pytest.raises(MetadataUnavailable):
        await get_json(factory(handler), "https://musicbrainz.org/ws/2/artist")

    assert len(calls) == 1


async def test_unexpected_status_raises_unavailable() -> None:
    """404 dışı hatalar sağlayıcı sorunudur; çağıran bunu ayırt etmek zorunda kalmasın."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="patladı")

    with pytest.raises(MetadataUnavailable):
        await get_json(factory(handler), "https://musicbrainz.org/ws/2/artist")


async def test_404_returns_none() -> None:
    """MusicBrainz bilinmeyen kimlikte 404 veriyor; bu bir arıza değil, 'yok' demek."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "Not Found"})

    assert await get_json(factory(handler), "https://musicbrainz.org/ws/2/isrc/YOK") is None


async def test_sends_user_agent_and_params() -> None:
    """MusicBrainz tanımsız istemcileri kısıtlıyor; User-Agent zorunlu."""
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers.get("User-Agent", "")
        seen["url"] = str(request.url)
        return httpx.Response(200, json={})

    client_factory = lambda: build_client(  # noqa: E731
        transport=httpx.MockTransport(handler), headers={"User-Agent": "undertone/0.1 ( a@b.c )"}
    )
    await get_json(client_factory, "https://musicbrainz.org/ws/2/artist", params={"fmt": "json"})

    assert seen["ua"] == "undertone/0.1 ( a@b.c )"
    assert "fmt=json" in seen["url"]


def test_retry_after_is_clamped() -> None:
    assert retry_after_seconds(httpx.Response(503, headers={"Retry-After": "9999"})) == 10.0
    assert retry_after_seconds(httpx.Response(503, headers={"Retry-After": "-5"})) == 0.0
    assert retry_after_seconds(httpx.Response(503)) == 1.0
    assert retry_after_seconds(httpx.Response(503, headers={"Retry-After": "bozuk"})) == 1.0
