"""Yetkili Spotify Web API istemcisi.

Faz 2A'da yalnızca kimlik okuma ve capability probe var. Dinleme verisi metotları
2B'de eklenecek ve `MusicProvider` Protocol'ü o zaman bu sınıftan çıkarılacak — bugün
tek metotlu spekülatif bir arayüz olurdu (docs/TECH_STACK.md §15.3).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.services.spotify.errors import SpotifyForbidden, SpotifyNotFound, SpotifyUnavailable
from app.services.spotify.http import build_client, send_with_retry

API_BASE_URL = "https://api.spotify.com"


def _status_error(path: str, status_code: int) -> SpotifyUnavailable:
    """2xx dışı durumu hataya çevirir; 403 kalıcı erişim sorunu olarak ayrışır."""
    if status_code == httpx.codes.FORBIDDEN:
        return SpotifyForbidden(f"Spotify {path} çağrısını reddetti (403)")
    return SpotifyUnavailable(f"Spotify {path} çağrısı {status_code} döndü")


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
        return build_client(
            prefer_ipv4=self._prefer_ipv4,
            transport=self._transport,
            headers={"Authorization": f"Bearer {self._access_token}"},
        )

    async def get_current_user(self) -> SpotifyUser:
        response = await send_with_retry(
            self._client, lambda client: client.get(f"{API_BASE_URL}/v1/me")
        )
        if response.status_code != httpx.codes.OK:
            raise SpotifyUnavailable("Spotify kullanıcı bilgisi alınamadı")

        payload = response.json()
        return SpotifyUser(id=payload["id"], display_name=payload.get("display_name"))

    async def get_json(self, path: str, params: dict[str, str | int]) -> dict[str, Any]:
        """Yetkili GET; 429'da bir kez yeniden dener. 2xx dışı her şey SpotifyUnavailable."""
        response = await send_with_retry(
            self._client, lambda client: client.get(f"{API_BASE_URL}{path}", params=params)
        )
        if response.status_code != httpx.codes.OK:
            raise _status_error(path, response.status_code)
        return response.json()

    async def get_json_optional(
        self, path: str, params: dict[str, str | int]
    ) -> dict[str, Any] | None:
        """Yetkili GET; 404'te `None` döner.

        Ayrı metot: "katalogda yok" bir hata değil, cevaptır. `get_json`'ın davranışını
        değiştirmek 2A/2B'nin tüm çağrılarını etkilerdi.
        """
        response = await send_with_retry(
            self._client, lambda client: client.get(f"{API_BASE_URL}{path}", params=params)
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        if response.status_code != httpx.codes.OK:
            raise _status_error(path, response.status_code)
        return response.json()

    async def _write(
        self,
        method: str,
        path: str,
        body: dict[str, Any],
        expected: tuple[int, ...],
    ) -> dict[str, Any]:
        """Yetkili yazma; 429'da bir kez yeniden dener.

        429 "istek işlenmedi" demek, o yüzden POST'u yeniden denemek kopya oluşturmuyor.
        404 ayrı tipe çevriliyor: playlist yazımında doğru tepki hata değil, yenisini
        açmak.
        """
        response = await send_with_retry(
            self._client,
            lambda client: client.request(method, f"{API_BASE_URL}{path}", json=body),
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            raise SpotifyNotFound(f"Spotify {path} kaynağı bulunamadı")
        if response.status_code not in expected:
            raise _status_error(path, response.status_code)
        # Spotify bazı yazma uçlarında boş gövde döndürüyor; JSON bekleyen çağıran yok.
        if not response.content:
            return {}
        return response.json()

    async def post_json(
        self,
        path: str,
        body: dict[str, Any],
        *,
        expected: tuple[int, ...] = (httpx.codes.CREATED,),
    ) -> dict[str, Any]:
        return await self._write("POST", path, body, expected)

    async def put_json(
        self,
        path: str,
        body: dict[str, Any],
        *,
        expected: tuple[int, ...] = (httpx.codes.OK, httpx.codes.CREATED),
    ) -> dict[str, Any]:
        return await self._write("PUT", path, body, expected)

    async def probe_write(self, path: str, body: dict[str, Any]) -> int:
        """Yazma ucunun durum kodunu döndürür; ağ hatasında 0.

        Çağıran (capability probe) gövdeyi kasıtlı geçersiz kuruyor, yani buradan asla
        gerçek bir yazma çıkmıyor — sadece yetkinin reddedilip reddedilmediği ölçülüyor.
        """
        try:
            async with self._client() as client:
                response = await client.post(f"{API_BASE_URL}{path}", json=body)
        except httpx.HTTPError:
            return 0
        return response.status_code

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
