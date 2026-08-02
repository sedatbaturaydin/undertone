"""Capability probe testleri.

MVP.md §8.3 bağlantı sonrası kullanılabilir endpoint'lerin kaydedilmesini istiyor.
MVP.md §8.10 ise erişim değişikliğinin akışı kırmamasını: probe hatası bağlantıyı
düşürmemeli.
"""

from __future__ import annotations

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


def test_forbidden_endpoints_are_never_probed() -> None:
    """TECH_STACK §15.21: bu endpoint'lere bağımlılık eklenmez, probe da eklenmez."""
    probed = " ".join(path for path, _ in PROBES.values())

    for forbidden in FORBIDDEN_PATHS:
        assert forbidden not in probed


async def test_all_allowed_reports_true() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    result = await probe_capabilities(make_client(handler))

    assert set(result) == set(PROBES)
    assert all(entry["allowed"] is True for entry in result.values())


async def test_forbidden_endpoint_reports_false() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "top" in request.url.path:
            return httpx.Response(403, json={})
        return httpx.Response(200, json={})

    result = await probe_capabilities(make_client(handler))

    assert result["top_artists"] == {"allowed": False, "status": 403}
    assert result["search"]["allowed"] is True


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
