"""Spotify entegrasyon endpoint'leri.

Dış ağa çıkılmıyor: OAuth istemcisi ve Spotify API çağrıları dependency override ve
monkeypatch ile sahteleniyor. Anahtarsız mod (503) ayrıca test ediliyor çünkü Faz 1'in
"anahtarsız çalışmaya devam et" pattern'i korunmak zorunda.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_settings,
    get_spotify_oauth,
    get_streaming_repository,
    get_token_cipher,
)
from app.api.v1 import integrations
from app.core.config import Settings
from app.core.crypto import TokenCipher
from app.main import app
from app.repositories.memory import InMemoryStreamingConnectionRepository
from app.services.spotify.client import SpotifyUser
from app.services.spotify.errors import SpotifyAuthError, SpotifyUnavailable
from app.services.spotify.oauth import SpotifyTokens
from tests.conftest import TEST_USER_ID

REDIRECT_URI = "theneedledrop://spotify-callback"
CIPHER = TokenCipher(Fernet.generate_key().decode())


class FakeOAuth:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def exchange_code(
        self, code: str, code_verifier: str, redirect_uri: str
    ) -> SpotifyTokens:
        if self.error is not None:
            raise self.error
        return SpotifyTokens(
            access_token="BQA-access",
            expires_in=3600,
            refresh_token="AQD-refresh",
            scopes=["user-read-email", "user-top-read"],
        )

    async def refresh(self, refresh_token: str) -> SpotifyTokens:  # pragma: no cover
        raise AssertionError("callback akışında refresh çağrılmamalı")


@pytest.fixture
def connections() -> Iterator[InMemoryStreamingConnectionRepository]:
    store = InMemoryStreamingConnectionRepository()
    app.dependency_overrides[get_streaming_repository] = lambda: store
    app.dependency_overrides[get_token_cipher] = lambda: CIPHER
    yield store
    app.dependency_overrides.pop(get_streaming_repository, None)
    app.dependency_overrides.pop(get_token_cipher, None)


@pytest.fixture
def spotify(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeOAuth]:
    """OAuth istemcisini, /v1/me çağrısını ve capability probe'unu sahteler."""
    oauth = FakeOAuth()
    app.dependency_overrides[get_spotify_oauth] = lambda: oauth

    async def fake_identity(access_token: str, prefer_ipv4: bool) -> SpotifyUser:
        return SpotifyUser(id="spotify-user-1", display_name="Sedat")

    async def fake_probe(access_token: str, prefer_ipv4: bool) -> dict[str, dict[str, object]]:
        return {"top_artists": {"allowed": True, "status": 200}}

    monkeypatch.setattr(integrations, "_fetch_identity", fake_identity)
    monkeypatch.setattr(integrations, "_probe_capabilities", fake_probe)
    yield oauth
    app.dependency_overrides.pop(get_spotify_oauth, None)


@pytest.fixture
def configured(client: TestClient) -> Iterator[TestClient]:
    """Spotify anahtarları tanımlıymış gibi davranan bir istemci."""
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="development",
        spotify_client_id="test-client-id",
        spotify_client_secret="test-secret",
        spotify_redirect_uris=[REDIRECT_URI],
    )
    app.dependency_overrides[get_settings] = lambda: settings
    yield client
    # client fixture'ının kurduğu anahtarsız ayarlara geri dön; teardown sırası
    # nedeniyle client'ın dependency_overrides.clear() çağrısı bundan sonra çalışır.
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="development",
    )


def callback_body() -> dict[str, str]:
    return {"code": "yetki-kodu", "code_verifier": "v" * 64, "redirect_uri": REDIRECT_URI}


# --- Yapılandırma yokken ---------------------------------------------------------


