"""Playlist üretimi endpoint'i: gerçek üretim hattına bağlı (Faz 4B).

Spotify ve katalog ağa çıkmıyor: `spotify_ready` fixture'ı token yöneticisini
dependency override ile, katalog sağlayıcısını da `generations` modülünde monkeypatch
ile sahteliyor. Hattın kalite mantığı zaten `test_generation_pipeline.py`'de test
edildi; burada yalnızca endpoint'in kablolaması ve hata çevirisi doğrulanıyor.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_spotify_token_manager, get_wikidata_lookup
from app.api.v1 import generations as generations_module
from app.main import app
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.metadata.errors import MetadataUnavailable
from app.services.music.models import ProviderAlbum, ProviderTrack, TimeRange
from app.services.spotify.errors import SpotifyNotConnected, SpotifyReauthRequired
from tests.conftest import TEST_USER_ID
from tests.test_metadata_jit import FakeLookup

# `test_generation_pipeline.FakeCatalog` ile aynı yüzey (CatalogReader Protocol):
# hattın kalite mantığı orada test edildi, burada sadece kablolama doğrulanıyor.


# Sanatçı sayısı `max_tracks_per_artist` (2) ile birlikte playlist'in matematiksel
# tavanını belirliyor: 10 sanatçı × 2 = 20. Tavan istenen uzunlukların (12, 15)
# ÜSTÜNDE olmak zorunda — tek sanatçılı sahte katalogla tavan 2'ye iniyor ve
# "playlist_length motora ulaştı mı" sorusunu hiçbir iddia doğrulayamıyordu.
ARTIST_COUNT = 10
PLAYLIST_CEILING = ARTIST_COUNT * 2


class FakeCatalog:
    async def get_artist_albums(self, artist_id: str, *, limit: int = 20) -> list[ProviderAlbum]:
        return [
            ProviderAlbum(provider_id=f"al-{artist_id}", name="Albüm", album_type="album")
        ]

    async def get_album_tracks(self, album: ProviderAlbum) -> list[ProviderTrack]:
        artist_id = album.provider_id.removeprefix("al-")
        return [
            ProviderTrack(
                provider_id=f"t-{artist_id}-{i}",
                name=f"Parça {artist_id}-{i}",
                artist_names=[f"Sanatçı {artist_id}"],
                artist_provider_ids=[artist_id],
                album_name=album.name,
                album_type=album.album_type,
            )
            for i in range(5)
        ]

    async def get_saved_tracks(self, limit: int = 50) -> list[ProviderTrack]:
        return []

    async def search_tracks(self, query, limit: int, *, offset: int = 0) -> list[ProviderTrack]:
        return []


class FakeTokenManager:
    async def get_access_token(self, user_id: str) -> str:
        return "fake-access-token"


class FailingTokenManager:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def get_access_token(self, user_id: str) -> str:
        raise self._error


_PROFILE_SNAPSHOT = Snapshot(
    snapshot_type=SnapshotType.top_artists,
    time_range=TimeRange.medium_term,
    captured_at=datetime(2026, 8, 8, tzinfo=UTC),
    items=[
        SnapshotItem(
            rank=i + 1,
            weight=1.0 - i / (ARTIST_COUNT * 2),
            provider_artist_id=f"a{i + 1}",
            item_metadata={"name": f"Sanatçı a{i + 1}"},
        )
        for i in range(ARTIST_COUNT)
    ],
)


@pytest.fixture
def spotify_ready(monkeypatch: pytest.MonkeyPatch, repos) -> Iterator[None]:
    """Spotify bağlı, katalog sahte, dinleme verisi mevcut: gerçek hat uçtan uca çalışır."""
    _, _, _, snapshots = repos
    asyncio.run(snapshots.replace(TEST_USER_ID, "spotify", [_PROFILE_SNAPSHOT]))

    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager()
    monkeypatch.setattr(
        generations_module, "SpotifyCatalogProvider", lambda access_token, **kw: FakeCatalog()
    )
    yield
    app.dependency_overrides.pop(get_spotify_token_manager, None)


def test_create_generation_returns_real_playlist(
    client: TestClient, auth_headers: dict[str, str], spotify_ready: None
) -> None:
    resp = client.post(
        "/api/v1/generations",
        headers=auth_headers,
        json={"prompt": "Gece yürüyüşü için hüzünlü ama karanlık olmayan", "playlist_length": 15},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "completed"
    assert body["is_stub"] is False
    assert body["playlist"] is not None
    # Kesin eşitlik: istenen 15, sahte kataloğun tavanı 20. "> 0" iddiası
    # `playlist_length` motora hiç geçmese de geçerdi.
    assert len(body["playlist"]["items"]) == 15
    assert body["playlist"]["items"][0]["position"] == 1
    # Gerçek hat her zaman bir sağlayıcı parça kimliği taşır; stub bunu None bırakırdı.
    assert body["playlist"]["items"][0]["provider_track_id"] is not None


def test_generation_roundtrip(
    client: TestClient, auth_headers: dict[str, str], spotify_ready: None
) -> None:
    created = client.post(
        "/api/v1/generations",
        headers=auth_headers,
        json={"prompt": "sakin sabah"},
    ).json()
    gid = created["id"]

    fetched = client.get(f"/api/v1/generations/{gid}", headers=auth_headers)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == gid

    listed = client.get("/api/v1/generations", headers=auth_headers)
    assert listed.status_code == 200
    assert any(g["id"] == gid for g in listed.json())


def test_generation_requires_auth(client: TestClient) -> None:
    resp = client.post("/api/v1/generations", json={"prompt": "x"})
    assert resp.status_code == 401


def test_prompt_validation(client: TestClient, auth_headers: dict[str, str]) -> None:
    resp = client.post("/api/v1/generations", headers=auth_headers, json={"prompt": ""})
    assert resp.status_code == 422


# --- Spotify/hat hataları: servis katmanı fırlatır, endpoint 409/503'e çevirir --------


def test_create_generation_without_spotify_configured_returns_503(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """`client` fixture'ı Spotify anahtarı vermiyor: tokens dependency'si None döner."""
    response = client.post(
        "/api/v1/generations",
        json={"prompt": "gece yürüyüşü", "playlist_length": 10},
        headers=auth_headers,
    )

    assert response.status_code == 503
    assert "Spotify" in response.json()["detail"]


def test_create_generation_without_spotify_connection_returns_409(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Katalog yoksa sahte playlist döndürmüyoruz: hesap bağlı değilse açık hata."""
    app.dependency_overrides[get_spotify_token_manager] = lambda: FailingTokenManager(
        SpotifyNotConnected("bağlı değil")
    )
    try:
        response = client.post(
            "/api/v1/generations",
            json={"prompt": "gece yürüyüşü", "playlist_length": 10},
            headers=auth_headers,
        )
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)

    assert response.status_code == 409
    assert "Spotify" in response.json()["detail"]


