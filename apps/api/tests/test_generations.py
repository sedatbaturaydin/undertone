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

from app.api.dependencies import (
    get_artist_picker,
    get_playlist_curator,
    get_playlist_generator,
    get_spotify_token_manager,
    get_wikidata_lookup,
)
from app.api.v1 import generations as generations_module
from app.core.config import Settings, get_settings
from app.core.i18n import Msg, translate
from app.main import app
from app.schemas.listening import Snapshot, SnapshotItem, SnapshotType
from app.services.generation.budget import source_budget
from app.services.generation.candidates import candidate_config
from app.services.generation.llm_playlist import SuggestedTrack
from app.services.generation.steering import DEFAULT, Steering
from app.services.generation.taste_profile import TasteProfile
from app.services.llm.errors import PlaylistGenerationFailed
from app.services.metadata.errors import MetadataUnavailable
from app.services.music.models import ProviderAlbum, ProviderTrack, TimeRange
from app.services.recommendation.config import scoring_config
from app.services.spotify.errors import SpotifyNotConnected, SpotifyReauthRequired
from tests.conftest import TEST_USER_ID
from tests.test_metadata_jit import FakeLookup

# `test_generation_pipeline.FakeCatalog` ile aynı yüzey (CatalogReader Protocol):
# hattın kalite mantığı orada test edildi, burada sadece kablolama doğrulanıyor.


# Bu sahte katalogda kayıtlı/arama kaynakları KASITLI boş (get_saved_tracks,
# search_tracks): tavanı yalnızca deep-cut sanatçı sayısı belirliyor. Aşama 3'ten
# (V2 spec §9) beri bu sayı ARTIST_COUNT'tan değil, source_budget(discovery_ratio)'nın
# deep_cut tahsisinden geliyor — sabit "ARTIST_COUNT × 2" tavanı artık yanlış.
ARTIST_COUNT = 10


