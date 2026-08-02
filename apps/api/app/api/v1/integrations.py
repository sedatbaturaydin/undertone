"""Streaming sağlayıcı entegrasyonu endpoint'leri.

Akış: mobil PKCE code'unu alır, buraya POST eder, client_secret'ın bulunduğu token
exchange burada yapılır (docs/TECH_STACK.md §7.2 — secret cihaza inmez).

`_fetch_identity` ve `_probe_capabilities` modül seviyesinde ayrı fonksiyonlar:
`SpotifyClient` access token ile kuruluyor, yani dependency olarak enjekte edilemiyor;
testler bu iki fonksiyonu monkeypatch ile değiştiriyor.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import (
    CurrentUser,
    SettingsDep,
    SpotifyOAuthDep,
    StreamingConnectionRepoDep,
    TokenCipherDep,
)
from app.schemas.integration import (
    ProviderConnection,
    SpotifyCallbackRequest,
    SpotifyConnectConfig,
    SpotifyStatus,
)
from app.services.spotify.capabilities import probe_capabilities
from app.services.spotify.client import SpotifyClient, SpotifyUser
from app.services.spotify.errors import SpotifyAuthError, SpotifyUnavailable
from app.services.spotify.oauth import AUTHORIZE_ENDPOINT, SCOPE_VERSION, SCOPES

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations/spotify", tags=["integrations"])

PROVIDER = "spotify"

_NOT_CONFIGURED = "Spotify entegrasyonu yapılandırılmamış"
_NO_CIPHER = "Token şifreleme anahtarı yapılandırılmamış"


async def _fetch_identity(access_token: str, prefer_ipv4: bool) -> SpotifyUser:
    return await SpotifyClient(access_token, prefer_ipv4=prefer_ipv4).get_current_user()


async def _probe_capabilities(access_token: str, prefer_ipv4: bool) -> dict[str, dict[str, object]]:
    return await probe_capabilities(SpotifyClient(access_token, prefer_ipv4=prefer_ipv4))


@router.get("/connect", response_model=SpotifyConnectConfig)
def connect(user: CurrentUser, settings: SettingsDep) -> SpotifyConnectConfig:
    if not settings.has_spotify:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NOT_CONFIGURED)
    assert settings.spotify_client_id is not None
    return SpotifyConnectConfig(
        client_id=settings.spotify_client_id,
        scopes=SCOPES,
        scope_version=SCOPE_VERSION,
        authorize_endpoint=AUTHORIZE_ENDPOINT,
    )


@router.post("/callback", response_model=SpotifyStatus)
async def callback(
    payload: SpotifyCallbackRequest,
    user: CurrentUser,
    settings: SettingsDep,
    oauth: SpotifyOAuthDep,
    cipher: TokenCipherDep,
    connections: StreamingConnectionRepoDep,
) -> SpotifyStatus:
    if oauth is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NOT_CONFIGURED)
    if cipher is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NO_CIPHER)
    if payload.redirect_uri not in settings.spotify_redirect_uris:
        # Spotify kendi allowlist'ini zaten uyguluyor; bu ikinci savunma hattı,
        # yapılandırma yanlışlıkla genişlerse code'un başka istemciye gitmesini önler.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Tanınmayan redirect_uri")

    try:
        tokens = await oauth.exchange_code(
            code=payload.code,
            code_verifier=payload.code_verifier,
            redirect_uri=payload.redirect_uri,
        )
        identity = await _fetch_identity(tokens.access_token, settings.prefer_ipv4_egress)
    except SpotifyAuthError as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="Spotify yetkilendirme kodu geçersiz veya süresi dolmuş",
        ) from exc
    except SpotifyUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify şu anda yanıt vermiyor"
        ) from exc

    if tokens.refresh_token is None:
        # Authorization code akışında Spotify her zaman refresh token verir; gelmediyse
        # akış yanlış kurulmuş demektir ve yarım bağlantı saklamanın anlamı yok.
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify refresh token döndürmedi"
        )

    # Probe hatası bağlantıyı düşürmemeli (docs/MVP.md §8.10): capability bilgisi eksik
    # kalır, bağlantı yine kurulur.
    try:
        capabilities = await _probe_capabilities(tokens.access_token, settings.prefer_ipv4_egress)
    except SpotifyUnavailable:
        logger.warning("Spotify capability probe başarısız: user_id=%s", user.id)
        capabilities = {}

    now = datetime.now(UTC)
    connection = await connections.upsert(
        user.id,
        ProviderConnection(
            provider=PROVIDER,
            provider_user_id=identity.id,
            encrypted_refresh_token=cipher.encrypt(tokens.refresh_token),
            encrypted_access_token=cipher.encrypt(tokens.access_token),
            access_token_expires_at=now + timedelta(seconds=tokens.expires_in),
            scopes=tokens.scopes,
            scope_version=SCOPE_VERSION,
            capabilities=capabilities,
            connected_at=now,
        ),
    )
    return _to_status(connection, configured=True)


@router.get("/status", response_model=SpotifyStatus)
async def read_status(
    user: CurrentUser, settings: SettingsDep, connections: StreamingConnectionRepoDep
) -> SpotifyStatus:
    connection = await connections.get(user.id, PROVIDER)
    if connection is None or not connection.is_active:
        return SpotifyStatus(configured=settings.has_spotify, connected=False)
    return _to_status(connection, configured=settings.has_spotify)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(user: CurrentUser, connections: StreamingConnectionRepoDep) -> None:
    # Kayıt yoksa da 204: silme idempotent olmalı, istemci tekrar deneyebilir.
    await connections.mark_disconnected(user.id, PROVIDER)
    return None


def _to_status(connection: ProviderConnection, *, configured: bool) -> SpotifyStatus:
    return SpotifyStatus(
        configured=configured,
        connected=connection.is_active,
        provider_user_id=connection.provider_user_id,
        scopes=connection.scopes,
        scope_version=connection.scope_version,
        connected_at=connection.connected_at,
        capabilities=connection.capabilities,
    )
