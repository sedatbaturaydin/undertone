"""Geri bildirim servisi: doğrulama, sanatçı anahtarı türetme, durum birleştirme.

Uçtan ayrı: `artist_key`in nasıl türediği ve olmayan sıranın nasıl karşılandığı
HTTP'siz test edilebilmeli. Repo'dan da ayrı: iki repo implementasyonu bu kuralları
iki kez yazmasın.
"""

from __future__ import annotations

from app.repositories.protocols import FeedbackRepository
from app.schemas.feedback import (
    FeedbackValue,
    ItemDownReason,
    PlaylistDownReason,
    PlaylistFeedback,
    PlaylistVerdict,
)
from app.schemas.generation import Playlist
from app.services.catalog.matching import normalize


class UnknownPosition(Exception):
    """Listede o sırada bir parça yok. Uç bunu 404'e çeviriyor."""


class FeedbackService:
    def __init__(self, repo: FeedbackRepository) -> None:
        self._repo = repo

    async def get(self, user_id: str, playlist_id: str) -> PlaylistFeedback:
        return await self._repo.get_for_playlist(user_id, playlist_id)

    async def set_playlist(
        self,
        user_id: str,
        playlist_id: str,
        value: PlaylistVerdict | None,
        reason: PlaylistDownReason | None = None,
    ) -> PlaylistFeedback:
        await self._repo.set_playlist(user_id, playlist_id, value, reason)
        return await self._repo.get_for_playlist(user_id, playlist_id)

    async def set_item(
        self,
        user_id: str,
        playlist: Playlist,
        position: int,
        value: FeedbackValue | None,
        reason: ItemDownReason | None = None,
    ) -> PlaylistFeedback:
        item = next((i for i in playlist.items if i.position == position), None)
        if item is None:
            raise UnknownPosition(position)
        # `normalize()` seçildi, `name_key()` değil: ikincisi artist|track çifti
        # üretiyor, burada parça alakasız (spec §3.3). Gösterim adı da yazılıyor;
        # istem bloğuna normalize anahtar değil okunabilir ad girmeli.
        artist = (normalize(item.artist_name), item.artist_name) if value == "less_artist" else None
        # `reason` burada DOĞRULANMIYOR: "yalnızca down ile" kuralı şemada
        # (`_check_reason`) ve tabloda (CHECK) duruyor. Üçüncü bir kopya, üçünün
        # ayrışabileceği bir yer daha yaratırdı.
        await self._repo.set_item(user_id, playlist.id, position, value, artist, reason)
        return await self._repo.get_for_playlist(user_id, playlist.id)