def _deep_cut_ceiling(discovery_ratio: float) -> int:
    """Bu testlerin sahte kataloğuyla erişilebilir azami playlist uzunluğu.

    `collect` deep_cut payını `capacity // per_artist_cost` sanatçıya böler
    (bkz. `candidates.py`); her sanatçı `max_tracks_per_artist` kotasına kadar
    parça verebilir. Tavan bu ikisinin çarpımı — istenen uzunluk bunun ALTINDA
    kalmalı, yoksa "playlist_length motora ulaştı mı" iddiası boş kalır.
    """
    config = candidate_config()
    allocations = source_budget(discovery_ratio, reference_count=0, config=config)
    per_artist_cost = 1 + int(config["albums_per_artist"])
    affordable_artists = min(allocations["deep_cut"] // per_artist_cost, ARTIST_COUNT)
    max_tracks_per_artist = int(scoring_config()["diversity"]["max_tracks_per_artist"])
    return affordable_artists * max_tracks_per_artist


class FakeCatalog:
    # Asama 5 (V2 spec §20) albüm kotasından (1 parça/albüm) önce tek albüm yeterliydi;
    # artık her sanatçıya `production albums_per_artist = 3` ayarına denk gelmek için
    # 3 farklı albüm veriyoruz — böylece albüm kotası bu testlerin odaklandığı sanatçı
    # kotasını maskelemez (farklı albümlerden alınan parçalar sanatçı kotasını doldurur).
    # Albüm başına TEK parça. Çok-parçalı-tek-albüm durumu
    # `test_pool_expansion_accounts_for_album_quota` ile kapsanıyor.
    async def get_artist_albums(self, artist_id: str, *, limit: int = 20) -> list[ProviderAlbum]:
        return [
            ProviderAlbum(provider_id=f"al-{artist_id}-{n}", name=f"Albüm {n}", album_type="album")
            for n in range(3)
        ]

    async def get_album_tracks(self, album: ProviderAlbum) -> list[ProviderTrack]:
        artist_id, _, album_index = album.provider_id.removeprefix("al-").rpartition("-")
        return [
            ProviderTrack(
                provider_id=f"t-{artist_id}-{album_index}",
                name=f"Parça {artist_id}-{album_index}",
                artist_names=[f"Sanatçı {artist_id}"],
                artist_provider_ids=[artist_id],
                album_name=album.name,
                album_type=album.album_type,
                # Arayüz meta satırı süreye bakıyor; sahte katalog da taşımalı ki
                # "duration_ms API yanıtına kadar geliyor mu" iddiası boş kalmasın.
                duration_ms=224_000,
            )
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
    # fallback_intent discovery_ratio'yu SABİT 0.3 veriyor (bu prompt interpreter'sız
    # düşüyor) → tavan _deep_cut_ceiling(0.3); istenen uzunluk bunun altında kalmalı.
    requested_length = 10
    assert requested_length < _deep_cut_ceiling(0.3)
    resp = client.post(
        "/api/v1/generations",
        headers=auth_headers,
        json={
            "prompt": "Gece yürüyüşü için hüzünlü ama karanlık olmayan",
            "playlist_length": requested_length,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "completed"
    assert body["is_stub"] is False
    assert body["playlist"] is not None
    # Kesin eşitlik: istenen değer tavanın altında kalıyor. "> 0" iddiası
    # `playlist_length` motora hiç geçmese de geçerdi.
    assert len(body["playlist"]["items"]) == requested_length
    assert body["playlist"]["items"][0]["position"] == 1
    # Gerçek hat her zaman bir sağlayıcı parça kimliği taşır; stub bunu None bırakırdı.
    assert body["playlist"]["items"][0]["provider_track_id"] is not None
    # spec: arayuz-yenileme §6 — süre sağlayıcıdan API yanıtına kadar gelmeli,
    # yoksa playlist ekranı "1 sa 34 dk"yı hiç gösteremez.
    assert body["playlist"]["items"][0]["duration_ms"] == 224_000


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
    # Anahtara karşı iddia: bu mesaj 2026-09-05'te `integrations` ucundakiyle
    # BİRLEŞTİRİLDİ (aynı koşul, aynı cümle) ve alt dizge iddiası benzer ama
    # yanlış bir mesajla sessizce geçerdi.
    assert response.json()["detail"] == translate("tr", Msg.SPOTIFY_RECONNECT)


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
                # 0.0: deep_cut payı azami düzeyde ki tavan (_deep_cut_ceiling) 12'nin
                # rahatça üstünde kalsın.
                discovery_ratio=0.0,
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
    # Tavan (discovery_ratio=0.0 → _deep_cut_ceiling) 12'nin üstünde olduğundan 12
    # gerçekten intent'ten geliyor: fallback (25) ya da tavana çarpan bir uzunluk
    # başka bir değer verirdi.
    assert len(body["playlist"]["items"]) == 12
    assert _deep_cut_ceiling(0.0) > 12, "tavan istenen uzunluğun üstünde olmalı, yoksa iddia boş"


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
        "from_deep_cut",
        "candidate_count",
        "tagged_candidate_ratio",
        # V2 spec §28: nihai kaynak dağılımı üretim loguna ulaşmalı (final inceleme
        # Fix 1) — dict değerler beyaz listeye eklenip JSON'a çevrilerek loglanıyor.
        "allocations",
        "final_source_distribution",
        "album_quota_skipped",
        "source_cap_relaxed",
    ):
        assert key in lines[0]
    assert prompt not in lines[0]
    assert TEST_USER_ID not in lines[0]


def test_loggable_metadata_serializes_whitelisted_dicts_only() -> None:
    """`allocations`/`final_source_distribution` JSON'a çevrilip loglanır; beyaz
    listede olmayan rastgele bir sözlük alanı yine de düşürülür (gizlilik ilkesi
    korunuyor — bkz. `_LOGGED_METADATA_KEYS` üstündeki yorum)."""
    from app.api.v1.generations import _loggable_metadata

    metadata: dict[str, object] = {
        "allocations": {"wildcard": 14, "deep_cut": 16},
        "final_source_distribution": {"user_saved": 1, "wildcard": 3},
        "candidate_count": 5,
        "some_other_dict": {"secret": "should-not-leak"},
    }

    result = _loggable_metadata(metadata)

    assert result["allocations"] == '{"deep_cut": 16, "wildcard": 14}'
    assert result["final_source_distribution"] == '{"user_saved": 1, "wildcard": 3}'
    assert result["candidate_count"] == 5
    assert "some_other_dict" not in result


def test_llm_measurement_fields_survive_the_whitelist() -> None:
    """Hat bir ölçüm alanı üretip beyaz listeye eklenmezse sessizce düşer ve Faz 0
    ölçüm turu kör kalır (V2 spec §3). Alan adları `llm_pipeline.py` ile birebir."""
    from app.api.v1.generations import _loggable_metadata

    metadata: dict[str, object] = {
        "tekil_sanatci": 13,
        "tekil_album": 20,
        "uretim_ms": 11_800,
        "cozumleme_ms": 2_400,
        "katalog_ms": 900,
        "tanidik_orani": 0.24,
        # V2 hattı: red kırılımı, havuz gecikme sayaçları ve token (§21, §22).
        "atilan_tekrar": 1,
        "atilan_album_kotasi": 2,
        "atilan_sanatci_kotasi": 3,
        "atilan_tanidik_tavani": 0,
        "sanatci_yavas": 1,
        "sanatci_atlandi": 0,
        "llm_girdi_token": 4900,
        "llm_cikti_token": 294,
    }

    assert _loggable_metadata(metadata) == metadata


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


# --- Task 8: PLAYLIST_ENGINE bayragi -----------------------------------------------
#
# Kontrolör kararı (Ruling 3): brief'in taslak testi iki hata içeriyordu — bağımlılık
# geçersiz kılması `app.api.dependencies.get_playlist_generator` üzerinden yapılmalı
# (bu fonksiyon `generations` modülünde tanımlı değil), ve `get_settings`
# `app.core.config`'te. Üçüncü ve en önemlisi: bu görev varsayılanı `llm` yaptığı
# için bayrağı açıkça kurmayan bir `scoring` testi anahtarsızlığı ölçerdi, bayrağın
# işlediğini değil. Bu yüzden her iki motor testi de bayrağı `app.dependency_overrides`
# ile AÇIKÇA kuruyor.


class _StubGenerator:
    """`generations` uç noktasına enjekte edilen sahte üretici — ağa çıkmaz."""

    def __init__(self, tracks: list[SuggestedTrack], error: Exception | None = None) -> None:
        self._tracks = tracks
        self._error = error
        self.called = False

    async def generate(
        self, prompt: str, profile: TasteProfile, *, count: int
    ) -> list[SuggestedTrack]:
        self.called = True
        if self._error is not None:
            raise self._error
        return self._tracks


def _engine_settings(playlist_engine: str) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="development",
        playlist_engine=playlist_engine,  # type: ignore[arg-type]
    )


def test_playlist_engine_rejects_unknown_value() -> None:
    """Bulgu 5 (final inceleme, minör): `PLAYLIST_ENGINE=LLM` (büyük harf) ya da bir
    yazım hatası eskiden sessizce `scoring`e düşüyordu -- `str` alan hiçbir şeyi
    reddetmiyordu. `Literal["llm", "scoring"]` boot anında pydantic doğrulaması ister."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        _engine_settings("LLM")


@pytest.fixture
def use_llm_engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Bayrağı açıkça `llm`e alır. `app.dependency_overrides` üzerinden `get_settings`
    geçersiz kılınıyor — `conftest.client` zaten kendi ayar nesnesini aynı yolla
    veriyor, ayar nesnesine `monkeypatch.setattr` YAPILMIYOR (Ruling 3)."""
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: _engine_settings("llm"))
    yield


@pytest.fixture
def use_scoring_engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Bayrağı açıkça `scoring`e alır: varsayılan artık `llm` olduğu için bunu
    belirtmeden geçen bir test bayrağın işlediğini değil anahtarsızlığı ölçerdi
    (Ruling 3)."""
    monkeypatch.setitem(
        app.dependency_overrides, get_settings, lambda: _engine_settings("scoring")
    )
    yield


def test_llm_engine_skips_the_scoring_pipeline(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    use_llm_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`parsed_intent` None kalır: yorumlayıcı bu yolda hiç çağrılmıyor (spec §2)."""
    generator = _StubGenerator([SuggestedTrack(title="Bobby", artist="Alex G")])
    monkeypatch.setitem(app.dependency_overrides, get_playlist_generator, lambda: generator)

    def _explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("skorlama motoru çağrılmamalıydı")

    monkeypatch.setattr(generations_module, "run_pipeline", _explode)

    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "umutlu sarkilar"}
    )

    assert response.status_code == 201
    assert generator.called
    assert response.json()["parsed_intent"] is None


