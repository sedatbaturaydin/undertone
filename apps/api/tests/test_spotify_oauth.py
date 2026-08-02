"""Spotify OAuth istemcisi testleri.

Gerçek ağa çıkılmıyor: httpx.MockTransport ile sahte yanıtlar veriliyor. Böylece
yeni bir test bağımlılığı eklemeden hata yollarını da deterministik test edebiliyoruz.
"""

from __future__ import annotations

import httpx
import pytest

from app.services.spotify.errors import (
    SpotifyAuthError,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)
from app.services.spotify.oauth import SpotifyOAuthClient


def make_client(handler) -> SpotifyOAuthClient:
    return SpotifyOAuthClient(
        client_id="test-id",
        client_secret="test-secret",
        transport=httpx.MockTransport(handler),
    )


async def test_exchange_code_returns_tokens() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(
            200,
            json={
                "access_token": "BQA-access",
                "refresh_token": "AQD-refresh",
                "expires_in": 3600,
                "scope": "user-read-email user-top-read",
                "token_type": "Bearer",
            },
        )

    tokens = await make_client(handler).exchange_code(
        code="kod", code_verifier="verifier", redirect_uri="theneedledrop://spotify-callback"
    )

    assert tokens.access_token == "BQA-access"
    assert tokens.refresh_token == "AQD-refresh"
    assert tokens.expires_in == 3600
    assert tokens.scopes == ["user-read-email", "user-top-read"]
    assert captured["grant_type"] == "authorization_code"
    assert captured["code_verifier"] == "verifier"
    assert captured["redirect_uri"] == "theneedledrop://spotify-callback"


async def test_client_credentials_go_in_basic_auth_header() -> None:
    """Secret gövdeye veya query string'e yazılmamalı (TECH_STACK §14)."""
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("Authorization", "")
        captured["body"] = request.content.decode()
        return httpx.Response(200, json={"access_token": "BQA", "expires_in": 3600, "scope": ""})

    await make_client(handler).refresh("AQD-refresh")

    assert captured["auth"].startswith("Basic ")
    assert "test-secret" not in captured["body"]


async def test_exchange_code_rejects_used_code() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(SpotifyAuthError):
        await make_client(handler).exchange_code(
            code="kullanilmis", code_verifier="v", redirect_uri="x"
        )


async def test_refresh_returns_new_access_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"access_token": "BQA-yeni", "expires_in": 3600, "scope": "user-top-read"},
        )

    tokens = await make_client(handler).refresh("AQD-refresh")

    assert tokens.access_token == "BQA-yeni"
    # Spotify refresh yanıtında yeni refresh token vermeyebilir; eskisi korunmalı.
    assert tokens.refresh_token is None


async def test_refresh_raises_reauth_when_revoked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    with pytest.raises(SpotifyReauthRequired):
        await make_client(handler).refresh("iptal-edilmis")


async def test_retries_once_on_rate_limit() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"access_token": "BQA", "expires_in": 3600, "scope": ""})

    tokens = await make_client(handler).refresh("AQD-refresh")

    assert tokens.access_token == "BQA"
    assert len(calls) == 2


async def test_gives_up_after_second_rate_limit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "0"})

    with pytest.raises(SpotifyUnavailable):
        await make_client(handler).refresh("AQD-refresh")


async def test_server_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(SpotifyUnavailable):
        await make_client(handler).exchange_code(code="k", code_verifier="v", redirect_uri="x")


async def test_timeout_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("zaman aşımı")

    with pytest.raises(SpotifyUnavailable):
        await make_client(handler).exchange_code(code="k", code_verifier="v", redirect_uri="x")
