"""Capability probe testleri.

MVP.md §8.3 bağlantı sonrası kullanılabilir endpoint'lerin kaydedilmesini istiyor.
MVP.md §8.10 ise erişim değişikliğinin akışı kırmamasını: probe hatası bağlantıyı
düşürmemeli.

2D'nin dersi burada sabitleniyor: probe artık export'un dayandığı uçları da kapsıyor
ve yazma probe'u **asla gerçek bir playlist oluşturamayacak** şekilde kurulu.
"""

from __future__ import annotations

import json

import httpx

from app.services.spotify.capabilities import PROBES, probe_capabilities
from app.services.spotify.client import SpotifyClient

FORBIDDEN_PATHS = (
    "audio-features",
    "audio-analysis",
    "recommendations",
    "related-artists",
)


def make_client(handler) -> SpotifyClient:
    return SpotifyClient(access_token="BQA-access", transport=httpx.MockTransport(handler))


def default_handler(request: httpx.Request) -> httpx.Response:
    """Erişimi tam bir hesabın davranışı: okumalar 200, geçersiz yazma gövdesi 400."""
    if request.method == "POST":
        return httpx.Response(400, json={"error": {"status": 400, "message": "Missing name"}})
    return httpx.Response(200, json={})


def test_forbidden_endpoints_are_never_probed() -> None:
    """TECH_STACK §15.21: bu endpoint'lere bağımlılık eklenmez, probe da eklenmez."""
    probed = " ".join(p.path for p in PROBES.values())

    for forbidden in FORBIDDEN_PATHS:
        assert forbidden not in probed


def test_export_endpoints_are_probed() -> None:
    """2D'nin dersi: kullanılan uç problanmazsa erişim kaybı export anında patlar."""
    assert "track_read" in PROBES
    assert "playlist_write" in PROBES
    assert PROBES["playlist_write"].method == "POST"


def test_write_probe_body_can_never_create_a_playlist() -> None:
    """Probe gövdesi kasıtlı geçersiz: `name` alanı asla bulunmamalı.

    `name` eklenirse probe her bağlantıda gerçek bir playlist oluşturur — bu test o
    hatayı derlemeden yakalar.
    """
    body = PROBES["playlist_write"].body or {}
    assert "name" not in body


async def test_all_allowed_reports_true() -> None:
    result = await probe_capabilities(make_client(default_handler))

    assert set(result) == set(PROBES)
    assert all(entry["allowed"] is True for entry in result.values())


async def test_forbidden_endpoint_reports_false() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "top" in request.url.path:
            return httpx.Response(403, json={})
        return default_handler(request)

    result = await probe_capabilities(make_client(handler))

    assert result["top_artists"] == {"allowed": False, "status": 403}
    assert result["search"]["allowed"] is True


async def test_forbidden_write_reports_false() -> None:
    """Şubat 2026 senaryosu: playlist yazma ucu 403 veriyor, bağlantıda görünmeli."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(403, json={"error": {"status": 403}})
        return default_handler(request)

    result = await probe_capabilities(make_client(handler))

    assert result["playlist_write"] == {"allowed": False, "status": 403}


async def test_write_probe_sends_invalid_body_and_created_counts_as_anomaly() -> None:
    """201 'izin var' sayılmıyor: boş gövdeden playlist oluştuysa bir şey ciddi değişti."""
    seen_bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            seen_bodies.append(json.loads(request.content.decode()))
            return httpx.Response(201, json={"id": "beklenmedik"})
        return default_handler(request)

    result = await probe_capabilities(make_client(handler))

    assert seen_bodies == [{}]
    assert result["playlist_write"] == {"allowed": False, "status": 201}


async def test_track_read_missing_track_still_counts_as_allowed() -> None:
    """Ölçülen şey parçanın varlığı değil uca erişim: 404 erişim kanıtıdır."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/v1/tracks/"):
            return httpx.Response(404, json={"error": {"status": 404}})
        return default_handler(request)

    result = await probe_capabilities(make_client(handler))

    assert result["track_read"] == {"allowed": True, "status": 404}


async def test_network_failure_reports_status_zero() -> None:
    """Ağ hatası bağlantıyı düşürmemeli; yetenek 'bilinmiyor' olarak işaretlenir."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("zaman aşımı")

    result = await probe_capabilities(make_client(handler))

    assert all(entry == {"allowed": False, "status": 0} for entry in result.values())


async def test_get_current_user_returns_identity() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer BQA-access"
        return httpx.Response(200, json={"id": "spotify-user-1", "display_name": "Sedat"})

    user = await make_client(handler).get_current_user()

    assert user.id == "spotify-user-1"
    assert user.display_name == "Sedat"