def test_create_generation_reauth_required_returns_409(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    app.dependency_overrides[get_spotify_token_manager] = lambda: FailingTokenManager(
        SpotifyReauthRequired("izin sona erdi")
    )
    try:
        response = client.post(
            "/api/v1/generations",
            json={"prompt": "gece yürüyüşü", "playlist_length": 10},
            headers=auth_headers,
        )
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)

    assert response.status_code == 409
    assert "yeniden bağla" in response.json()["detail"]


def test_create_generation_without_listening_data_returns_409(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Hesap bağlı ama hiç senkron yapılmamış: `NoListeningData` 409'a çevrilir."""
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager()
    try:
        response = client.post(
            "/api/v1/generations",
            json={"prompt": "gece yürüyüşü", "playlist_length": 10},
            headers=auth_headers,
        )
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)

    assert response.status_code == 409
    assert "senkron" in response.json()["detail"]


# --- Faz 3: intent ve rate limit ---------------------------------------------------


def test_generation_without_key_gets_fallback_intent(
    client, auth_headers, spotify_ready: None
) -> None:
    """Anahtarsız `pnpm api:dev` çalışmaya devam eder (Faz 1'den beri süren ilke):
    interpreter None -> fallback intent, üretim yine 201."""
    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "hüzünlü bir şey"}
    )

    assert response.status_code == 201
    intent = response.json()["parsed_intent"]
    assert intent is not None
    assert intent["source"] == "fallback"
    assert intent["playlist_length"] == 25


def test_generation_with_interpreter_stores_llm_intent(
    client, auth_headers, spotify_ready: None
) -> None:
    from app.api.dependencies import get_prompt_interpreter
    from app.main import app
    from app.schemas.intent import IntensityCurve, IntensityShape, IntentSource, PromptIntent

    class FakeInterpreter:
        async def interpret(self, prompt: str, *, playlist_length: int) -> PromptIntent:
            return PromptIntent(
                semantic_tags={"melancholic": 0.9},
                intensity_curve=IntensityCurve(
                    start=0.2, end=0.6, shape=IntensityShape.gradual_rise
                ),
                discovery_ratio=0.5,
                familiarity_ratio=0.5,
                contexts=["late_night"],
                preferred_genres=[],
                excluded_genres=[],
                reference_artists=[],
                excluded_artists=[],
                playlist_length=12,
                source=IntentSource.openai,
            )

    app.dependency_overrides[get_prompt_interpreter] = lambda: FakeInterpreter()
    try:
        response = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "gece"}
        )
    finally:
        app.dependency_overrides.pop(get_prompt_interpreter, None)

    assert response.status_code == 201
    body = response.json()
    assert body["parsed_intent"]["source"] == "openai"
    assert body["parsed_intent"]["semantic_tags"] == {"melancholic": 0.9}
    # Intent'in uzunluğu hatta da geçiyor (kullanıcı prompt'ta sayı verdiyse kazanır).
    # Havuzun tavanı 20 olduğundan 12 gerçekten intent'ten geliyor: fallback (25) ya da
    # geçmeyen bir uzunluk 20 verirdi.
    assert len(body["playlist"]["items"]) == 12
    assert PLAYLIST_CEILING > 12, "tavan istenen uzunluğun üstünde olmalı, yoksa iddia boş"


