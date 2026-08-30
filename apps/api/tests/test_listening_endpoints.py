"""Dinleme endpoint'leri.

Spotify'a çıkılmıyor: token yöneticisi ve provider dependency/monkeypatch ile
sahteleniyor.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_listening_repository,
    get_report_writer,
    get_spotify_token_manager,
)
from app.api.v1 import integrations
from app.main import app
from app.repositories.memory import InMemoryListeningSnapshotRepository
from app.schemas.integration import ProviderConnection
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.music.models import PlayEvent, ProviderArtist, ProviderTrack, TimeRange
from app.services.spotify.errors import (
    SpotifyNotConnected,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)
from tests.conftest import TEST_USER_ID

NOW = datetime(2026, 8, 2, 12, 0, tzinfo=UTC)


class FakeTokenManager:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def get_access_token(self, user_id: str) -> str:
        if self.error is not None:
            raise self.error
        return "BQA-access"


class FakeProvider:
    def __init__(self, fail_all: bool = False) -> None:
        self.fail_all = fail_all

    async def get_top_tracks(self, time_range: TimeRange, limit: int) -> list[ProviderTrack]:
        if self.fail_all:
            raise RuntimeError("hata")
        return [
            ProviderTrack(
                provider_id="track-1",
                name="Motion Sickness",
                artist_names=["Phoebe Bridgers"],
                artist_provider_ids=["artist-1"],
                isrc="USQX91702183",
            )
        ]

    async def get_top_artists(self, time_range: TimeRange, limit: int) -> list[ProviderArtist]:
        if self.fail_all:
            raise RuntimeError("hata")
        return [
            ProviderArtist(
                provider_id="artist-1",
                name="Phoebe Bridgers",
                genres=["indie folk"],
                image_url="https://img/small.jpg",
            )
        ]

    async def get_recently_played(self, limit: int) -> list[PlayEvent]:
        if self.fail_all:
            raise RuntimeError("hata")
        return [
            PlayEvent(
                track=ProviderTrack(provider_id="track-1", name="Motion Sickness"),
                played_at=NOW,
            )
        ]


@pytest.fixture
def listening() -> Iterator[InMemoryListeningSnapshotRepository]:
    store = InMemoryListeningSnapshotRepository()
    app.dependency_overrides[get_listening_repository] = lambda: store
    yield store
    app.dependency_overrides.pop(get_listening_repository, None)


@pytest.fixture
def tokens() -> Iterator[FakeTokenManager]:
    manager = FakeTokenManager()
    app.dependency_overrides[get_spotify_token_manager] = lambda: manager
    yield manager
    app.dependency_overrides.pop(get_spotify_token_manager, None)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> FakeProvider:
    fake = FakeProvider()
    monkeypatch.setattr(integrations, "_build_provider", lambda token, prefer_ipv4: fake)
    return fake


# --- POST /sync ------------------------------------------------------------------


def test_sync_writes_snapshots(
    client: TestClient, auth_headers: dict[str, str], listening, tokens, provider
) -> None:
    resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert resp.status_code == 200
    body = resp.json()
    assert body["synced"] is True
    assert body["skipped"] is False
    assert len(body["snapshots"]) == 7
    assert all(s["ok"] for s in body["snapshots"])


def test_sync_is_skipped_when_fresh(
    client: TestClient, auth_headers: dict[str, str], listening, tokens, provider
) -> None:
    client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert resp.status_code == 200
    assert resp.json()["skipped"] is True


def test_force_bypasses_guard(
    client: TestClient, auth_headers: dict[str, str], listening, tokens, provider
) -> None:
    client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    resp = client.post("/api/v1/integrations/spotify/sync?force=true", headers=auth_headers)

    assert resp.json()["synced"] is True


def test_sync_returns_409_when_not_connected(
    client: TestClient, auth_headers: dict[str, str], listening, provider
) -> None:
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager(
        SpotifyNotConnected("bağlı değil")
    )
    try:
        resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)
        assert resp.status_code == 409
        assert "bağlı değil" in resp.json()["detail"].lower()
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)


def test_sync_returns_409_when_reauth_required(
    client: TestClient, auth_headers: dict[str, str], listening, provider
) -> None:
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager(
        SpotifyReauthRequired("yeniden bağlan")
    )
    try:
        resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)
        assert resp.status_code == 409
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)


def test_sync_returns_502_when_spotify_down(
    client: TestClient, auth_headers: dict[str, str], listening, provider
) -> None:
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager(
        SpotifyUnavailable("kapalı")
    )
    try:
        resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)
        assert resp.status_code == 502
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)


def test_sync_returns_502_when_all_calls_fail(
    client: TestClient,
    auth_headers: dict[str, str],
    listening,
    tokens,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        integrations, "_build_provider", lambda token, prefer_ipv4: FakeProvider(fail_all=True)
    )

    resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert resp.status_code == 502


def test_sync_returns_503_when_unconfigured(
    client: TestClient, auth_headers: dict[str, str], listening
) -> None:
    """Spotify anahtarları yoksa token yöneticisi kurulamaz."""
    resp = client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    assert resp.status_code == 503


def test_sync_requires_auth(client: TestClient) -> None:
    assert client.post("/api/v1/integrations/spotify/sync").status_code == 401


# --- GET /listening --------------------------------------------------------------


def test_overview_is_empty_without_sync(
    client: TestClient, auth_headers: dict[str, str], listening
) -> None:
    resp = client.get("/api/v1/listening", headers=auth_headers)

    assert resp.status_code == 200
    assert resp.json() == {
        "last_synced_at": None,
        "top_artists": [],
        "top_tracks": [],
        "recently_played_count": 0,
        # Faz 2C: hiç senkron yoksa zenginleştirilecek sanatçı da yok.
        "enrichment": {"total": 0, "enriched": 0, "pending": 0, "failed": 0},
        "taste_tags": [],
    }


def test_overview_returns_medium_term_data(
    client: TestClient, auth_headers: dict[str, str], listening, tokens, provider
) -> None:
    client.post("/api/v1/integrations/spotify/sync", headers=auth_headers)

    resp = client.get("/api/v1/listening", headers=auth_headers)

    body = resp.json()
    assert body["last_synced_at"] is not None
    assert body["top_artists"][0] == {
        "provider_artist_id": "artist-1",
        "name": "Phoebe Bridgers",
        "rank": 1,
        "image_url": "https://img/small.jpg",
    }
    assert body["top_tracks"][0]["name"] == "Motion Sickness"
    assert body["top_tracks"][0]["artist_name"] == "Phoebe Bridgers"
    assert body["recently_played_count"] == 1


def test_overview_caps_at_ten_items(
    client: TestClient, auth_headers: dict[str, str], listening
) -> None:
    """Ekranda 5 gösteriliyor; endpoint 10 ile sınırlı, sayfalama yok."""
    # Depoya doğrudan yazılıyor: bu test senkron TestClient içinde koşuyor ve async
    # `replace`'i çağırmak ayrı bir event loop yönetimi gerektirirdi.
    listening._store[(TEST_USER_ID, "spotify", "top_artists", "medium_term")] = Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.medium_term,
        captured_at=NOW,
        items=[
            SnapshotItem(
                rank=i + 1,
                provider_artist_id=f"artist-{i + 1}",
                weight=1.0,
                item_metadata={"name": f"Sanatçı {i + 1}"},
            )
            for i in range(25)
        ],
    )

    resp = client.get("/api/v1/listening", headers=auth_headers)

    assert len(resp.json()["top_artists"]) == 10


def test_overview_requires_auth(client: TestClient) -> None:
    assert client.get("/api/v1/listening").status_code == 401


# --- Aylık dinleme raporu (spec 2026-08-30) ---------------------------------------


def _connect(repos) -> None:
    """Bağlı Spotify hesabı.

    `conftest.spotify_ready` bunu YAPMIYOR — o fixture anlık görüntü ve token
    yöneticisi kuruyor, bağlantı satırı değil; raporun 409 kontrolü bağlantı
    satırına bakıyor.
    """
    _users, _generations, connections, _snapshots = repos
    connections._store[(TEST_USER_ID, "spotify")] = ProviderConnection(
        provider="spotify",
        provider_user_id="sp-1",
        connected_at=NOW,
    )


@pytest.fixture
def no_writer() -> Iterator[None]:
    """Rapor ifadesiz üretiliyor: testler ağa çıkmamalı.

    İfadelerin kendi testleri var (`test_report_phrases.py`); burada test edilen
    şey ucun sözleşmesi."""
    app.dependency_overrides[get_report_writer] = lambda: None
    yield
    app.dependency_overrides.pop(get_report_writer, None)


def test_rapor_spotify_bagli_degilse_409(
    client: TestClient, auth_headers: dict[str, str], no_writer
) -> None:
    """"Veri yok" ile "bağlı değil" farklı şeyler: ilki bekle, ikincisi bağlan
    demek. Bağlanmamış kullanıcıya hiç dolmayacak bir ekran açmak yanlış olurdu."""
    response = client.get("/api/v1/listening/report", headers=auth_headers)

    assert response.status_code == 409
    assert "Spotify" in response.json()["detail"]


def test_rapor_veri_yokken_bayrak_donuyor(
    client: TestClient, auth_headers: dict[str, str], repos, no_writer
) -> None:
    """Hata değil: boş rapor "bu ay hiçbir şey dinlemedin" gibi okunurdu."""
    _connect(repos)

    response = client.get("/api/v1/listening/report", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["has_data"] is False
    assert body["facts"]["genre_tags"] == []


def test_rapor_SHORT_TERM_penceresini_okuyor(
    client: TestClient, auth_headers: dict[str, str], repos, listening, no_writer
) -> None:
    """Rapor `short_term` (kayan ~4 hafta), özet ise `medium_term` okuyor.

    İkisi farklı sorular ve bu ayrım yalnızca uçta görünüyor: `medium_term`
    anlık görüntüsü varken rapor hâlâ "veri yok" demeli.
    """
    _connect(repos)
    listening._store[(TEST_USER_ID, "spotify", "top_artists", "medium_term")] = Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.medium_term,
        captured_at=NOW,
        items=[
            SnapshotItem(
                rank=1,
                provider_artist_id="artist-1",
                weight=1.0,
                item_metadata={"name": "Phoebe Bridgers", "genres": ["indie folk"]},
            )
        ],
    )

    bos = client.get("/api/v1/listening/report", headers=auth_headers).json()
    assert bos["has_data"] is False

    listening._store[(TEST_USER_ID, "spotify", "top_artists", "short_term")] = Snapshot(
        snapshot_type=SnapshotType.top_artists,
        time_range=TimeRange.short_term,
        captured_at=NOW,
        items=[
            SnapshotItem(
                rank=1,
                provider_artist_id="artist-2",
                weight=1.0,
                item_metadata={"name": "Duster", "genres": ["Slowcore"]},
            )
        ],
    )

    body = client.get("/api/v1/listening/report", headers=auth_headers).json()

    assert body["has_data"] is True
    assert body["facts"]["genre_tags"][0] == {
        "value": "slowcore",
        "artist_count": 1,
        "sources": ["spotify"],
    }
    assert body["facts"]["top_artists"][0]["name"] == "Duster"
    assert body["phrases"] == []
