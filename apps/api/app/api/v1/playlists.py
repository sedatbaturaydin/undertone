"""Playlist okuma ve Spotify'a aktarma endpoint'leri.

`SPOTIFY_TRANSPORT` modül seviyesinde duruyor ve normalde `None`: `SpotifyCatalogProvider`
ve `SpotifyPlaylistExporter` access token ile kuruluyor, yani dependency olarak enjekte
edilemiyorlar. Testler bu değişkeni değiştirerek ağı sahteliyor — `integrations.py`'nin
`_fetch_identity`'yi monkeypatch etme deseninin aynısı.
"""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, HTTPException, status

from app.api.dependencies import (
    CatalogMatchRepoDep,
    CurrentUser,
    PlaylistRepoDep,
    SettingsDep,
    SpotifyTokenManagerDep,
    StreamingConnectionRepoDep,
)
from app.schemas.generation import Playlist
from app.schemas.playlist import (
    ExportedTrack,
    PlaylistExportRequest,
    PlaylistExportResult,
    SkippedTrack,
)
from app.services.catalog.resolver import TrackResolver
from app.services.playlists.errors import NoTracksResolved, PlaylistNotFound
from app.services.playlists.export import ExportOutcome, PlaylistExportService
from app.services.spotify.catalog import SpotifyCatalogProvider
from app.services.spotify.errors import (
    SpotifyForbidden,
    SpotifyNotConnected,
    SpotifyReauthRequired,
    SpotifyUnavailable,
)
from app.services.spotify.export import SpotifyPlaylistExporter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/playlists", tags=["playlists"])

PROVIDER = "spotify"

_NOT_CONFIGURED = "Spotify entegrasyonu yapılandırılmamış"
_NOT_CONNECTED = "Spotify hesabı bağlı değil"
_RECONNECT = "Spotify bağlantısı yeniden kurulmalı"

# Testlerin ağı sahtelemesi için; üretimde her zaman None.
SPOTIFY_TRANSPORT: httpx.AsyncBaseTransport | None = None


@router.get("/{playlist_id}", response_model=Playlist)
async def get_playlist(
    playlist_id: str, user: CurrentUser, playlists: PlaylistRepoDep
) -> Playlist:
    playlist = await playlists.get(user.id, playlist_id)
    if playlist is None:
        # Başkasının playlist'i için de 404: 403 varlığını sızdırır.
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Playlist bulunamadı")
    return playlist


@router.post("/{playlist_id}/export/spotify", response_model=PlaylistExportResult)
async def export_to_spotify(
    playlist_id: str,
    payload: PlaylistExportRequest,
    user: CurrentUser,
    settings: SettingsDep,
    tokens: SpotifyTokenManagerDep,
    connections: StreamingConnectionRepoDep,
    playlists: PlaylistRepoDep,
    matches: CatalogMatchRepoDep,
) -> PlaylistExportResult:
    if tokens is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_NOT_CONFIGURED)

    connection = await connections.get(user.id, PROVIDER)
    if connection is None or not connection.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_NOT_CONNECTED)

    required_scope = "playlist-modify-public" if payload.public else "playlist-modify-private"
    if connection.scopes and required_scope not in connection.scopes:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_RECONNECT)

    try:
        access_token = await tokens.get_access_token(user.id)
    except SpotifyNotConnected as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_NOT_CONNECTED) from exc
    except SpotifyReauthRequired as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=_RECONNECT) from exc
    except SpotifyUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify şu anda yanıt vermiyor"
        ) from exc

    service = PlaylistExportService(
        TrackResolver(
            SpotifyCatalogProvider(
                access_token,
                prefer_ipv4=settings.prefer_ipv4_egress,
                transport=SPOTIFY_TRANSPORT,
            ),
            matches,
        ),
        SpotifyPlaylistExporter(
            access_token,
            prefer_ipv4=settings.prefer_ipv4_egress,
            transport=SPOTIFY_TRANSPORT,
        ),
        playlists,
    )

    try:
        outcome = await service.run(user.id, playlist_id, public=payload.public)
    except PlaylistNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Playlist bulunamadı") from exc
    except NoTracksResolved as exc:
        raise HTTPException(
            # `HTTP_422_UNPROCESSABLE_ENTITY` bu Starlette sürümünde deprecated.
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Playlist'teki hiçbir parça Spotify katalogunda bulunamadı",
        ) from exc
    except SpotifyForbidden as exc:
        # `SpotifyUnavailable`'dan ÖNCE: alt tipi ve kalıcı bir erişim reddi. "Sonra
        # tekrar dene" demek kullanıcıyı boşuna uğraştırır (2D canlı denemesinin dersi).
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Spotify bu işleme izin vermiyor; uygulamanın API erişimi kısıtlanmış olabilir",
        ) from exc
    except SpotifyUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail="Spotify şu anda yanıt vermiyor"
        ) from exc

    return _to_result(outcome)


def _to_result(outcome: ExportOutcome) -> PlaylistExportResult:
    return PlaylistExportResult(
        provider_playlist_id=outcome.provider_playlist_id,
        provider_playlist_url=(
            f"https://open.spotify.com/playlist/{outcome.provider_playlist_id}"
        ),
        created=outcome.created,
        exported=[
            ExportedTrack(
                position=t.position,
                track_name=t.track_name,
                artist_name=t.artist_name,
                provider_track_id=t.provider_track_id,
            )
            for t in outcome.exported
        ],
        skipped=[
            SkippedTrack(
                position=s.position,
                track_name=s.track_name,
                artist_name=s.artist_name,
                reason=s.reason,
                best_score=s.best_score,
            )
            for s in outcome.skipped
        ],
    )
