"""Access token yenileme testleri.

Bu modülün 2A'da HTTP çağıranı yok — ilk kullanıcısı 2B. Davranışı burada doğrudan
unit test ediliyor ki o zaman güvenilir bir temel üzerine inşa edilsin.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.fernet import Fernet

from app.core.crypto import TokenCipher
from app.repositories.memory import InMemoryStreamingConnectionRepository
from app.schemas.integration import ProviderConnection
from app.services.spotify.errors import SpotifyNotConnected, SpotifyReauthRequired
from app.services.spotify.oauth import SpotifyTokens
from app.services.spotify.tokens import SpotifyTokenManager

USER = str(uuid.uuid4())
CIPHER = TokenCipher(Fernet.generate_key().decode())


class FakeOAuth:
    """Yalnızca refresh çağrılıyor mu, kaç kez çağrılıyor onu ölçer."""

    def __init__(self, tokens: SpotifyTokens | None = None, error: Exception | None = None) -> None:
        self.tokens = tokens
        self.error = error
        self.calls = 0

    async def refresh(self, refresh_token: str) -> SpotifyTokens:
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.tokens is not None
        return self.tokens


def make_connection(expires_in_minutes: int) -> ProviderConnection:
    now = datetime.now(UTC)
    return ProviderConnection(
        provider="spotify",
        provider_user_id="spotify-user-1",
        encrypted_refresh_token=CIPHER.encrypt("AQD-refresh"),
        encrypted_access_token=CIPHER.encrypt("BQA-mevcut"),
        access_token_expires_at=now + timedelta(minutes=expires_in_minutes),
        scopes=["user-top-read"],
        connected_at=now,
    )


@pytest.fixture
def connections() -> InMemoryStreamingConnectionRepository:
    return InMemoryStreamingConnectionRepository()


async def test_valid_token_is_returned_without_refresh(connections) -> None:
    await connections.upsert(USER, make_connection(expires_in_minutes=30))
    oauth = FakeOAuth()

    token = await SpotifyTokenManager(connections, CIPHER, oauth).get_access_token(USER)

    assert token == "BQA-mevcut"
    assert oauth.calls == 0


async def test_expired_token_is_refreshed_and_stored(connections) -> None:
    await connections.upsert(USER, make_connection(expires_in_minutes=-5))
    oauth = FakeOAuth(SpotifyTokens(access_token="BQA-yeni", expires_in=3600))

    token = await SpotifyTokenManager(connections, CIPHER, oauth).get_access_token(USER)

    assert token == "BQA-yeni"
    assert oauth.calls == 1

    stored = await connections.get(USER, "spotify")
    assert stored is not None
    assert stored.encrypted_access_token is not None
    assert CIPHER.decrypt(stored.encrypted_access_token) == "BQA-yeni"
    assert stored.access_token_expires_at is not None
    assert stored.access_token_expires_at > datetime.now(UTC)


async def test_token_expiring_within_skew_is_refreshed(connections) -> None:
    """Süresine 30 sn kalan token yenilenir; aksi halde istek yolda ölürdü."""
    await connections.upsert(USER, make_connection(expires_in_minutes=0))
    oauth = FakeOAuth(SpotifyTokens(access_token="BQA-yeni", expires_in=3600))

    manager = SpotifyTokenManager(connections, CIPHER, oauth)
    assert await manager.get_access_token(USER) == "BQA-yeni"


async def test_missing_connection_raises_not_connected(connections) -> None:
    with pytest.raises(SpotifyNotConnected):
        await SpotifyTokenManager(connections, CIPHER, FakeOAuth()).get_access_token(USER)


async def test_disconnected_connection_raises_not_connected(connections) -> None:
    await connections.upsert(USER, make_connection(expires_in_minutes=30))
    await connections.mark_disconnected(USER, "spotify")

    with pytest.raises(SpotifyNotConnected):
        await SpotifyTokenManager(connections, CIPHER, FakeOAuth()).get_access_token(USER)


async def test_revoked_refresh_token_disconnects(connections) -> None:
    """Kullanıcı yetkiyi Spotify tarafından iptal ettiyse bağlantı kapatılır."""
    await connections.upsert(USER, make_connection(expires_in_minutes=-5))
    oauth = FakeOAuth(error=SpotifyReauthRequired("iptal"))

    with pytest.raises(SpotifyReauthRequired):
        await SpotifyTokenManager(connections, CIPHER, oauth).get_access_token(USER)

    stored = await connections.get(USER, "spotify")
    assert stored is not None
    assert stored.is_active is False
    assert stored.encrypted_refresh_token is None
