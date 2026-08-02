"""Geçerli Spotify access token'ının tek kaynağı.

Her Spotify çağrısı token'ı buradan alır; yenileme mantığı istemcilere dağılmaz.
2A'da HTTP çağıranı yok — ilk kullanıcısı 2B'nin dinleme verisi senkronizasyonu.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol

from app.core.crypto import TokenCipher
from app.repositories.protocols import StreamingConnectionRepository
from app.services.spotify.errors import SpotifyNotConnected, SpotifyReauthRequired
from app.services.spotify.oauth import SpotifyTokens

PROVIDER = "spotify"

# Süresine bu kadar kalan token yenilenir: istek yola çıktıktan sonra sona ermesin.
_EXPIRY_SKEW = timedelta(seconds=60)


class _Refresher(Protocol):
    async def refresh(self, refresh_token: str) -> SpotifyTokens: ...


class SpotifyTokenManager:
    def __init__(
        self,
        connections: StreamingConnectionRepository,
        cipher: TokenCipher,
        oauth: _Refresher,
    ) -> None:
        self._connections = connections
        self._cipher = cipher
        self._oauth = oauth

    async def get_access_token(self, user_id: str) -> str:
        connection = await self._connections.get(user_id, PROVIDER)
        if connection is None or not connection.is_active:
            raise SpotifyNotConnected("Spotify hesabı bağlı değil")
        if connection.encrypted_refresh_token is None:
            raise SpotifyNotConnected("Spotify hesabı bağlı değil")

        if (
            connection.encrypted_access_token is not None
            and connection.access_token_expires_at is not None
            and connection.access_token_expires_at - _EXPIRY_SKEW > datetime.now(UTC)
        ):
            return self._cipher.decrypt(connection.encrypted_access_token)

        refresh_token = self._cipher.decrypt(connection.encrypted_refresh_token)
        try:
            tokens = await self._oauth.refresh(refresh_token)
        except SpotifyReauthRequired:
            # Refresh token artık geçersiz; saklamaya devam etmenin faydası yok ve
            # kullanıcıya "yeniden bağlan" diyebilmemiz için durumu kaydetmeliyiz.
            await self._connections.mark_disconnected(user_id, PROVIDER)
            raise

        expires_at = datetime.now(UTC) + timedelta(seconds=tokens.expires_in)
        await self._connections.store_access_token(
            user_id, PROVIDER, self._cipher.encrypt(tokens.access_token), expires_at
        )
        return tokens.access_token