def test_scoring_engine_flag_keeps_the_old_path(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    use_scoring_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Geri dönüş yolu: bayrak `scoring` iken davranış birebir eski hali.

    Sahte üretici enjekte edilse BİLE çağrılmamalı — bu, bayrağın gerçekten
    skorlama yoluna dallandığını kanıtlar (anahtarsızlık değil, Ruling 3)."""
    generator = _StubGenerator([SuggestedTrack(title="Bobby", artist="Alex G")])
    monkeypatch.setitem(app.dependency_overrides, get_playlist_generator, lambda: generator)

    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "umutlu sarkilar"}
    )

    assert response.status_code == 201
    assert not generator.called
    # Eski yol intent üretir; yeni yol üretmez. Ayrımın tek görünür işareti bu.
    assert response.json()["parsed_intent"] is not None


def test_generation_failure_becomes_502(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    use_llm_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Boş playlist sessiz başarısızlık olurdu; hata kullanıcıya görünür."""
    generator = _StubGenerator([], error=PlaylistGenerationFailed("ConnectError"))
    monkeypatch.setitem(app.dependency_overrides, get_playlist_generator, lambda: generator)

    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "umutlu sarkilar"}
    )

    assert response.status_code == 502


# --- Fix round 1 (kontrolör bulgusu): JIT zenginleştirme yalnızca skorlama yolunda ---
#
# `tags_by_artist`/`confidence_by_artist` ve olası `jit_enrich` ağ turu yalnızca
# `run_pipeline`e gidiyor; `run_llm_pipeline` bunlara hiç ihtiyaç duymuyor. Bu blok
# LLM yolunda da koşarsa (üretimde `jit_enrichment_enabled` varsayılan `True`),
# sonucu atılan gerçek bir Wikidata ağ turu olur ve spec §4'ün dar gecideği daha da
# kötüleşir. `conftest` paket geneli JIT'i kapattığı (`JIT_ENRICHMENT_ENABLED=false`)
# için bu, bayrak testlerinde görünmez -- bu yüzden `jit_enrich`i doğrudan sahteleyip
# çağrılıp çağrılmadığını iddia ediyoruz.


