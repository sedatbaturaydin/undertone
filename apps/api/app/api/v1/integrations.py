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
    ArtistMetadataRepoDep,
    CurrentUser,
    EnrichmentJobRepoDep,
    ListeningSnapshotRepoDep,
    SettingsDep,
    SpotifyOAuthDep,
    SpotifyTokenManagerDep,
    StreamingConnectionRepoDep,
    TokenCipherDep,
)
from app.schemas.integration import (
    ProviderConnection,
    SpotifyCallbackRequest,
    SpotifyConnectConfig,
    SpotifyStatus,
)
from app.schemas.listening import SnapshotSummary, SnapshotType, SyncResult
from app.services.listening.errors import ListeningSyncFailed
from app.services.listening.sync import ListeningSync
from app.services.metadata.collect import collect_artist_refs
from app.services.music.models import TimeRange
from app.services.music.protocols import MusicProvider
from app.services.spotify.capabilities import probe_capabilities
from app.services.spotify.catalog import SpotifyCatalogProvider
from app.services.spotify.client import SpotifyClient, SpotifyUser
from app.services.spotify.errors import (
    SpotifyAuthError,
    SpotifyNotConnected,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)
from app.services.spotify.oauth import AUTHORIZE_ENDPOINT, SCOPE_VERSION, SCOPES
from app.services.spotify.provider import SpotifyMusicProvider

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations/spotify", tags=["integrations"])

PROVIDER = "spotify"

# Zenginleştirme adaylarını hangi aralıktan topluyoruz. `listening.py`'nin özet aralığıyla
# aynı: kullanıcının ekranda gördüğü sanatçılar ile kuyruğa alınanlar örtüşsün.
OVERVIEW_RANGE = TimeRange.medium_term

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


def _build_provider(access_token: str, prefer_ipv4: bool) -> MusicProvider:
    """Provider access token ile kuruluyor, yani dependency olamıyor; testler bunu
    monkeypatch ile değiştiriyor (_fetch_identity ile aynı gerekçe)."""
    return SpotifyMusicProvider(access_token, prefer_ipv4=prefer_ipv4)


def _build_catalog(access_token: str, prefer_ipv4: bool) -> SpotifyCatalogProvider:
    """2B'nin ISRC boşluğunu kapatan toplu parça okuması için (_build_provider ile
    aynı gerekçe: access token ile kuruluyor, dependency olamıyor)."""
    return SpotifyCatalogProvider(access_token, prefer_ipv4=prefer_ipv4)


async def _enqueue_enrichment(
    user_id: str,
    snapshots: ListeningSnapshotRepoDep,
    artists: ArtistMetadataRepoDep,
    jobs: EnrichmentJobRepoDep,
) -> None:
    """Senkron sonrası ön ısıtma (`DESIGN_NOTES §2.2` ilke 1).

    Kullanıcı ilk promptunu yazmadan zevk grafiği sıcak olsun diye sanatçılar hemen
    kuyruğa alınıyor. Kimliği daha önce denenmiş olanlar atlanıyor — bulunamamış olanlar
    da dahil, çünkü negatif cache de bir sonuç.

    Yanıtı bloke etmiyor: tek `INSERT ... ON CONFLICT DO NOTHING` turu. Hata yükseltmiyor
    çünkü senkron başarılı; zenginleştirme kuyruğu doldurulamadıysa kullanıcının
    dinleme verisi yine yerinde (`MVP §8.10`).
    """
    stored = [
        await snapshots.get(user_id, PROVIDER, snapshot_type, time_range)
        for snapshot_type, time_range in (
            (SnapshotType.top_artists, OVERVIEW_RANGE),
            (SnapshotType.top_tracks, OVERVIEW_RANGE),
            (SnapshotType.recently_played, None),
        )
    ]
    refs = collect_artist_refs(stored, PROVIDER)
    if not refs:
        return
    known = await artists.known_provider_ids(PROVIDER, [r.provider_artist_id for r in refs])
    pending = [r for r in refs if r.provider_artist_id not in known]
    if not pending:
        return
    written = await jobs.enqueue(pending)
    logger.info(
        "Zenginleştirme kuyruğa alındı: user_id=%s aday=%s yeni=%s",
        user_id,
        len(pending),
        written,
    )


@router.post("/sync", response_model=SyncResult)
async def sync(
    user: CurrentUser,
    settings: SettingsDep,
    tokens: SpotifyTokenManagerDep,
    snapshots: ListeningSnapshotRepoDep,
    artists: ArtistMetadataRepoDep,
    jobs: EnrichmentJobRepoDep,
    force: bool = False,
) -> SyncResult:
    if tokens is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NOT_CONFIGURED)

    try:
        access_token = await tokens.get_access_token(user.id)
    except SpotifyNotConnected as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Spotify hesabı bağlı değil"
        ) from exc
    except SpotifyReauthRequired as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Spotify bağlantısı yeniden kurulmalı"
        ) from exc
    except SpotifyUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify şu anda yanıt vermiyor"
        ) from exc

    provider = _build_provider(access_token, settings.prefer_ipv4_egress)
    catalog = _build_catalog(access_token, settings.prefer_ipv4_egress)
    try:
        outcome = await ListeningSync(provider, snapshots, catalog=catalog).run(
            user.id, force=force
        )
    except ListeningSyncFailed as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify'dan dinleme verisi alınamadı"
        ) from exc

    if outcome.synced:
        # Tazelik koruması senkronu atladıysa snapshot'lar değişmemiştir; kuyruğu
        # yeniden taramanın anlamı yok.
        await _enqueue_enrichment(user.id, snapshots, artists, jobs)

    return SyncResult(
        synced=outcome.synced,
        skipped=outcome.skipped,
        last_synced_at=outcome.last_synced_at,
        snapshots=[
            SnapshotSummary(
                snapshot_type=r.snapshot_type,
                time_range=r.time_range,
                item_count=r.item_count,
                ok=r.ok,
            )
            for r in outcome.results
        ],
    )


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
