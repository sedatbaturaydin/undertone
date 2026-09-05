"""Playlist ve parça geri bildirimi uçları.

`playlists.py`'ye değil ayrı dosyaya konuldu: o dosya Spotify export'unun taşıyıcısı
(transport sahteleme, token yönetimi, altı ayrı hata dalı) ve geri bildirimin
bunlarla hiçbir ilişkisi yok. Prefix yine `/playlists`.

Sahiplik her üç uçta da playlist okumasıyla doğrulanıyor: `PlaylistRepository.get`
`user_id` filtreliyor, başkasının listesi `None` dönüyor ve 404'e çevriliyor —
403 varlığı sızdırırdı (`playlists.py`'nin aynı deseni).
"""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.dependencies import CurrentUser, FeedbackRepoDep, PlaylistRepoDep
from app.core.errors import AppError
from app.core.i18n import Msg
from app.repositories.protocols import PlaylistRepository
from app.schemas.feedback import (
    ItemFeedbackWrite,
    PlaylistFeedback,
    PlaylistFeedbackWrite,
)
from app.schemas.generation import Playlist
from app.services.feedback.service import FeedbackService, UnknownPosition

router = APIRouter(prefix="/playlists", tags=["feedback"])




async def _owned(playlists: PlaylistRepository, user_id: str, playlist_id: str) -> Playlist:
    playlist = await playlists.get(user_id, playlist_id)
    if playlist is None:
        raise AppError(status.HTTP_404_NOT_FOUND, Msg.PLAYLIST_NOT_FOUND)
    return playlist


@router.get("/{playlist_id}/feedback", response_model=PlaylistFeedback)
async def get_feedback(
    playlist_id: str,
    user: CurrentUser,
    playlists: PlaylistRepoDep,
    feedback: FeedbackRepoDep,
) -> PlaylistFeedback:
    await _owned(playlists, user.id, playlist_id)
    return await FeedbackService(feedback).get(user.id, playlist_id)


@router.put("/{playlist_id}/feedback", response_model=PlaylistFeedback)
async def set_playlist_feedback(
    playlist_id: str,
    payload: PlaylistFeedbackWrite,
    user: CurrentUser,
    playlists: PlaylistRepoDep,
    feedback: FeedbackRepoDep,
) -> PlaylistFeedback:
    # Gövde tipi `less_artist`i kabul etmiyor: playlist düzeyinde hangi sanatçı
    # olduğu belli değil. Aynı gerekçeyle `wrong_track` sebebini de kabul
    # etmiyor: bir liste için "sanatçı doğru, şarkı yanlış" anlamsız.
    # 422 pydantic'ten geliyor, şemada da CHECK var.
    await _owned(playlists, user.id, playlist_id)
    return await FeedbackService(feedback).set_playlist(
        user.id, playlist_id, payload.value, payload.reason
    )


@router.put("/{playlist_id}/items/{position}/feedback", response_model=PlaylistFeedback)
async def set_item_feedback(
    playlist_id: str,
    position: int,
    payload: ItemFeedbackWrite,
    user: CurrentUser,
    playlists: PlaylistRepoDep,
    feedback: FeedbackRepoDep,
) -> PlaylistFeedback:
    playlist = await _owned(playlists, user.id, playlist_id)
    try:
        return await FeedbackService(feedback).set_item(
            user.id, playlist, position, payload.value, payload.reason
        )
    except UnknownPosition as exc:
        raise AppError(status.HTTP_404_NOT_FOUND, Msg.TRACK_NOT_FOUND) from exc
