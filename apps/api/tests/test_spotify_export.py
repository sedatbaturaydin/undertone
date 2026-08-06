"""Spotify playlist yazımı.

Partilemenin **adaptörde** olduğu burada sabitleniyor: `PlaylistExporter` arayüzü tek
çağrıda tüm listeyi alıyor, Spotify'ın çağrı başına 100 URI sınırı bu dosyanın içinde
kalıyor. Sessizce kesilen bir playlist'in teşhisi zor olduğu için MVP tavanı (50) bugün
partilemeyi tetiklemese de test ediliyor.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.services.catalog.errors import TargetPlaylistMissing
from app.services.spotify.errors import SpotifyUnavailable
from app.services.spotify.export import SpotifyPlaylistExporter


def make_exporter(handler) -> SpotifyPlaylistExporter:
    return SpotifyPlaylistExporter("BQA-access", transport=httpx.MockTransport(handler))


def body_of(request: httpx.Request) -> dict:
    return json.loads(request.content.decode())


async def test_create_playlist_posts_to_me_endpoint() -> None:
    """`POST /v1/users/{id}/playlists` Şubat 2026'da kaldırıldı ve 403 veriyor.

    Canlı denemede doğrulandı: eski uç → 403, `/v1/me/playlists` → 201. Sahip kimliği
    artık parametre değil; Spotify token'dan çıkarıyor.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/me/playlists"
        assert body_of(request) == {
            "name": "Gece Yürüyüşü",
            "description": "Undertone tarafından üretildi.",
            "public": False,
        }
        return httpx.Response(201, json={"id": "playlist-1"})

    result = await make_exporter(handler).create_playlist(
        "Gece Yürüyüşü", "Undertone tarafından üretildi.", public=False
    )

    assert result == "playlist-1"


async def test_create_playlist_honours_public_flag() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert body_of(request)["public"] is True
        return httpx.Response(201, json={"id": "playlist-2"})

    await make_exporter(handler).create_playlist("t", "d", public=True)


async def test_create_playlist_failure_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    with pytest.raises(SpotifyUnavailable):
        await make_exporter(handler).create_playlist("t", "d", public=False)


async def test_replace_tracks_puts_single_batch_to_items_endpoint() -> None:
    """`.../tracks` Şubat 2026'da `.../items` olarak yeniden adlandırıldı.

    Canlı denemede doğrulandı: `PUT .../items` → 200, `POST .../items` → 201.
    """
    calls: list[tuple[str, str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, body_of(request)["uris"]))
        return httpx.Response(200, json={"snapshot_id": "snap-1"})

    await make_exporter(handler).replace_tracks("playlist-1", ["a", "b"])

    assert calls == [
        ("PUT", "/v1/playlists/playlist-1/items", ["spotify:track:a", "spotify:track:b"])
    ]


async def test_replace_tracks_splits_over_hundred() -> None:
    """İlk parti PUT (içeriği değiştirir), kalanlar POST (ekler)."""
    calls: list[tuple[str, str, int]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, len(body_of(request)["uris"])))
        return httpx.Response(201, json={"snapshot_id": "snap"})

    ids = [f"t{i}" for i in range(250)]
    await make_exporter(handler).replace_tracks("playlist-1", ids)

    assert calls == [
        ("PUT", "/v1/playlists/playlist-1/items", 100),
        ("POST", "/v1/playlists/playlist-1/items", 100),
        ("POST", "/v1/playlists/playlist-1/items", 50),
    ]


async def test_replace_tracks_with_empty_list_clears_playlist() -> None:
    calls: list[tuple[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, body_of(request)["uris"]))
        return httpx.Response(200, json={"snapshot_id": "snap"})

    await make_exporter(handler).replace_tracks("playlist-1", [])

    assert calls == [("PUT", [])]


async def test_replace_tracks_404_raises_neutral_missing_error() -> None:
    """Kullanıcı playlist'i Spotify'da silmiş olabilir; çağıran yenisini açacak.

    Orkestrasyon Spotify'ı bilmemeli, o yüzden sınırda nötr tipe çevriliyor.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"status": 404}})

    with pytest.raises(TargetPlaylistMissing):
        await make_exporter(handler).replace_tracks("gone", ["a"])


async def test_replace_tracks_500_raises_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={})

    with pytest.raises(SpotifyUnavailable):
        await make_exporter(handler).replace_tracks("playlist-1", ["a"])