def test_llm_engine_skips_jit_enrichment(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    use_llm_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LLM yolu sanatçı etiketlerine hiç bakmıyor (spec §2): JIT zenginleştirme
    (Wikidata ağ turu) bu yolda hiç çağrılmamalı."""
    generator = _StubGenerator([SuggestedTrack(title="Bobby", artist="Alex G")])
    monkeypatch.setitem(app.dependency_overrides, get_playlist_generator, lambda: generator)
    monkeypatch.setitem(app.dependency_overrides, get_wikidata_lookup, lambda: FakeLookup())

    calls: list[object] = []

    async def _spy_jit_enrich(missing: object, artists: object, *, lookup: object) -> set[str]:
        calls.append(missing)
        return set()

    monkeypatch.setattr(generations_module, "jit_enrich", _spy_jit_enrich)

    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "umutlu sarkilar"}
    )

    assert response.status_code == 201
    assert calls == []


# --- Bulgu 1 (final whole-branch incelemesi): LLM yolu dinleme verisi koruması ------
#
# Skorlama yolu snapshot yoksa `NoListeningData` fırlatır (pipeline.py) ve 409'a
# çevrilir. LLM yolunun eşdeğeri yoktu: `stored == []` doğrudan `build_taste_profile([])`e
# gidiyor, boş profil üretiyor ve model 30 parçayı hiçbir şey bilmeden uyduruyor —
# çıktı sessizce "doğru" görünüyor (spec §3.1: "Snapshot yoksa ... mevcut akışın
# verdiği hata korunur").


def test_llm_engine_without_listening_data_returns_409(
    client: TestClient,
    auth_headers: dict[str, str],
    use_llm_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hesap bağlı ama hiç senkron yapılmamış, motor `llm`: aynı 409 korunmalı."""
    generator = _StubGenerator([SuggestedTrack(title="Bobby", artist="Alex G")])
    monkeypatch.setitem(app.dependency_overrides, get_playlist_generator, lambda: generator)
    app.dependency_overrides[get_spotify_token_manager] = lambda: FakeTokenManager()
    try:
        response = client.post(
            "/api/v1/generations",
            headers=auth_headers,
            json={"prompt": "gece yürüyüşü", "playlist_length": 10},
        )
    finally:
        app.dependency_overrides.pop(get_spotify_token_manager, None)

    assert response.status_code == 409
    assert "senkron" in response.json()["detail"]
    # Guard LLM çağrısından ÖNCE devrede: uydurma playlist üretilmemeli.
    assert not generator.called


def test_llm_engine_without_generator_logs_downgrade_warning(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    use_llm_engine: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Bulgu 4 (final inceleme, minör): `PLAYLIST_ENGINE=llm` ama OpenAI anahtarı yok
    -> `get_playlist_generator` None döner ve endpoint sessizce skorlama motoruna
    düşer. Canlıda görünen semptom "playlist'ler yine kötüleşti" oluyor, hiçbir log
    satırı sebebi göstermiyor. `get_playlist_generator` override edilmiyor: gerçek
    dependency, conftest'in boşalttığı OPENAI_API_KEY ile None dönüyor (Bulgu 6)."""
    with caplog.at_level(logging.WARNING, logger="app.api.v1.generations"):
        response = client.post(
            "/api/v1/generations", headers=auth_headers, json={"prompt": "umutlu sarkilar"}
        )

    assert response.status_code == 201
    # Skorlama yoluna düştüğünün kanıtı: bu yol intent üretir, LLM yolu üretmez.
    assert response.json()["parsed_intent"] is not None
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("llm" in w and "skorlama" in w for w in warnings), warnings


def test_scoring_engine_still_runs_jit_enrichment(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    use_scoring_engine: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Karşılaştırma: bayrak `scoring` iken JIT zenginleştirme hâlâ çalışır -- yalnızca
    LLM yolu atlamalı, bu bir genel regresyon olmamalı."""
    monkeypatch.setitem(app.dependency_overrides, get_wikidata_lookup, lambda: FakeLookup())

    calls: list[object] = []

    async def _spy_jit_enrich(missing: object, artists: object, *, lookup: object) -> set[str]:
        calls.append(missing)
        return set()

    monkeypatch.setattr(generations_module, "jit_enrich", _spy_jit_enrich)

    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "umutlu sarkilar"}
    )

    assert response.status_code == 201
    assert len(calls) == 1


# --- V2: llm_v2 bayragi (V2 spec §11) --------------------------------------------


class _StubPicker:
    """V2 pass 1 sahtesi: sanatçı adı döndürür, ağa çıkmaz."""

    def __init__(self, names: list[str]) -> None:
        self._names = names
        self.called = False
        self.profile: object | None = None
        # Yeniden üretme testleri buradan okuyor: uç varyantı gerçekten pass 1'e
        # taşıyor mu (spec 2026-08-29 §6)?
        self.steering: Steering | None = None

    async def pick(self, prompt: str, profile: object, *, count: int, steering=DEFAULT):
        from app.services.generation.llm_artists import ArtistPick, PickedArtist

        self.called = True
        self.steering = steering
        # Uçtan uca kaçınma testi profili buradan okuyor: uç, geri bildirimi
        # gerçekten pass 1'e taşıyor mu?
        self.profile = profile
        return ArtistPick(artists=[PickedArtist(name=n) for n in self._names], plan="yol")


class _StubCurator:
    def __init__(self, selection: list[str]) -> None:
        self._selection = selection
        self.called = False
        self.steering: Steering | None = None
        self.rows: list = []

    async def curate(
        self,
        prompt: str,
        plan: str,
        rows: list,
        *,
        count: int,
        steering=DEFAULT,
        artist_guidance=None,
    ):
        from app.services.generation.llm_curator import CurationResult

        self.called = True
        self.steering = steering
        self.rows = list(rows)
        return CurationResult(
            selected=[cid for cid in self._selection if cid in {r.id for r in rows}]
        )


class _SearchingCatalog:
    """`search_tracks` gerçek parça döndürüyor; V2'nin havuz kaynağı bu."""

    async def search_tracks(self, query, limit: int, *, offset: int = 0):
        if query.artist_name != "Slow Pulp":
            return []
        return [
            ProviderTrack(
                provider_id="sp-1",
                name="At Home",
                artist_names=["Slow Pulp"],
                artist_provider_ids=["a-slowpulp"],
                album_name="Moveys",
                album_type="album",
                duration_ms=210_000,
            )
        ]

    async def get_tracks(self, provider_ids: list[str]) -> dict[str, ProviderTrack]:
        raise AssertionError("V2 yolunda get_tracks çağrılmamalıydı")


def test_llm_v2_engine_uses_the_catalog_pool_and_skips_the_resolver(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """V2'nin var oluş sebebi: parça adı çözümlemesi YOK.

    `TrackResolver` çağrılırsa test patlar — V1'de uydurma parça adları bu yoldan
    geçip çözülmezliği %60'a çıkarıyordu (V2 spec §13.2)."""
    monkeypatch.setitem(
        app.dependency_overrides, get_settings, lambda: _engine_settings("llm_v2")
    )
    picker = _StubPicker(["Slow Pulp"])
    curator = _StubCurator(["c01"])
    monkeypatch.setitem(app.dependency_overrides, get_artist_picker, lambda: picker)
    monkeypatch.setitem(app.dependency_overrides, get_playlist_curator, lambda: curator)
    monkeypatch.setattr(
        generations_module, "SpotifyCatalogProvider", lambda access_token, **kw: _SearchingCatalog()
    )

    def _explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("V2 yolunda çağrılmamalıydı")

    monkeypatch.setattr(generations_module, "run_pipeline", _explode)
    monkeypatch.setattr(generations_module, "TrackResolver", _explode)

    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "sisli bir sey"}
    )

    assert response.status_code == 201
    body = response.json()
    assert picker.called
    assert curator.called
    # Yorumlayıcı bu yolda da çağrılmıyor.
    assert body["parsed_intent"] is None
    items = body["playlist"]["items"]
    assert [i["track_name"] for i in items] == ["At Home"]
    assert items[0]["provider_track_id"] == "sp-1"


def test_llm_v2_without_picker_falls_back_to_scoring(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Anahtarsız kurulumda sessiz düşüş teşhis edilebilir olmalı (V1 Bulgu 4 ile
    aynı gerekçe): bayrak `llm_v2` ama seçici yoksa skorlama yolu koşar."""
    monkeypatch.setitem(
        app.dependency_overrides, get_settings, lambda: _engine_settings("llm_v2")
    )
    monkeypatch.setitem(app.dependency_overrides, get_artist_picker, lambda: None)

    response = client.post(
        "/api/v1/generations", headers=auth_headers, json={"prompt": "umutlu sarkilar"}
    )

    assert response.status_code == 201
    # Eski yol intent üretir; V2 üretmez. Ayrımın tek görünür işareti bu.
    assert response.json()["parsed_intent"] is not None


def test_generation_carries_the_users_avoided_artists_into_pass_one(
    client: TestClient,
    auth_headers: dict[str, str],
    spotify_ready: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Geri bildirim uçtan uca motora ulaşıyor mu?

    Süzgeç ve istem bloğu ayrıca test ediliyor (`test_generation_llm_pipeline_v2`,
    `test_generation_taste_profile`), ama ikisi de UCUN veriyi taşıdığını
    kanıtlamıyor: repo okuması unutulsaydı üç dosyanın testleri de yeşil kalırdı.
    """
    monkeypatch.setitem(
        app.dependency_overrides, get_settings, lambda: _engine_settings("llm_v2")
    )
    picker = _StubPicker(["Slow Pulp"])
    curator = _StubCurator(["c01"])
    monkeypatch.setitem(app.dependency_overrides, get_artist_picker, lambda: picker)
    monkeypatch.setitem(app.dependency_overrides, get_playlist_curator, lambda: curator)
    monkeypatch.setattr(
        generations_module, "SpotifyCatalogProvider", lambda access_token, **kw: _SearchingCatalog()
    )

    # Önce gerçek bir tur koş, sonra listedeki parçaya "daha az öner" işareti koy.
    client.post("/api/v1/generations", headers=auth_headers, json={"prompt": "ilk tur"})
    first = client.get("/api/v1/generations", headers=auth_headers).json()[0]
    marked = client.put(
        f"/api/v1/playlists/{first['playlist']['id']}/items/1/feedback",
        headers=auth_headers,
        json={"value": "less_artist"},
    )
    assert marked.status_code == 200

    client.post("/api/v1/generations", headers=auth_headers, json={"prompt": "ikinci tur"})

    assert picker.profile is not None
    assert picker.profile.avoided_artists == ["Slow Pulp"]  # type: ignore[attr-defined]


def test_tier_and_verdict_fields_survive_the_whitelist() -> None:
    """Hat bir ölçüm alanı üretip beyaz listeye eklenmezse SESSİZCE düşer ve alan
    hiçbir yere ulaşmaz — tam olarak bu dosyanın reddettiği sessiz kayıp.

    Kademe kırılımı ve üçlü yargı sayaçları bu turun eklediği alanlar; hepsi
    sayısal, beyaz listenin gizlilik amacı korunuyor."""
    from app.api.v1.generations import _loggable_metadata

    metadata: dict[str, object] = {
        "capa_sayisi": 5,
        "kesif_sayisi": 19,
        "capa_katalog_basarili": 4,
        "kesif_katalog_basarili": 17,
        "denetim_saglam": 18,
        "denetim_kabul": 5,
        "denetim_kirik": 2,
    }

    assert _loggable_metadata(metadata) == metadata
