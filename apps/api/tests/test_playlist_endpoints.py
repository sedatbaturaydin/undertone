"""Playlist okuma ve Spotify'a aktarma endpoint'leri.

Spotify `httpx.MockTransport` ile sahteleniyor (mevcut `test_integrations.py` deseni).

Spec §6'nın hata tablosundan beş durum burada test ediliyor: 404 (bilinmeyen playlist),
409 (bağlı değil), 409 (eksik scope, iki varyant), 422 (hiç eşleşme yok), 401 (auth yok).
Token yenileme hatalarının (`SpotifyReauthRequired`, `SpotifyNotConnected`) 409'a
çevrilmesi burada tekrar edilmiyor: aynı `except` deseni `test_integrations.py`'de
senkron ucu için zaten kapsanıyor ve tek fark endpoint adı.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_spotify_token_manager
from app.api.v1 import playlists as playlists_module
from app.main import app
from app.schemas.generation import Generation, GenerationStatus, Playlist, PlaylistItem
from app.schemas.integration import ProviderConnection
from tests.conftest import TEST_USER_ID

GENERATION_ID = "33333333-3333-4333-8333-333333333333"
PLAYLIST_ID = "22222222-2222-4222-8222-222222222222"

TRACK_JSON = {
    "id": "sp-1",
    "name": "Motion Sickness",
    "artists": [{"id": "sp-a1", "name": "Phoebe Bridgers"}],
    "album": {"name": "Stranger in the Alps"},
    "duration_ms": 240000,
    "external_ids": {"isrc": "USQX91702183"},
}


def make_generation(provider_playlist_id: str | None = None) -> Generation:
    return Generation(
        id=GENERATION_ID,
        status=GenerationStatus.completed,
        prompt="gece yürüyüşü",
        created_at=datetime.now(UTC),
        playlist=Playlist(
            id=PLAYLIST_ID,
            title="Gece Yürüyüşü",
            description="test açıklaması",
            provider_playlist_id=provider_playlist_id,
            items=[
                PlaylistItem(
                    position=1, track_name="Motion Sickness", artist_name="Phoebe Bridgers"
                )
            ],
        ),
    )


def make_connection() -> ProviderConnection:
    return ProviderConnection(
        provider="spotify",
        provider_user_id="spotify-user-1",
        encrypted_refresh_token="enc-refresh",
        encrypted_access_token="enc-access",
        access_token_expires_at=datetime.now(UTC) + timedelta(hours=1),
        scopes=[
            "user-top-read",
            "playlist-modify-public",
            "playlist-modify-private",
        ],
        scope_version=1,
        connected_at=datetime.now(UTC),
    )


def spotify_handler(request: httpx.Request) -> httpx.Response:
    """Arama bulur, playlist açar, parçaları yazar.

    Yollar Şubat 2026 migrasyonuna göre: `/v1/me/playlists` ve `.../items`. Eski
    adresler (`/v1/users/{id}/playlists`, `.../tracks`) burada bilinçli olarak
    tanınmıyor — onlara dönülürse test 404 ile patlasın.
    """
    if request.url.path == "/v1/search":
        return httpx.Response(200, json={"tracks": {"items": [TRACK_JSON]}})
    if request.url.path == "/v1/me/playlists" and request.method == "POST":
        return httpx.Response(201, json={"id": "sp-playlist-1"})
    if request.url.path.endswith("/items"):
        return httpx.Response(200, json={"snapshot_id": "snap-1"})
    return httpx.Response(404, json={})


class FakeTokenManager:
    """Yalnızca `get_access_token` sunuyor; endpoint'in kullandığı tek metot bu."""

    async def get_access_token(self, user_id: str) -> str:
        return "BQA-access"


