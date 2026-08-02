"""Yetkili Spotify Web API istemcisi.

Faz 2A'da yalnızca kimlik okuma ve capability probe var. Dinleme verisi metotları
2B'de eklenecek ve `MusicProvider` Protocol'ü o zaman bu sınıftan çıkarılacak — bugün
tek metotlu spekülatif bir arayüz olurdu (docs/TECH_STACK.md §15.3).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.services.spotify.errors import SpotifyUnavailable

API_BASE_URL = "https://api.spotify.com"

_TIMEOUT = httpx.Timeout(20.0)


@dataclass(frozen=True)
class SpotifyUser:
    id: str
    display_name: str | None


class SpotifyClient:
    def __init__(
        self,
        access_token: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._access_token = access_token
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self._access_token}"}
        if self._transport is not None:
            return httpx.AsyncClient(timeout=_TIMEOUT, transport=self._transport, headers=headers)
        if not self._prefer_ipv4:
            return httpx.AsyncClient(timeout=_TIMEOUT, headers=headers)
        return httpx.AsyncClient(
            timeout=_TIMEOUT,
            headers=headers,
            transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
        )

    async def get_current_user(self) -> SpotifyUser:
        try:
            async with self._client() as client:
                response = await client.get(f"{API_BASE_URL}/v1/me")
        except httpx.HTTPError as exc:
            raise SpotifyUnavailable("Spotify'a bağlanılamadı") from exc

        if response.status_code != httpx.codes.OK:
            raise SpotifyUnavailable("Spotify kullanıcı bilgisi alınamadı")

        payload = response.json()
        return SpotifyUser(id=payload["id"], display_name=payload.get("display_name"))

    async def probe(self, path: str, params: dict[str, str | int]) -> int:
        """Endpoint'in durum kodunu döndürür; ağ hatasında 0.

        Hata fırlatmıyor çünkü tek çağıranı capability probe'u ve orada her sonuç
        (erişilemedi dahil) kaydedilecek bir bilgi.
        """
        try:
            async with self._client() as client:
                response = await client.get(f"{API_BASE_URL}{path}", params=params)
        except httpx.HTTPError:
            return 0
        return response.status_code
