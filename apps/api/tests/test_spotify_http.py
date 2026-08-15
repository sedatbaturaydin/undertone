"""Spotify HTTP ortak davranışları.

429 yeniden denemesi hem token uçlarında hem Web API çağrılarında gerekiyor;
davranışı tek yerde tanımlanıp burada sabitleniyor.
"""

from __future__ import annotations

import httpx
import pytest

from app.services.spotify.errors import SpotifyQuotaExceeded, SpotifyUnavailable
from app.services.spotify.http import build_client, retry_after_seconds, send_with_retry


def factory(handler):
    return lambda: build_client(transport=httpx.MockTransport(handler))


async def test_returns_response_without_retry() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"ok": True})

    response = await send_with_retry(
        factory(handler), lambda c: c.get("https://api.spotify.com/v1/me")
    )

    assert response.status_code == 200
    assert len(calls) == 1


async def test_retries_once_on_429() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={})

    response = await send_with_retry(
        factory(handler), lambda c: c.get("https://api.spotify.com/v1/me")
    )

    assert response.status_code == 200
    assert len(calls) == 2


async def test_second_429_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "0"})

    with pytest.raises(SpotifyUnavailable):
        await send_with_retry(factory(handler), lambda c: c.get("https://api.spotify.com/v1/me"))


async def test_connection_error_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("zaman aşımı")

    with pytest.raises(SpotifyUnavailable):
        await send_with_retry(factory(handler), lambda c: c.get("https://api.spotify.com/v1/me"))


def test_retry_after_is_clamped() -> None:
    """Spotify bazen dakikalarca bekleme isteyebiliyor; kullanıcıyı o kadar bekletmeyiz."""
    assert retry_after_seconds(httpx.Response(429, headers={"Retry-After": "9999"})) == 10.0
    assert retry_after_seconds(httpx.Response(429, headers={"Retry-After": "-5"})) == 0.0
    assert retry_after_seconds(httpx.Response(429)) == 1.0
    assert retry_after_seconds(httpx.Response(429, headers={"Retry-After": "bozuk"})) == 1.0


async def test_quota_exceeded_raises_immediately_without_retry() -> None:
    """429 gövdesinde reason=QUOTA_EXCEEDED: Retry-After ile geçmiyor ve her deneme
    kotayı tazeliyor (canlı gözlem 2026-08-16). Tek istek atılır, hemen fırlatılır."""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(
            429,
            headers={"Retry-After": "1"},
            json={
                "error": {"status": 429, "message": "Too many", "reason": "QUOTA_EXCEEDED"}
            },
        )

    factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))  # noqa: E731

    with pytest.raises(SpotifyQuotaExceeded):
        await send_with_retry(factory, lambda c: c.get("https://api.spotify.com/v1/x"))

    assert len(calls) == 1, "kota hatasında yeniden deneme yapılmamalı"