def test_connect_returns_503_when_unconfigured(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.get("/api/v1/integrations/spotify/connect", headers=auth_headers)

    assert resp.status_code == 503
    assert "yapılandırılmamış" in resp.json()["detail"]


def test_status_returns_200_when_unconfigured(
    client: TestClient, auth_headers: dict[str, str], connections
) -> None:
    """Anahtar yokken de status çalışır; mobil 'yapılandırılmamış' ekranı gösterir."""
    resp = client.get("/api/v1/integrations/spotify/status", headers=auth_headers)

    assert resp.status_code == 200
    assert resp.json() == {
        "configured": False,
        "connected": False,
        "provider_user_id": None,
        "scopes": [],
        "scope_version": None,
        "connected_at": None,
        "capabilities": {},
    }


def test_endpoints_require_auth(client: TestClient) -> None:
    assert client.get("/api/v1/integrations/spotify/status").status_code == 401
    assert client.delete("/api/v1/integrations/spotify").status_code == 401


# --- Yapılandırma varken ---------------------------------------------------------


def test_connect_returns_config(configured: TestClient, auth_headers: dict[str, str]) -> None:
    resp = configured.get("/api/v1/integrations/spotify/connect", headers=auth_headers)

    assert resp.status_code == 200
    body = resp.json()
    assert body["client_id"] == "test-client-id"
    assert "user-top-read" in body["scopes"]
    assert body["scope_version"] == 1
    assert body["authorize_endpoint"] == "https://accounts.spotify.com/authorize"


def test_callback_stores_encrypted_tokens(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    resp = configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["connected"] is True
    assert body["provider_user_id"] == "spotify-user-1"
    assert body["capabilities"] == {"top_artists": {"allowed": True, "status": 200}}

    stored = connections._store[(TEST_USER_ID, "spotify")]
    assert stored.encrypted_refresh_token is not None
    # Düz metin saklanmıyor: §7.3
    assert "AQD-refresh" not in stored.encrypted_refresh_token
    assert CIPHER.decrypt(stored.encrypted_refresh_token) == "AQD-refresh"


def test_callback_rejects_unknown_redirect_uri(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    body = callback_body() | {"redirect_uri": "https://kotu.example.com/callback"}

    resp = configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=body
    )

    assert resp.status_code == 400
    assert "redirect_uri" in resp.json()["detail"]


def test_callback_maps_invalid_code_to_400(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    spotify.error = SpotifyAuthError("kod geçersiz")

    resp = configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    assert resp.status_code == 400


def test_callback_maps_outage_to_502(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    spotify.error = SpotifyUnavailable("kapalı")

    resp = configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    assert resp.status_code == 502


def test_status_reports_connected_after_callback(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    resp = configured.get("/api/v1/integrations/spotify/status", headers=auth_headers)

    body = resp.json()
    assert body["configured"] is True
    assert body["connected"] is True
    assert body["scopes"] == ["user-read-email", "user-top-read"]


def test_disconnect_clears_tokens(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    configured.post(
        "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
    )

    resp = configured.delete("/api/v1/integrations/spotify", headers=auth_headers)

    assert resp.status_code == 204
    stored = connections._store[(TEST_USER_ID, "spotify")]
    assert stored.encrypted_refresh_token is None
    assert stored.encrypted_access_token is None
    assert stored.is_active is False


def test_disconnect_is_idempotent(
    configured: TestClient, auth_headers: dict[str, str], connections, spotify
) -> None:
    first = configured.delete("/api/v1/integrations/spotify", headers=auth_headers)
    second = configured.delete("/api/v1/integrations/spotify", headers=auth_headers)

    assert first.status_code == 204
    assert second.status_code == 204


def test_callback_returns_503_without_encryption_key(
    configured: TestClient, auth_headers: dict[str, str], spotify
) -> None:
    store = InMemoryStreamingConnectionRepository()
    app.dependency_overrides[get_streaming_repository] = lambda: store
    app.dependency_overrides[get_token_cipher] = lambda: None
    try:
        resp = configured.post(
            "/api/v1/integrations/spotify/callback", headers=auth_headers, json=callback_body()
        )
        assert resp.status_code == 503
        assert "şifreleme" in resp.json()["detail"].lower()
    finally:
        app.dependency_overrides.pop(get_streaming_repository, None)
        app.dependency_overrides.pop(get_token_cipher, None)
