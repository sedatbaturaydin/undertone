"""Spotify OAuth token uçları.

Bu modül veritabanını ve FastAPI'yi bilmez; yalnızca HTTP konuşur. Authorization Code
with PKCE akışında code'u mobil alır, exchange burada yapılır — client_secret cihaza
inmesin diye (docs/TECH_STACK.md §7.2).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import httpx

from app.services.spotify.errors import (
    SpotifyAuthError,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)

AUTHORIZE_ENDPOINT = "https://accounts.spotify.com/authorize"
TOKEN_ENDPOINT = "https://accounts.spotify.com/api/token"

# Tek onay ekranında isteniyor: Spotify artımlı onayı iyi desteklemiyor ve ikinci kez
# sormak kullanıcıyı akışa geri sokar. Her scope'un hangi faz için olduğu
# docs/superpowers/specs/2026-08-02-faz2a-spotify-baglanti-design.md §5'te.
SCOPES = [
    "user-read-email",
    "user-top-read",
    "user-read-recently-played",
    "user-library-read",
    "playlist-modify-public",
    "playlist-modify-private",
]
SCOPE_VERSION = 1

# 20 sn: yavaş DNS çözümlemesi olan geliştirme makinelerinde 10 sn yetmiyordu
# (bkz. Settings.prefer_ipv4_egress ve app/services/auth/admin.py).
_TIMEOUT = httpx.Timeout(20.0)

# Rate limit'te tek yeniden deneme. Daha fazlası kullanıcıyı bekletir; token exchange
# kullanıcı akışının ortasında duruyor.
_MAX_RETRY_AFTER_SECONDS = 10.0


@dataclass(frozen=True)
class SpotifyTokens:
    access_token: str
    expires_in: int
    # Refresh akışında Spotify yeni bir refresh token vermeyebilir; o durumda eskisi
    # korunur, bu yüzden None olabilir.
    refresh_token: str | None = None
    scopes: list[str] = field(default_factory=list)


class SpotifyOAuthClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        prefer_ipv4: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._prefer_ipv4 = prefer_ipv4
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        if self._transport is not None:
            return httpx.AsyncClient(timeout=_TIMEOUT, transport=self._transport)
        if not self._prefer_ipv4:
            return httpx.AsyncClient(timeout=_TIMEOUT)
        # Yerel adresi IPv4'e bağlamak çözümlemeyi AF_INET'e indirger ve AAAA
        # sorgusunun zaman aşımını beklemekten kurtarır.
        return httpx.AsyncClient(
            timeout=_TIMEOUT,
            transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0"),
        )

    async def exchange_code(
        self, code: str, code_verifier: str, redirect_uri: str
    ) -> SpotifyTokens:
        return await self._post_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            },
            on_rejected=SpotifyAuthError("Yetkilendirme kodu geçersiz veya süresi dolmuş"),
        )

    async def refresh(self, refresh_token: str) -> SpotifyTokens:
        return await self._post_token(
            {"grant_type": "refresh_token", "refresh_token": refresh_token},
            on_rejected=SpotifyReauthRequired("Spotify bağlantısı yeniden kurulmalı"),
        )

    async def _post_token(self, data: dict[str, str], *, on_rejected: Exception) -> SpotifyTokens:
        response = await self._post_with_retry(data)

        if response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR:
            raise SpotifyUnavailable("Spotify şu anda yanıt vermiyor")
        if response.status_code != httpx.codes.OK:
            # Spotify'ın error_description'ı yanıta konmaz; kullanıcıya faydası yok ve
            # code parçası içerebilir (§7.3 token loglama yasağının ruhu).
            raise on_rejected

        payload = response.json()
        # Açık anotasyon: `or ""` ifadesi LiteralString'e daralıyor ve list[LiteralString]
        # invariant list[str] parametresine atanamıyor.
        scope: str = payload.get("scope") or ""
        return SpotifyTokens(
            access_token=payload["access_token"],
            expires_in=int(payload.get("expires_in", 3600)),
            refresh_token=payload.get("refresh_token"),
            scopes=scope.split(),
        )

    async def _post_with_retry(self, data: dict[str, str]) -> httpx.Response:
        attempt = 0
        while True:
            try:
                async with self._client() as client:
                    response = await client.post(
                        TOKEN_ENDPOINT,
                        data=data,
                        # Client credentials gövdede değil Basic auth başlığında:
                        # Spotify'ın önerdiği biçim ve secret gövdede dolaşmaz.
                        auth=(self._client_id, self._client_secret),
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                    )
            except httpx.HTTPError as exc:
                raise SpotifyUnavailable("Spotify'a bağlanılamadı") from exc

            if response.status_code != httpx.codes.TOO_MANY_REQUESTS:
                return response
            if attempt >= 1:
                raise SpotifyUnavailable("Spotify istek sınırına takıldı")

            attempt += 1
            await asyncio.sleep(_retry_after_seconds(response))


def _retry_after_seconds(response: httpx.Response) -> float:
    """Retry-After başlığını saniyeye çevirir; makul olmayan değerleri kırpar."""
    raw = response.headers.get("Retry-After", "1")
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 1.0
    return min(max(seconds, 0.0), _MAX_RETRY_AFTER_SECONDS)