def test_pipeline_metadata_is_logged_without_personal_data(
    client, auth_headers, spotify_ready: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Hattın teşhis verisinin tek tüketicisi log satırı; API şeması değişmiyor.

    Prompt metni loga girmemeli: `metadata` beyaz listeden geçiyor.
    """
    prompt = "gizli kalması gereken prompt metni"
    with caplog.at_level(logging.INFO, logger="app.api.v1.generations"):
        response = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": prompt}
        )

    assert response.status_code == 201
    lines = [r.getMessage() for r in caplog.records if "Üretim tamamlandı" in r.getMessage()]
    assert len(lines) == 1
    assert response.json()["id"] in lines[0]
    for key in (
        "spotify_calls",
        "budget_exhausted",
        "from_artist_catalog",
        "candidate_count",
        "tagged_candidate_ratio",
    ):
        assert key in lines[0]
    assert prompt not in lines[0]
    assert TEST_USER_ID not in lines[0]


# --- JIT zenginleştirme: üretim anında best-effort tamamlama (spec §4.4) -----------


class _FailingLookup:
    async def lookup(self, spotify_ids: list[str]) -> dict:
        raise MetadataUnavailable("Wikidata hızlı yolu kullanılamıyor")


def test_generation_jit_enriches_untagged_artists(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    metadata_repos,
) -> None:
    """Etiketsiz profil sanatçısı JIT ile etiketlenir ve motor etiketli aday görür.

    Kurgu: snapshot'ta sanatçı var, artist_metadata boş; WikidataLookupDep override'ı
    FakeLookup döndürür. POST /generations sonrası sanatçının etiketi repo'da kalıcı ve
    yanıt 201 (JIT üretimi düşürmedi).
    """
    from app.services.metadata.wikidata import SpotifyLookupResult

    artists, _ = metadata_repos
    lookup = FakeLookup({"a1": SpotifyLookupResult(mbid="m1", genres=["jazz"])})
    app.dependency_overrides[get_wikidata_lookup] = lambda: lookup
    try:
        response = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "gece yürüyüşü"}
        )
    finally:
        app.dependency_overrides.pop(get_wikidata_lookup, None)

    assert response.status_code == 201
    tags = asyncio.run(artists.tags_by_provider_id("spotify", ["a1"]))
    assert "a1" in tags


def test_generation_survives_jit_lookup_failure(
    client: TestClient, auth_headers: dict[str, str], spotify_ready: None
) -> None:
    """WikidataLookupDep override'ı MetadataUnavailable fırlatan lookup döndürür;
    üretim yine 201 döner (best-effort)."""
    app.dependency_overrides[get_wikidata_lookup] = lambda: _FailingLookup()
    try:
        response = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "gece yürüyüşü"}
        )
    finally:
        app.dependency_overrides.pop(get_wikidata_lookup, None)

    assert response.status_code == 201


def test_sixth_generation_in_a_minute_is_rate_limited(
    client, auth_headers, spotify_ready: None
) -> None:
    """LLM çağrısından ÖNCE kesilir: korunan şey maliyet."""
    for _ in range(5):
        ok = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "x"}
        )
        assert ok.status_code == 201

    blocked = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "x"}
    )

    assert blocked.status_code == 429
    assert "dakika" in blocked.json()["detail"]


def _create_generation(client: TestClient, headers: dict[str, str]) -> str:
    resp = client.post(
        "/api/v1/generations",
        headers=headers,
        json={"prompt": "silinecek liste", "playlist_length": 12},
    )
    assert resp.status_code == 201
    return resp.json()["id"]


def test_delete_generation_removes_it(
    client: TestClient, auth_headers: dict[str, str], spotify_ready: None
) -> None:
    generation_id = _create_generation(client, auth_headers)

    resp = client.delete(f"/api/v1/generations/{generation_id}", headers=auth_headers)

    assert resp.status_code == 204
    fetched = client.get(f"/api/v1/generations/{generation_id}", headers=auth_headers)
    assert fetched.status_code == 404
    listed = client.get("/api/v1/generations", headers=auth_headers).json()
    assert all(g["id"] != generation_id for g in listed)


def test_delete_missing_generation_404(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    resp = client.delete("/api/v1/generations/hic-yok", headers=auth_headers)

    assert resp.status_code == 404


def test_delete_foreign_generation_404_and_survives(
    client: TestClient, auth_headers: dict[str, str], spotify_ready: None
) -> None:
    """Başkasının kaydına DELETE 404 döner ve kayıt yerinde durur (varlık sızdırılmaz)."""
    from tests.conftest import make_token

    generation_id = _create_generation(client, auth_headers)
    foreign = {"Authorization": f"Bearer {make_token(sub='9b2c7d1a-5e3f-4a8b-b6c0-1d4e7f2a9c53')}"}

    resp = client.delete(f"/api/v1/generations/{generation_id}", headers=foreign)

    assert resp.status_code == 404
    survivor = client.get(f"/api/v1/generations/{generation_id}", headers=auth_headers)
    assert survivor.status_code == 200