def patch_spotify(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    """Token yöneticisini ve Spotify ağını sahteler.

    `get_spotify_token_manager` doğrudan override ediliyor: gerçek zincir (oauth +
    cipher + ayarlar) kurulmazsa `None` dönüyor ve endpoint 503 veriyor. Zinciri
    taklit etmenin bu testlere kattığı bir şey yok — o yol `test_integrations.py`'de
    ayrıca kapsanıyor. Override'ı `client` fixture'ı teardown'da temizliyor.
    """
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager()
    monkeypatch.setattr(
        playlists_module, "SPOTIFY_TRANSPORT", httpx.MockTransport(handler), raising=False
    )


@pytest.fixture
def spotify(monkeypatch: pytest.MonkeyPatch) -> None:
    patch_spotify(monkeypatch, spotify_handler)


# --- GET ---------------------------------------------------------------------------


async def test_get_playlist_returns_derived_fields(
    client: TestClient, auth_headers, repos, catalog_repos
) -> None:
    _, generations, _, _ = repos
    await generations.create(TEST_USER_ID, make_generation("sp-playlist-1"))

    response = client.get(f"/api/v1/playlists/{PLAYLIST_ID}", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["provider_playlist_url"] == "https://open.spotify.com/playlist/sp-playlist-1"
    assert body["resolved_count"] == 0


async def test_get_playlist_url_is_null_before_export(
    client: TestClient, auth_headers, repos, catalog_repos
) -> None:
    _, generations, _, _ = repos
    await generations.create(TEST_USER_ID, make_generation())

    body = client.get(f"/api/v1/playlists/{PLAYLIST_ID}", headers=auth_headers).json()

    assert body["provider_playlist_url"] is None


async def test_get_unknown_playlist_is_404(client: TestClient, auth_headers) -> None:
    response = client.get(
        "/api/v1/playlists/44444444-4444-4444-8444-444444444444", headers=auth_headers
    )

    assert response.status_code == 404


def test_get_playlist_requires_auth(client: TestClient) -> None:
    assert client.get(f"/api/v1/playlists/{PLAYLIST_ID}").status_code == 401


# --- POST export -------------------------------------------------------------------


async def test_export_creates_playlist(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["created"] is True
    assert body["provider_playlist_id"] == "sp-playlist-1"
    assert body["provider_playlist_url"] == "https://open.spotify.com/playlist/sp-playlist-1"
    assert [t["provider_track_id"] for t in body["exported"]] == ["sp-1"]
    assert body["skipped"] == []


async def test_export_without_connection_is_409(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    """`spotify` fixture'ı şart: olmadan 503 (yapılandırılmamış) gelir ve bu testin
    iddiası olan "bağlantı yok → 409" ayırt edilemez."""
    _, generations, _, _ = repos
    await generations.create(TEST_USER_ID, make_generation())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 409


async def test_export_unknown_playlist_is_404(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    _, _, connections, _ = repos
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        "/api/v1/playlists/44444444-4444-4444-8444-444444444444/export/spotify",
        headers=auth_headers,
        json={},
    )

    assert response.status_code == 404


async def test_export_with_no_matches_is_422(
    client: TestClient, auth_headers, repos, catalog_repos, monkeypatch
) -> None:
    """Hiçbir parça çözülemezse Spotify'da boş playlist bırakılmıyor."""

    def empty_search(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/search":
            return httpx.Response(200, json={"tracks": {"items": []}})
        raise AssertionError("çözümleme başarısızsa yazma çağrısı yapılmamalı")

    patch_spotify(monkeypatch, empty_search)

    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 422


async def test_export_missing_scope_is_409(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    """2A'da tüm scope'lar alındı; bu savunma amaçlı ve eski bağlantılar için."""
    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    connection = make_connection()
    connection.scopes = ["user-top-read"]
    await connections.upsert(TEST_USER_ID, connection)

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 409


async def test_export_public_requires_public_scope(
    client: TestClient, auth_headers, repos, catalog_repos, spotify
) -> None:
    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    connection = make_connection()
    connection.scopes = ["playlist-modify-private"]
    await connections.upsert(TEST_USER_ID, connection)

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify",
        headers=auth_headers,
        json={"public": True},
    )

    assert response.status_code == 409


async def test_export_forbidden_write_maps_to_403_not_retry(
    client: TestClient, auth_headers, repos, catalog_repos, monkeypatch
) -> None:
    """Kalıcı erişim reddi (Şubat 2026 senaryosu) "sonra tekrar dene" olarak sunulmamalı.

    Arama çalışıyor ama playlist yazma 403 — 2026-08-07 canlı denemesinde yaşananın
    aynısı. Beklenen: 502 değil 403, çünkü tekrar denemek işe yaramaz.
    """

    def forbidden_write(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/search":
            return httpx.Response(200, json={"tracks": {"items": [TRACK_JSON]}})
        if request.method in ("POST", "PUT"):
            return httpx.Response(403, json={"error": {"status": 403, "message": "Forbidden"}})
        return httpx.Response(404, json={})

    patch_spotify(monkeypatch, forbidden_write)

    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    assert response.status_code == 403
    assert "izin vermiyor" in response.json()["detail"]


async def test_export_upstream_failure_never_silently_succeeds(
    client: TestClient, auth_headers, repos, catalog_repos, monkeypatch
) -> None:
    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    patch_spotify(monkeypatch, failing)

    _, generations, connections, _ = repos
    await generations.create(TEST_USER_ID, make_generation())
    await connections.upsert(TEST_USER_ID, make_connection())

    response = client.post(
        f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", headers=auth_headers, json={}
    )

    # Arama 500 döndü → hiçbir parça çözülemedi → 422. Yazma 500'ü 502 verir; ikisi de
    # kabul edilebilir, ama sessiz 200 asla.
    assert response.status_code in (422, 502)


def test_export_requires_auth(client: TestClient) -> None:
    assert (
        client.post(f"/api/v1/playlists/{PLAYLIST_ID}/export/spotify", json={}).status_code == 401
    )
