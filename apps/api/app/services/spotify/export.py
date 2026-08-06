"""Spotify playlist yazımı.

Uçlar Şubat 2026 migrasyonuna göre: `POST /v1/me/playlists` ve
`PUT|POST /v1/playlists/{id}/items`.

**Eski adresler artık 403 döndürüyor.** `POST /v1/users/{user_id}/playlists` kaldırıldı
(karşılığı `/v1/me/playlists`) ve `.../tracks` uçları `.../items` olarak yeniden
adlandırıldı. Canlı denemede eski adresler 403, yenileri 201/200 döndürdü. Kaynak:
developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide

Playlist sahibi kimliği **artık gerekmiyor**: `/v1/me/playlists` sahibi token'dan
çıkarıyor.

404, sınırda `TargetPlaylistMissing`'e çevriliyor: orkestrasyon Spotify'ı bilmemeli.
"""

from __future__ import annotations

import httpx

from app.services.catalog.errors import TargetPlaylistMissing
from app.services.spotify.client import SpotifyClient
from app.services.spotify.errors import SpotifyNotFound

# Spotify'ın çağrı başına URI tavanı. MVP playlist tavanı 50, yani bugün tetiklenmiyor;
# yine de uygulanıyor çünkü sessizce kesilen bir playlist'in teşhisi zor.
PLAYLIST_WRITE_BATCH = 100


class SpotifyPlaylistExporter:
    def __init__(
        self,
        access_token: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = SpotifyClient(access_token, prefer_ipv4=prefer_ipv4, transport=transport)

    async def create_playlist(self, title: str, description: str, *, public: bool) -> str:
        payload = await self._client.post_json(
            "/v1/me/playlists",
            {"name": title, "description": description, "public": public},
        )
        return str(payload["id"])

    async def replace_tracks(self, playlist_id: str, provider_track_ids: list[str]) -> None:
        """İçeriği verilen listeyle değiştirir.

        İlk parti `PUT`: mevcut içeriği siler, yani butona ikinci basış kopya
        oluşturmuyor. Kalan partiler `POST` ile ekleniyor — `PUT` her çağrıda baştan
        yazacağı için ikinci parti birincisini silerdi.
        """
        uris = [f"spotify:track:{i}" for i in provider_track_ids]
        batches = [
            uris[start : start + PLAYLIST_WRITE_BATCH]
            for start in range(0, len(uris), PLAYLIST_WRITE_BATCH)
        ] or [[]]

        try:
            await self._client.put_json(f"/v1/playlists/{playlist_id}/items", {"uris": batches[0]})
            for batch in batches[1:]:
                await self._client.post_json(
                    f"/v1/playlists/{playlist_id}/items", {"uris": batch}
                )
        except SpotifyNotFound as exc:
            raise TargetPlaylistMissing(playlist_id) from exc
